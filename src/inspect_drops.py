"""Show real examples of what each filter dropped, for the DECISIONS.md writeup.

    python src/inspect_drops.py <raw_dir> <out_dir> [reason] [n]

The brief asks for "three documents your filters removed that they shouldn't
have, or your argument that there are none". That is a judgement call, and it
needs eyes on actual text - so this prints the text of dropped documents by
reason, straight from raw, re-reading only the ids the ledger named.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from normalize import normalize_for_text
from readers import iter_documents


def main() -> int:
    raw_dir = Path(sys.argv[1])
    out_dir = Path(sys.argv[2])
    want_reason = sys.argv[3] if len(sys.argv) > 3 else None
    limit = int(sys.argv[4]) if len(sys.argv) > 4 else 5

    wanted: dict[str, dict] = {}
    with open(out_dir / "ledger.jsonl", encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            if row["status"] != "dropped":
                continue
            if want_reason and row["reason"] != want_reason:
                continue
            if len([r for r in wanted.values() if r["reason"] == row["reason"]]) >= limit:
                continue
            wanted[row["id"]] = row

    for doc, _meta, delta in iter_documents(raw_dir):
        if doc.id not in wanted or delta:
            continue
        row = wanted.pop(doc.id)
        text = normalize_for_text(doc.text)
        print(f"--- {doc.id}  [{row['stage']}/{row['reason']}]  "
              f"{len(text)} chars  evidence={row.get('evidence')}")
        print(text[:400])
        print()
        if not wanted:
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
