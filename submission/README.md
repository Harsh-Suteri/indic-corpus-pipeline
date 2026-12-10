# What is in here

The brief asks for the eval set and a 1,000-row sample of the cleaned output,
not the full dataset. These are the artifacts of the run described in
`../DECISIONS.md`.

| File | Rows | Contents |
|---|---|---|
| `eval.jsonl` | 198 | The held-out eval set: 98 `hi`, 100 `hi-Latn` |
| `sample_1000.jsonl` | 1,000 | Random sample of the cleaned corpus, by salted hash of the document id |
| `eval_excluded_boilerplate.jsonl` | 36 | Eval items rejected as templated rather than leaked (DECISIONS.md section 5) |
| `contamination.jsonl` | 12 | Eval items found in training, with the matching training ids and method |
| `near_pairs_sample.jsonl` | 300 | Scored pairs within 0.15 of the dedup threshold (DECISIONS.md section 3) |
| `ledger_sample.jsonl` | - | Up to 20 ledger rows per status/stage/reason, so every code path is visible |
| `manifest.json` | - | Sources, input file hashes, every threshold in force, counts per stage |

The full cleaned corpus is 65,349 documents / 63 MB gzipped and is not included.
Rebuild it with `./download.sh raw && ./run.sh raw out`; `manifest.json` carries
the input file hashes to confirm you fetched the same bytes.
