#!/usr/bin/env bash
# Fetches the raw corpora. NOT part of the pipeline: run.sh works offline.
# Every byte written under raw/ is exactly what the source served.
set -euo pipefail
cd "$(dirname "$0")"
RAW="${1:-raw}"

mkdir -p "$RAW/wikipedia_hi" "$RAW/cmu_hinglish_dog"

echo "[1/2] Hindi Wikipedia (wikimedia/wikipedia, 20231101.hi) - CC BY-SA 4.0"
curl -L --fail --retry 3 -o "$RAW/wikipedia_hi/part-0.parquet" \
  "https://huggingface.co/api/datasets/wikimedia/wikipedia/parquet/20231101.hi/train/0.parquet"

echo "[2/2] CMU Hinglish DoG (festvox/cmu_hinglish_dog) - romanised Hindi"
for split in train validation test; do
  curl -L --fail --retry 3 -o "$RAW/cmu_hinglish_dog/$split.parquet" \
    "https://huggingface.co/api/datasets/festvox/cmu_hinglish_dog/parquet/default/$split/0.parquet"
done

# source.json carries the metadata the manifest needs (name, url, license,
# download date) and, where a file has more than one plausible text column,
# which one to read. A source without it is auto-detected.
cat > "$RAW/wikipedia_hi/source.json" <<'JSON'
{
  "name": "wikipedia_hi",
  "url": "https://huggingface.co/datasets/wikimedia/wikipedia (config 20231101.hi, train shard 0)",
  "license": "CC BY-SA 4.0 and GFDL (Wikipedia text)",
  "downloaded": "2026-12-10",
  "text_field": "text"
}
JSON

cat > "$RAW/cmu_hinglish_dog/source.json" <<'JSON'
{
  "name": "cmu_hinglish_dog",
  "url": "https://huggingface.co/datasets/festvox/cmu_hinglish_dog",
  "license": "CC BY-SA 4.0 (per the dataset card)",
  "downloaded": "2026-12-10",
  "text_field": "translation.hi_en"
}
JSON

echo
echo "Raw sizes:"
du -sh "$RAW"/* 2>/dev/null || true
echo "Done. Hashes are recorded by run.sh into <out_dir>/manifest.json."
