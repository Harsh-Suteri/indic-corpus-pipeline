"""Streaming readers.

Two requirements from the brief shape this file:

* "Streaming: process the input as a stream, as if the full corpus would not
  fit in memory." Parquet is read in record batches, gzip/jsonl line by line.
  Nothing here ever holds a whole file.
* "No hardcoding: your pipeline must work on data it has never seen, including
  the file we bring to the follow-up." So the text column is *discovered*, not
  named: we flatten nested structs and pick the string field with the highest
  mean length over a sample. A source may override that in source.json when
  the file has more than one plausible text field (CMU Hinglish DoG carries
  both an English and a Hinglish rendering of every turn, and we want the
  Hinglish one) - but an unknown file needs no configuration at all.

Malformed records are counted and skipped, never fatal.
"""

from __future__ import annotations

import gzip
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

SAMPLE_ROWS = 200
BATCH_ROWS = 512
SUPPORTED = {".parquet", ".jsonl", ".gz", ".json", ".txt", ".csv", ".tsv"}


@dataclass
class Doc:
    id: str
    text: str
    source: str
    source_file: str


@dataclass
class SourceMeta:
    name: str
    url: str = ""
    license: str = ""
    downloaded: str = ""
    text_field: str | None = None

    @classmethod
    def load(cls, directory: Path) -> "SourceMeta":
        path = directory / "source.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            return cls(
                name=data.get("name", directory.name),
                url=data.get("url", ""),
                license=data.get("license", ""),
                downloaded=data.get("downloaded", ""),
                text_field=data.get("text_field"),
            )
        return cls(name=directory.name)


def _flatten(value, prefix: str = "") -> Iterator[tuple[str, object]]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _flatten(v, f"{prefix}.{k}" if prefix else k)
    else:
        yield prefix, value


def _get_path(row: dict, dotted: str):
    cur = row
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def pick_text_field(rows: list[dict], override: str | None = None) -> str | None:
    """Discover which field holds the document text."""
    if override:
        return override
    totals: dict[str, list[int]] = {}
    for row in rows:
        for key, val in _flatten(row):
            if isinstance(val, str):
                totals.setdefault(key, []).append(len(val))
    if not totals:
        return None
    # Highest mean length wins; ties broken by name so the choice is stable.
    return max(totals.items(), key=lambda kv: (sum(kv[1]) / len(kv[1]), kv[0]))[0]


def _iter_parquet(path: Path) -> Iterator[dict]:
    import pyarrow.parquet as pq

    pf = pq.ParquetFile(str(path))
    for batch in pf.iter_batches(batch_size=BATCH_ROWS):
        for row in batch.to_pylist():
            yield row


def _iter_jsonlines(path: Path) -> Iterator[dict]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                yield {"__malformed__": line[:200]}
                continue
            yield obj if isinstance(obj, dict) else {"text": str(obj)}


def _iter_text(path: Path) -> Iterator[dict]:
    with open(path, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.strip():
                yield {"text": line}


def _iter_delimited(path: Path) -> Iterator[dict]:
    import csv

    delim = "\t" if path.suffix == ".tsv" else ","
    with open(path, "rt", encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter=delim):
            yield {k: v for k, v in row.items() if k}


def _rows(path: Path) -> Iterator[dict]:
    if path.suffix == ".parquet":
        yield from _iter_parquet(path)
    elif path.suffix in {".jsonl", ".json"} or path.name.endswith((".jsonl.gz", ".json.gz")):
        yield from _iter_jsonlines(path)
    elif path.suffix == ".gz":
        yield from _iter_jsonlines(path)
    elif path.suffix in {".csv", ".tsv"}:
        yield from _iter_delimited(path)
    else:
        yield from _iter_text(path)


def source_dirs(raw_dir: Path) -> list[Path]:
    """Each immediate subdirectory is one source. A flat drop of files is one
    source named after the directory itself - which is how the follow-up file
    will arrive."""
    subs = sorted(p for p in raw_dir.iterdir() if p.is_dir())
    return subs if subs else [raw_dir]


def data_files(directory: Path) -> list[Path]:
    out = [
        p for p in sorted(directory.rglob("*"))
        if p.is_file() and p.name != "source.json"
        and (p.suffix in SUPPORTED or p.suffix == "")
    ]
    return out


def iter_documents(raw_dir: Path) -> Iterator[tuple[Doc, SourceMeta, dict]]:
    """Yield (Doc, SourceMeta, stats_delta) for every record in every source."""
    for directory in source_dirs(raw_dir):
        meta = SourceMeta.load(directory)
        for path in data_files(directory):
            sample: list[dict] = []
            buffered: list[dict] = []
            stream = _rows(path)
            for row in stream:
                buffered.append(row)
                if isinstance(row, dict):
                    sample.append(row)
                if len(sample) >= SAMPLE_ROWS:
                    break
            field = pick_text_field(sample, meta.text_field)
            if field is None:
                continue

            def emit(rows_iter: Iterator[dict], start: int) -> Iterator[tuple[Doc, SourceMeta, dict]]:
                index = start
                for row in rows_iter:
                    index += 1
                    doc_id = f"{meta.name}:{path.stem}:{index}"
                    if "__malformed__" in row:
                        yield Doc(doc_id, "", meta.name, path.name), meta, {"malformed": 1}
                        continue
                    try:
                        value = _get_path(row, field)
                    except Exception:
                        yield Doc(doc_id, "", meta.name, path.name), meta, {"malformed": 1}
                        continue
                    if not isinstance(value, str) or not value.strip():
                        yield Doc(doc_id, "", meta.name, path.name), meta, {"empty": 1}
                        continue
                    yield Doc(doc_id, value, meta.name, path.name), meta, {}

            # The sample rows were already consumed; replay them, then continue
            # streaming the rest of the file.
            yield from emit(iter(buffered), 0)
            yield from emit(stream, len(buffered))
