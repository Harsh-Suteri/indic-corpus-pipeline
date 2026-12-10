#!/usr/bin/env bash
# Checks the two claims DECISIONS.md section 6 makes, on a small subset:
#   1. the same input produces byte-identical output
#   2. a run killed partway, then rerun, matches an uninterrupted run
#
#   ./verify_determinism.sh <raw_subset_dir>
set -uo pipefail
cd "$(dirname "$0")"
RAW="${1:-determinism/raw}"
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python
FILES="clean/part-0.jsonl.gz ledger.jsonl eval.jsonl contamination.jsonl"

run() { rm -rf "$1"; "$PY" src/pipeline.py "$RAW" "$1" >/dev/null 2>&1; }

echo "run A ..."; run .det_a
echo "run B ..."; run .det_b

echo "run C, killed after 3s, then rerun ..."
rm -rf .det_c
"$PY" src/pipeline.py "$RAW" .det_c >/dev/null 2>&1 &
PID=$!
sleep 3
kill "$PID" 2>/dev/null
wait "$PID" 2>/dev/null
echo "  published by the killed run: $(ls .det_c 2>/dev/null | wc -l) files (expected 0)"
"$PY" src/pipeline.py "$RAW" .det_c >/dev/null 2>&1

STATUS=0
for f in $FILES; do
  A=$(sha256sum ".det_a/$f" 2>/dev/null | cut -d' ' -f1)
  B=$(sha256sum ".det_b/$f" 2>/dev/null | cut -d' ' -f1)
  C=$(sha256sum ".det_c/$f" 2>/dev/null | cut -d' ' -f1)
  if [ "$A" = "$B" ] && [ "$A" = "$C" ]; then
    echo "  identical across all three runs: $f  ${A:0:16}"
  else
    echo "  DIFFERS: $f  A=${A:0:16} B=${B:0:16} C=${C:0:16}"
    STATUS=1
  fi
done

rm -rf .det_a .det_b .det_c
[ "$STATUS" -eq 0 ] && echo "OK" || echo "FAILED"
exit "$STATUS"
