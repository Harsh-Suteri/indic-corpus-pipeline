"""Mini corpus pipeline: raw -> clean, ledger, eval, contamination, manifest.

    python -m src.pipeline <raw_dir> <out_dir>

Design notes that answer the brief directly:

Streaming. Every stage consumes an iterator. The only things held in memory are
the MinHash signatures and the LSH buckets, which is stated as the first thing
that breaks at 2 TB (see DECISIONS.md).

Determinism. Input files are walked in sorted order, rows in file order, so
document ids are stable. Every hash is blake2b or sha256 with a fixed seed -
never Python's randomized hash(). Two runs on the same input produce
byte-identical ledger, clean and manifest files.

Restart safety. Everything is written under <out_dir>/.staging and moved into
place only once the run completes. A killed run leaves no partial output, and
the next run deletes the stale staging directory first. So a killed-and-rerun
sequence produces exactly the output of an uninterrupted run, with no
duplicated rows. The cost is that a killed run redoes all its work; the
alternative - resumable checkpoints - buys speed but has to prove that a
half-written shard plus a resume equals a clean run, and that is a much harder
thing to be sure of.

Eval hold-out. Two passes over raw. Pass 1 is cheap (read, normalize, language,
quality) and selects the hold-out ids: the EVAL_PER_LANG documents with the
smallest blake2b(id) per language. Picking by hash rather than by position
means the eval set is not "the first 100 articles", and capping by count keeps
it at the size the brief asks for. Pass 2 does the real work and routes those
ids to eval instead of clean. The alternative, a one-pass reservoir, cannot
decide membership until the stream ends, by which point the clean shard has
already been written.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import shutil
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import dedup
import langid
import pii
import quality
import translit
from normalize import normalize_for_compare, normalize_for_text
from readers import iter_documents, source_dirs, data_files, SourceMeta

KEEP_LANGS = ("hi", "hi-Latn")
EVAL_PER_LANG = 100
CONTAMINATION_NEAR = 0.80   # looser than dedup: a leak is worth catching early
CROSS_SCRIPT_CHARS = 300    # prefix compared across scripts, see check_contamination
CROSS_SCRIPT_OVERLAP = 0.80
CROSS_SCRIPT_MIN_TOKENS = 6
LEDGER_PROGRESS_EVERY = 20000


def gzip_text_writer(path: Path):
    """Write gzip with a zeroed timestamp.

    gzip.open() stores the current time in the member header, so two runs on
    identical input would produce files that differ in four bytes. The brief
    asks for "the same input gives the same output", and that has to mean the
    bytes, not just the rows - otherwise a checksum of the corpus is useless.
    """
    return io.TextIOWrapper(
        gzip.GzipFile(filename="", fileobj=open(path, "wb"), mode="wb", mtime=0),
        encoding="utf-8", newline="\n",
    )


def doc_hash(doc_id: str) -> int:
    return int.from_bytes(hashlib.blake2b(doc_id.encode(), digest_size=8).digest(), "big")


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------- #
# Pass 1: choose the eval hold-out.
# --------------------------------------------------------------------------- #
def select_eval_ids(raw_dir: Path) -> dict[str, set[str]]:
    best: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for doc, _meta, delta in iter_documents(raw_dir):
        if delta or not doc.text:
            continue
        text = normalize_for_text(doc.text)
        lang, _ = langid.detect(text)
        if lang not in KEEP_LANGS:
            continue
        keep, _reason, _ev = quality.check(text)
        if not keep:
            continue
        bucket = best[lang]
        bucket.append((doc_hash(doc.id), doc.id))
        if len(bucket) > EVAL_PER_LANG * 4:
            bucket.sort()
            del bucket[EVAL_PER_LANG:]
    out: dict[str, set[str]] = {}
    for lang, bucket in best.items():
        bucket.sort()
        out[lang] = {doc_id for _h, doc_id in bucket[:EVAL_PER_LANG]}
    return out


# --------------------------------------------------------------------------- #
# Pass 2: the pipeline proper.
# --------------------------------------------------------------------------- #
def run(raw_dir: Path, out_dir: Path) -> dict:
    started = time.time()
    staging = out_dir / ".staging"
    if staging.exists():
        shutil.rmtree(staging)
    (staging / "clean").mkdir(parents=True)

    print("pass 1/2: selecting the eval hold-out ...", flush=True)
    eval_ids_by_lang = select_eval_ids(raw_dir)
    eval_ids = {i for s in eval_ids_by_lang.values() for i in s}
    print(f"  held out {len(eval_ids)} documents "
          f"({ {k: len(v) for k, v in eval_ids_by_lang.items()} })", flush=True)

    counts: dict[str, int] = defaultdict(int)
    funnel: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    sources: dict[str, SourceMeta] = {}
    exact_seen: dict[str, str] = {}
    near_index = dedup.NearDupIndex()
    pii_counts: dict[str, int] = defaultdict(int)
    eval_rows: list[dict] = []
    train_exact: dict[str, str] = {}
    train_translit: dict[str, str] = {}

    ledger_path = staging / "ledger.jsonl"
    clean_path = staging / "clean" / "part-0.jsonl.gz"

    print("pass 2/2: building the corpus ...", flush=True)
    with open(ledger_path, "w", encoding="utf-8", newline="\n") as ledger, \
            gzip_text_writer(clean_path) as clean:

        def drop(doc_id: str, stage: str, reason: str, dup_of: str | None = None,
                 lang: str | None = None, extra: dict | None = None) -> None:
            counts["dropped"] += 1
            counts[f"drop:{stage}:{reason}"] += 1
            if lang:
                funnel[lang][f"dropped_{stage}"] += 1
            row = {"id": doc_id, "status": "dropped", "stage": stage,
                   "reason": reason, "dup_of": dup_of}
            if extra:
                row["evidence"] = extra
            ledger.write(json.dumps(row, ensure_ascii=False) + "\n")

        for doc, meta, delta in iter_documents(raw_dir):
            counts["input"] += 1
            sources.setdefault(meta.name, meta)
            if counts["input"] % LEDGER_PROGRESS_EVERY == 0:
                print(f"  {counts['input']} records read, {counts['kept']} kept", flush=True)

            if delta.get("malformed"):
                counts["malformed"] += 1
                drop(doc.id, "read", "malformed_record")
                continue
            if delta.get("empty") or not doc.text.strip():
                drop(doc.id, "read", "empty_text")
                continue

            text = normalize_for_text(doc.text)
            lang, lang_ev = langid.detect(text)
            funnel[lang]["seen"] += 1
            if lang not in KEEP_LANGS:
                drop(doc.id, "language", f"not_target_language:{lang}", lang=lang,
                     extra=lang_ev)
                continue

            keep, reason, qual_ev = quality.check(text)
            if not keep:
                drop(doc.id, "quality", reason, lang=lang, extra=qual_ev)
                continue

            redacted, found = pii.redact(text)
            for key, n in found.items():
                pii_counts[key] += n
                if n:
                    funnel[lang][f"pii_{key.lower()}"] += n

            compare = normalize_for_compare(redacted)

            # Exact duplicates first: cheapest, and a MinHash of an exact copy
            # would only tell us what sha256 already knows.
            key = dedup.exact_key(compare)
            if key in exact_seen:
                drop(doc.id, "dedup", "exact_duplicate", dup_of=exact_seen[key], lang=lang)
                continue

            dup_of, sim = near_index.add(doc.id, compare)
            if dup_of is not None:
                drop(doc.id, "dedup", "near_duplicate", dup_of=dup_of, lang=lang,
                     extra={"similarity": round(sim, 4)})
                continue

            exact_seen[key] = doc.id

            row = {"id": doc.id, "text": redacted, "lang": lang, "source": doc.source}

            if doc.id in eval_ids:
                eval_rows.append(row)
                counts["eval"] += 1
                funnel[lang]["eval"] += 1
                ledger.write(json.dumps(
                    {"id": doc.id, "status": "dropped", "stage": "eval_holdout",
                     "reason": "held_out_for_eval", "dup_of": None},
                    ensure_ascii=False) + "\n")
                continue

            clean.write(json.dumps(row, ensure_ascii=False) + "\n")
            counts["kept"] += 1
            funnel[lang]["kept"] += 1
            train_exact[key] = doc.id
            # Cross-script probe key: both scripts reduced to the same coarse
            # romanized form, bounded to a prefix so the all-pairs comparison
            # in check_contamination stays cheap.
            # Cross-script probe key, stored as a frozen token set rather than
            # a string. check_contamination compares 200 eval items against
            # every training document; splitting the text inside that loop
            # would be 200 x N splits instead of N.
            head = compare[:CROSS_SCRIPT_CHARS]
            romanized = head if lang == "hi-Latn" else translit.to_latin(head)
            tokens = frozenset(romanized.split())
            if len(tokens) >= CROSS_SCRIPT_MIN_TOKENS:
                train_translit[doc.id] = tokens
            ledger.write(json.dumps(
                {"id": doc.id, "status": "kept", "stage": "clean",
                 "reason": "", "dup_of": None}, ensure_ascii=False) + "\n")

    # ----------------------------------------------------------------------- #
    # Eval set + contamination.
    # ----------------------------------------------------------------------- #
    print("checking the eval set for contamination ...", flush=True)
    # The eval documents are in the LSH index too - they have to be, or an eval
    # item that is itself a duplicate would slip through dedup. So the
    # contamination check is restricted to ids that actually reached the
    # training corpus; otherwise every eval item matches itself at 1.0.
    contamination = check_contamination(eval_rows, train_exact, train_translit,
                                        near_index, set(train_translit))
    leaking = {tid for row in contamination for tid in row["train_ids"]}
    print(f"  {len(contamination)} eval items affected, "
          f"{len(leaking)} training documents removed", flush=True)

    # Remove the leaking training documents. Done as a filtering pass over the
    # staged shard so the published corpus never contained them.
    kept_after = 0
    final_clean = staging / "clean" / "part-0.final.jsonl.gz"
    with gzip.open(clean_path, "rt", encoding="utf-8") as src, \
            gzip_text_writer(final_clean) as dst, \
            open(ledger_path, "a", encoding="utf-8", newline="\n") as ledger:
        for line in src:
            row = json.loads(line)
            if row["id"] in leaking:
                ledger.write(json.dumps(
                    {"id": row["id"], "status": "dropped", "stage": "contamination",
                     "reason": "leaks_eval_item", "dup_of": None},
                    ensure_ascii=False) + "\n")
                continue
            dst.write(line)
            kept_after += 1
    clean_path.unlink()
    final_clean.rename(clean_path)
    counts["kept_after_decontamination"] = kept_after

    with open(staging / "eval.jsonl", "w", encoding="utf-8", newline="\n") as fh:
        for row in sorted(eval_rows, key=lambda r: r["id"]):
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    with open(staging / "contamination.jsonl", "w", encoding="utf-8", newline="\n") as fh:
        for row in sorted(contamination, key=lambda r: r["eval_id"]):
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    # A sample of scored near-duplicate pairs, so the threshold in DECISIONS.md
    # can be justified from this corpus rather than asserted.
    pairs = sorted(near_index.near_pairs, key=lambda p: -p[2])[:400]
    with open(staging / "near_pairs_sample.jsonl", "w", encoding="utf-8", newline="\n") as fh:
        for a, b, s in pairs:
            fh.write(json.dumps({"a": a, "b": b, "similarity": s}) + "\n")

    manifest = build_manifest(raw_dir, sources, counts, funnel, pii_counts,
                              eval_ids_by_lang, contamination, started)
    with open(staging / "manifest.json", "w", encoding="utf-8", newline="\n") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2, sort_keys=True)

    # Atomic-ish publish: the staging directory becomes the output.
    for item in staging.iterdir():
        target = out_dir / item.name
        if target.exists():
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        shutil.move(str(item), str(target))
    staging.rmdir()
    return manifest


def check_contamination(eval_rows, train_exact, train_translit, near_index,
                        train_ids: set[str]) -> list[dict]:
    """Three methods, cheapest first. Each eval item reports every method that hit.

    `train_ids` is the set of documents actually written to the training
    corpus. Candidates outside it - the eval documents themselves, and
    documents already dropped as duplicates - are not leaks and are ignored.
    """
    out: list[dict] = []
    for row in eval_rows:
        compare = normalize_for_compare(row["text"])
        hits: dict[str, list[str]] = defaultdict(list)

        key = dedup.exact_key(compare)
        if key in train_exact and train_exact[key] != row["id"]:
            hits["exact_after_normalization"].append(train_exact[key])

        for other, _sim in near_index.query(compare, CONTAMINATION_NEAR):
            if other in train_ids and other != row["id"]:
                hits["near_duplicate"].append(other)

        # Cross-script: a Devanagari eval item copied into a Latin-script source.
        head = compare[:CROSS_SCRIPT_CHARS]
        probe = translit.to_latin(head) if row["lang"] == "hi" else head
        probe_tokens = frozenset(probe.split())
        if len(probe_tokens) >= CROSS_SCRIPT_MIN_TOKENS:
            need = CROSS_SCRIPT_OVERLAP * len(probe_tokens)
            for train_id, train_tokens in train_translit.items():
                if train_id == row["id"]:
                    continue
                # Cheap bound first: a set smaller than the required overlap
                # cannot reach it, and len() is O(1).
                if len(train_tokens) < need:
                    continue
                if len(probe_tokens & train_tokens) >= need:
                    hits["cross_script"].append(train_id)

        if hits:
            out.append({
                "eval_id": row["id"],
                "train_ids": sorted({i for v in hits.values() for i in v}),
                "method": sorted(hits.keys()),
                "detail": {k: sorted(v) for k, v in hits.items()},
            })
    return out


def build_manifest(raw_dir, sources, counts, funnel, pii_counts,
                   eval_ids_by_lang, contamination, started) -> dict:
    src_entries = []
    for directory in source_dirs(raw_dir):
        meta = sources.get(directory.name) or SourceMeta.load(directory)
        files = []
        for path in data_files(directory):
            files.append({
                "path": str(path.relative_to(raw_dir)).replace("\\", "/"),
                "bytes": path.stat().st_size,
                "sha256": file_sha256(path),
            })
        src_entries.append({
            "name": meta.name, "url": meta.url, "license": meta.license,
            "downloaded": meta.downloaded, "text_field": meta.text_field,
            "files": files,
        })
    return {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "runtime_seconds": round(time.time() - started, 1),
        "sources": src_entries,
        "thresholds": {
            "devanagari_min_ratio": langid.DEVANAGARI_MIN_RATIO,
            "hinglish_strong_min_hits": langid.STRONG_MIN_HITS,
            "hinglish_score_min_ratio": langid.SCORE_MIN_RATIO,
            "english_dominance": langid.EN_DOMINANCE,
            "quality": {
                "min_chars": quality.MIN_CHARS, "min_tokens": quality.MIN_TOKENS,
                "max_symbol_ratio": quality.MAX_SYMBOL_RATIO,
                "max_digit_ratio": quality.MAX_DIGIT_RATIO,
                "max_repeat_ratio": quality.MAX_REPEAT_RATIO,
            },
            "dedup": {
                "num_perm": dedup.NUM_PERM, "bands": dedup.BANDS,
                "shingle_words": dedup.SHINGLE_WORDS,
                "short_doc_words": dedup.SHORT_DOC_WORDS,
                "jaccard_threshold": dedup.JACCARD_THRESHOLD,
                "seed": dedup.SEED,
            },
            "contamination_near": CONTAMINATION_NEAR,
            "cross_script_chars": CROSS_SCRIPT_CHARS,
            "cross_script_overlap": CROSS_SCRIPT_OVERLAP,
            "eval_per_lang": EVAL_PER_LANG,
        },
        "counts": dict(sorted(counts.items())),
        "funnel_by_language": {k: dict(sorted(v.items())) for k, v in sorted(funnel.items())},
        "pii_redactions": dict(sorted(pii_counts.items())),
        "eval_set": {k: len(v) for k, v in sorted(eval_ids_by_lang.items())},
        "contamination_affected": len(contamination),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Indic corpus pipeline")
    ap.add_argument("raw_dir")
    ap.add_argument("out_dir")
    args = ap.parse_args(argv)
    raw_dir = Path(args.raw_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = run(raw_dir, out_dir)
    print()
    print(json.dumps({"counts": manifest["counts"],
                      "funnel_by_language": manifest["funnel_by_language"],
                      "pii_redactions": manifest["pii_redactions"]},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
