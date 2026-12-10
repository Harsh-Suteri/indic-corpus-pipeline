#!/usr/bin/env bash
# Offline. Takes raw data already on disk and produces the full output set.
#   ./run.sh <raw_dir> <out_dir>
set -euo pipefail
cd "$(dirname "$0")"
RAW="${1:?usage: ./run.sh <raw_dir> <out_dir>}"
OUT="${2:?usage: ./run.sh <raw_dir> <out_dir>}"

PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python
"$PY" -c 'import pyarrow' 2>/dev/null || { echo "pyarrow is required: pip install -r requirements.txt"; exit 1; }

exec "$PY" src/pipeline.py "$RAW" "$OUT"
