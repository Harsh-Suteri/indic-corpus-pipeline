"""Take a reproducible random sample of the cleaned corpus.

    python src/sample.py <out_dir> [n]

The brief asks for "a 1,000-row random sample of your cleaned output. Don't
send the full dataset." Two properties matter:

* Random, not the first 1,000 rows. The clean shard is in input order, so its
  first rows are all Wikipedia and the reader would see none of the Hinglish.
* Reproducible. The sample is chosen by hashing the document id and taking the
  n smallest - so anyone who reruns this gets the same 1,000 rows, and the
  sample can be regenerated from the corpus without being stored twice.

Reservoir sampling with a seeded RNG would also be reproducible, but it depends
on the order rows arrive in; hashing the id does not.

The SALT is not decoration. The eval hold-out in pipeline.py also ranks
documents by blake2b of the id and also takes the smallest, so an unsalted
sample draws from precisely the band the hold-out has already emptied. The two
are then anti-correlated, and the damage falls on the smaller language: with
6,268 Hinglish documents in the corpus and 180 per language reserved for eval,
an unsalted 1,000-row sample returned 20 Hinglish rows where 96 were expected -
five times under-represented, which for a sample whose entire purpose is to let
a reviewer judge the Hinglish is the difference between useful and misleading.
Salting makes the two orderings independent.
"""

from __future__ import annotations

import gzip
import hashlib
import heapq
import json
import sys
from pathlib import Path


SALT = b"sample-v1"


def key(doc_id: str) -> int:
    return int.from_bytes(
        hashlib.blake2b(doc_id.encode(), digest_size=8, person=SALT).digest(), "big")


def main() -> int:
    out_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "out")
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 1000

    # A bounded heap: memory stays O(n) regardless of corpus size.
    heap: list[tuple[int, str]] = []
    total = 0
    for shard in sorted((out_dir / "clean").glob("*.jsonl.gz")):
        with gzip.open(shard, "rt", encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                total += 1
                row = json.loads(line)
                item = (-key(row["id"]), line.rstrip("\n"))
                if len(heap) < n:
                    heapq.heappush(heap, item)
                elif item > heap[0]:
                    heapq.heapreplace(heap, item)

    chosen = sorted(heap, key=lambda kv: -kv[0])
    target = out_dir / "sample_1000.jsonl"
    with open(target, "w", encoding="utf-8", newline="\n") as fh:
        for _k, line in chosen:
            fh.write(line + "\n")

    langs: dict[str, int] = {}
    for _k, line in chosen:
        lang = json.loads(line)["lang"]
        langs[lang] = langs.get(lang, 0) + 1
    print(f"{len(chosen)} of {total} rows -> {target}")
    print("by language:", dict(sorted(langs.items())))
    for lang, n in sorted(langs.items()):
        print(f"  {lang}: {100 * n / len(chosen):.1f}% of the sample")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
