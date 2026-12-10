"""Exact and near-duplicate detection.

Exact: SHA-256 of the comparison-normalized text. Cheap, and it catches the
large share of duplication that is literally the same bytes.

Near: MinHash over word 5-gram shingles, with LSH banding to avoid the
all-pairs comparison.

Two implementation details that matter for the brief's determinism
requirement:

* Python's built-in hash() is randomized per process (PYTHONHASHSEED), so a
  MinHash built on it would give different output on every run. Shingles are
  hashed with blake2b instead, which is stable across processes and machines.
* The 128 permutations are (a*h + b) mod MERSENNE_61 with a and b drawn from
  random.Random(SEED) - a fixed seed, so the permutations are the same on
  every run.

Threshold: see DECISIONS.md. It was chosen by printing pairs either side of it
from this corpus, not taken from a blog post.
"""

from __future__ import annotations

import hashlib
import random
import re

NUM_PERM = 64
BANDS = 8               # rows per band = NUM_PERM // BANDS = 8
DEDUP_PREFIX_CHARS = 2000   # see note below
MAX_SHINGLES = 200          # bottom-k sketch size
SHINGLE_WORDS = 5
SHORT_DOC_WORDS = 20   # below this, word 5-grams are too brittle (see below)
JACCARD_THRESHOLD = 0.85
PAIR_BAND = 0.15            # pairs within this of the threshold are retained
MAX_RETAINED_PAIRS = 300
SEED = 20261210

_MERSENNE = (1 << 61) - 1
_WORD = re.compile(r"\S+")

_rng = random.Random(SEED)
_A = [_rng.randrange(1, _MERSENNE) for _ in range(NUM_PERM)]
_B = [_rng.randrange(0, _MERSENNE) for _ in range(NUM_PERM)]


def exact_key(compare_text: str) -> str:
    return hashlib.sha256(compare_text.encode("utf-8")).hexdigest()


def _stable_hash(s: str) -> int:
    return int.from_bytes(hashlib.blake2b(s.encode("utf-8"), digest_size=8).digest(), "big")


def shingles(compare_text: str) -> list[int]:
    """Shingle hashes for a document, bounded in both length and count.

    Two bounds, both needed to make this run in Python at corpus scale:

    * DEDUP_PREFIX_CHARS. Only the first 2000 characters take part. Two copies
      of the same Wikipedia article share their opening; two different articles
      do not. The cost is that a document which is original for 2000 characters
      and then copies another is not caught - an acceptable miss, and recorded
      as a limitation.
    * MAX_SHINGLES. Of all the shingle hashes, we keep the 200 smallest. This
      is a bottom-k sketch: because "smallest hash" is a property of the
      shingle and not of the document, two similar documents select
      overlapping subsets, so Jaccard over the sketches estimates Jaccard over
      the full sets. Taking the *first* 200 shingles instead would compare
      different parts of two documents and be worthless.
    """
    compare_text = compare_text[:DEDUP_PREFIX_CHARS]
    words = _WORD.findall(compare_text)
    if len(words) >= SHORT_DOC_WORDS:
        grams = (" ".join(words[i:i + SHINGLE_WORDS])
                 for i in range(len(words) - SHINGLE_WORDS + 1))
    else:
        # Short documents - proverbs, chat turns - get character 5-grams.
        # Word 5-grams are too brittle here: a 16-word sentence has only 12
        # word-5-grams, so inserting a single word destroys 5 of them and drops
        # Jaccard to ~0.45. Two obviously-identical chat turns would then score
        # below any sane threshold and both be kept. Character shingles degrade
        # gracefully on short text, which is the whole Hinglish source.
        s = compare_text
        grams = (s[i:i + 5] for i in range(max(1, len(s) - 4)))
    hashes = sorted({_stable_hash(g) for g in grams})
    return hashes[:MAX_SHINGLES]


def signature(compare_text: str) -> tuple[int, ...]:
    sh = shingles(compare_text)
    if not sh:
        return tuple([0] * NUM_PERM)
    return tuple(
        min((_A[i] * h + _B[i]) % _MERSENNE for h in sh) for i in range(NUM_PERM)
    )


def bands(sig: tuple[int, ...]) -> list[bytes]:
    rows = NUM_PERM // BANDS
    out = []
    for b in range(BANDS):
        chunk = sig[b * rows:(b + 1) * rows]
        out.append(hashlib.blake2b(
            repr((b, chunk)).encode(), digest_size=16).digest())
    return out


def estimated_jaccard(a: tuple[int, ...], b: tuple[int, ...]) -> float:
    return sum(1 for x, y in zip(a, b) if x == y) / len(a)


class NearDupIndex:
    """Streaming LSH index. add() returns the id of the first near-duplicate."""

    def __init__(self, threshold: float = JACCARD_THRESHOLD) -> None:
        self.threshold = threshold
        self._buckets: dict[bytes, list[str]] = {}
        self._sigs: dict[str, tuple[int, ...]] = {}
        # Pairs retained for the write-up. Keeping the highest-scoring ones is
        # useless for justifying a threshold - they are all obvious duplicates.
        # What a threshold argument needs is the pairs either side of it, so the
        # band around the threshold is what gets kept, and everything scored is
        # counted into a histogram.
        self.near_pairs: list[tuple[str, str, float]] = []
        self.scored_pairs = 0
        self.similarity_histogram: dict[str, int] = {}

    def add(self, doc_id: str, compare_text: str) -> tuple[str | None, float]:
        sig = signature(compare_text)
        seen: set[str] = set()
        best_id, best_sim = None, 0.0
        for key in bands(sig):
            for other in self._buckets.get(key, ()):
                if other in seen:
                    continue
                seen.add(other)
                sim = estimated_jaccard(sig, self._sigs[other])
                if sim > best_sim:
                    best_id, best_sim = other, sim
        if best_id is not None:
            self.scored_pairs += 1
            bucket_key = f"{int(best_sim * 10) / 10:.1f}"
            self.similarity_histogram[bucket_key] = (
                self.similarity_histogram.get(bucket_key, 0) + 1)
            if (abs(best_sim - self.threshold) <= PAIR_BAND
                    and len(self.near_pairs) < MAX_RETAINED_PAIRS):
                self.near_pairs.append((doc_id, best_id, round(best_sim, 4)))
        if best_sim >= self.threshold:
            return best_id, best_sim
        # Only non-duplicates join the index: a duplicate must not become the
        # representative that later documents are compared against.
        self._sigs[doc_id] = sig
        for key in bands(sig):
            self._buckets.setdefault(key, []).append(doc_id)
        return None, best_sim

    def signature_of(self, doc_id: str) -> tuple[int, ...] | None:
        return self._sigs.get(doc_id)

    def query(self, compare_text: str, threshold: float) -> list[tuple[str, float]]:
        """Candidates from the LSH buckets scoring at or above `threshold`.

        Used by the contamination check, which wants a looser threshold than
        dedup: a leaked eval item is worth catching on weaker evidence than a
        duplicate is worth deleting on.
        """
        sig = signature(compare_text)
        out: dict[str, float] = {}
        for key in bands(sig):
            for other in self._buckets.get(key, ()):
                if other in out:
                    continue
                sim = estimated_jaccard(sig, self._sigs[other])
                if sim >= threshold:
                    out[other] = round(sim, 4)
        return sorted(out.items(), key=lambda kv: -kv[1])
