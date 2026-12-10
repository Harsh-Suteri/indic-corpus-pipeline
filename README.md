# Flam assignment: a clean Indic training corpus

Hindi and Hinglish, collected from public sources, cleaned and deduplicated,
with an eval set that is checked for leakage into training.

```bash
pip install -r requirements.txt
./download.sh raw        # network. fetches the two sources into raw/
./run.sh raw out         # offline. the whole pipeline
python -m pytest tests/ -q
```

Outputs land in `out/`: `clean/`, `ledger.jsonl`, `eval.jsonl`,
`contamination.jsonl`, `manifest.json`.

The decisions, the numbers from a real run, and what I would do next are in
[DECISIONS.md](DECISIONS.md).

| Path | What it is |
|---|---|
| `download.sh` | Fetches the raw data. Writes `source.json` per source (name, url, license, date). |
| `run.sh` | Offline entry point: `./run.sh <raw_dir> <out_dir>` |
| `src/normalize.py` | Devanagari-aware normalization; separate text and comparison forms |
| `src/langid.py` | `hi` / `hi-Latn` / `en` / `other` from the characters, not source labels |
| `src/quality.py` | Quality filters, each stating what it protects as well as what it drops |
| `src/pii.py` | Phone, email, Aadhaar (Verhoeff-validated), PAN |
| `src/dedup.py` | SHA-256 exact, MinHash + LSH near-duplicate |
| `src/translit.py` | Coarse Devanagari to Latin, for the cross-script leak check |
| `src/readers.py` | Streaming readers; the text column is discovered, not hardcoded |
| `src/pipeline.py` | The orchestrator |
