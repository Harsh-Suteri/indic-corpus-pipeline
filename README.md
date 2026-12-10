# Flam assignment: a clean Indic training corpus

Hindi and Hinglish, collected from public sources, cleaned and deduplicated,
with an eval set that is checked for leakage into training.

```bash
pip install -r requirements.txt
./download.sh raw                 # network. fetches the two sources into raw/
./run.sh raw out                  # offline. the whole pipeline (~10 min)
python src/sample.py out          # the 1000-row sample
python src/report.py raw out > DECISIONS.md
python -m pytest tests/ -q        # 38 tests
```

Outputs land in `out/`:

| File | Contents |
|---|---|
| `clean/part-0.jsonl.gz` | one row per kept document: `id`, `text`, `lang`, `source` |
| `ledger.jsonl` | one row per input document: `id`, `status`, `stage`, `reason`, `dup_of` |
| `eval.jsonl` | the held-out eval set |
| `contamination.jsonl` | one row per affected eval item: `eval_id`, `train_ids`, `method` |
| `eval_excluded_boilerplate.jsonl` | eval items rejected as templated rather than leaked |
| `manifest.json` | sources, input file hashes, every threshold, counts per stage |
| `near_pairs_sample.jsonl` | scored pairs either side of the dedup threshold |
| `sample_1000.jsonl` | the 1000-row sample (`python src/sample.py out`) |

One run on these sources: **91,509 input records → 65,349 training documents +
198 eval items**, 580s, 38 tests passing.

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
| `src/report.py` | Generates DECISIONS.md from the run's artifacts |
| `src/sample.py` | The 1000-row sample, chosen by a salted hash of the id |
| `src/inspect_drops.py` | Prints the text of documents a filter dropped, by reason |
| `verify_determinism.sh` | Checks that reruns, and a killed rerun, are byte-identical |
