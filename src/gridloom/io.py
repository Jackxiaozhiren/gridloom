"""Reading and writing tabular files.

Supported inputs: ``.csv``/``.tsv`` (delimiter sniffed), ``.json`` (either a list
of objects or ``{"columns": [...], "rows": [[...]]}``), and ``.jsonl``.
Supported outputs: the same formats plus ``.md`` for pasted reports.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any, TextIO

from .engine.table import Table, from_records, infer_scalar
from .errors import DataError

SAMPLE_DIR = Path(__file__).resolve().parent / "data" / "samples"
MAX_CELL_CHARS = 80


def _dedupe(headers: Sequence[str]) -> list[str]:
    seen: dict[str, int] = {}
    out: list[str] = []
    for position, header in enumerate(headers):
        name = (header or "").strip() or f"column_{position + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 1
        out.append(name)
    return out


def _sniff_delimiter(sample: str, suffix: str) -> str:
    if suffix == ".tsv":
        return "\t"
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def read_csv_text(text: str, delimiter: str | None = None) -> Table:
    if delimiter is None:
        delimiter = _sniff_delimiter(text[:4096], "")
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    try:
        headers = next(reader)
    except StopIteration:
        raise DataError("CSV input is empty (no header row)") from None
    columns = _dedupe(headers)
    rows: list[dict[str, Any]] = []
    for line_no, raw in enumerate(reader, start=2):
        if not raw or (len(raw) == 1 and raw[0].strip() == ""):
            continue
        if len(raw) != len(columns):
            raise DataError(f"CSV row {line_no} has {len(raw)} field(s), expected {len(columns)}")
        rows.append({name: infer_scalar(value) for name, value in zip(columns, raw, strict=False)})
    return Table(columns=columns, rows=rows)


def read_csv(path: Path) -> Table:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DataError(f"{path.name} is not valid UTF-8: {exc}") from exc
    except OSError as exc:
        raise DataError(f"cannot read {path}: {exc.strerror}") from exc
    return read_csv_text(text, delimiter=_sniff_delimiter(text[:4096], path.suffix.lower()))


def _table_from_json(payload: Any, origin: str) -> Table:
    if isinstance(payload, dict):
        if "rows" in payload:
            columns = payload.get("columns")
            rows = payload["rows"]
            if not isinstance(rows, list):
                raise DataError(f"{origin}: 'rows' must be a list")
            if columns is None:
                if not rows or not isinstance(rows[0], dict):
                    raise DataError(f"{origin}: 'columns' is required for row arrays")
                return from_records(rows)
            if not isinstance(columns, list):
                raise DataError(f"{origin}: 'columns' must be a list")
            if rows and isinstance(rows[0], dict):
                return from_records(rows, [str(name) for name in columns])
            records = []
            for row in rows:
                if not isinstance(row, list):
                    raise DataError(f"{origin}: row values must be lists")
                records.append(dict(zip(columns, row, strict=False)))
            return from_records(records, [str(name) for name in columns])
        if "records" in payload:
            return _table_from_json(payload["records"], origin)
        raise DataError(f"{origin}: object must contain 'rows' or 'records'")
    if isinstance(payload, list):
        if payload and not isinstance(payload[0], dict):
            raise DataError(f"{origin}: list entries must be objects")
        return from_records(payload)
    raise DataError(f"{origin}: expected a list of objects")


def read_json_text(text: str, origin: str = "input") -> Table:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DataError(f"{origin} is not valid JSON: {exc.msg}") from exc
    return _table_from_json(payload, origin)


def read_json(path: Path) -> Table:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DataError(f"{path.name} is not valid JSON: {exc.msg}") from exc
    except OSError as exc:
        raise DataError(f"cannot read {path}: {exc.strerror}") from exc
    return _table_from_json(payload, path.name)


def read_jsonl(path: Path) -> Table:
    records = []
    try:
        with path.open(encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise DataError(f"{path.name}:{line_no} is not valid JSON: {exc.msg}") from exc
                if not isinstance(record, dict):
                    raise DataError(f"{path.name}:{line_no} must be a JSON object")
                records.append(record)
    except OSError as exc:
        raise DataError(f"cannot read {path}: {exc.strerror}") from exc
    return from_records(records)


def load_table(path: str | Path, max_rows: int | None = None) -> Table:
    target = Path(path).expanduser()
    if not target.exists():
        # Bare names fall back to bundled samples: --input orders.csv just works.
        if not target.is_absolute() and len(target.parts) == 1:
            try:
                target = resolve_sample(target.name)
            except DataError:
                raise DataError(f"input file not found: {path}") from None
        else:
            raise DataError(f"input file not found: {target}")
    suffix = target.suffix.lower()
    if suffix in {".csv", ".tsv", ".txt"}:
        table = read_csv(target)
    elif suffix == ".json":
        table = read_json(target)
    elif suffix in {".jsonl", ".ndjson"}:
        table = read_jsonl(target)
    else:
        raise DataError(
            f"unsupported input format {suffix or '(none)'}; use .csv, .tsv, .json or .jsonl"
        )
    if max_rows is not None and len(table) > max_rows:
        raise DataError(f"{target.name} has {len(table)} rows, above the {max_rows} row limit")
    return table


# --------------------------------------------------------------------------
# writing
# --------------------------------------------------------------------------
def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def write_csv_stream(table: Table, handle: TextIO) -> None:
    writer = csv.writer(handle, lineterminator="\n")
    writer.writerow(table.columns)
    for row in table.rows:
        writer.writerow([_cell_text(row.get(name)) for name in table.columns])


def to_json_records(table: Table, limit: int | None = None) -> list[dict[str, Any]]:
    return table.records(limit)


def to_markdown(table: Table, limit: int = 50) -> str:
    def esc(text: str) -> str:
        flat = text.replace("|", "\\|").replace("\n", " ")
        return flat if len(flat) <= MAX_CELL_CHARS else flat[: MAX_CELL_CHARS - 1] + "…"

    header = "| " + " | ".join(esc(name) for name in table.columns) + " |"
    divider = "| " + " | ".join("---" for _ in table.columns) + " |"
    lines = [header, divider]
    for row in table.rows[:limit]:
        lines.append(
            "| " + " | ".join(esc(_cell_text(row.get(name))) for name in table.columns) + " |"
        )
    if len(table) > limit:
        lines.append(f"\n_Showing {limit} of {len(table)} rows._")
    return "\n".join(lines)


def write_table(table: Table, path: str | Path, fmt: str | None = None) -> Path:
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    chosen = (fmt or target.suffix.lstrip(".") or "csv").lower()
    try:
        if chosen == "csv":
            with target.open("w", encoding="utf-8", newline="") as handle:
                write_csv_stream(table, handle)
        elif chosen in {"json", "jsonl", "ndjson"}:
            payload = to_json_records(table)
            if chosen == "json":
                target.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            else:
                target.write_text(
                    "\n".join(json.dumps(row, ensure_ascii=False) for row in payload),
                    encoding="utf-8",
                )
        elif chosen in {"md", "markdown"}:
            target.write_text(to_markdown(table), encoding="utf-8")
        else:
            raise DataError(f"unsupported output format {chosen!r}; use csv, json or md")
    except OSError as exc:
        raise DataError(f"cannot write {target}: {exc.strerror}") from exc
    return target


# --------------------------------------------------------------------------
# bundled samples
# --------------------------------------------------------------------------
def sample_paths() -> list[Path]:
    if not SAMPLE_DIR.exists():
        return []
    return sorted(path for path in SAMPLE_DIR.iterdir() if path.suffix.lower() in {".csv", ".json"})


def resolve_sample(name: str) -> Path:
    """Resolve a bundled sample by id, refusing path traversal."""
    candidate = name.strip()
    if candidate.endswith((".csv", ".json")):
        candidate = candidate.rsplit(".", 1)[0]
    if not candidate or "/" in candidate or "\\" in candidate or candidate.startswith("."):
        raise DataError(f"invalid dataset name {name!r}")
    for path in sample_paths():
        if path.stem == candidate:
            return path
    available = ", ".join(path.stem for path in sample_paths()) or "(none)"
    raise DataError(f"unknown dataset {name!r}; available: {available}")


def read_text_source(source: str, origin: str = "input") -> Table:
    text = source.strip()
    if not text:
        raise DataError(f"{origin} is empty")
    return read_csv_text(source)


__all__ = [
    "SAMPLE_DIR",
    "load_table",
    "read_csv_text",
    "read_json_text",
    "resolve_sample",
    "to_markdown",
    "write_table",
]
