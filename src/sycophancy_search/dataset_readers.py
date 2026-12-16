"""Bounded, read-only dataset readers for user-supplied or lawfully downloaded files.

Supported: CSV, TSV, JSON (array of objects, or an object holding one), JSON
Lines, Parquet (needs ``pyarrow``) and Excel ``.xlsx`` (needs ``openpyxl``).

Safety rules, enforced before any parsing:

* Size, row, column, cell and nesting limits; anything over a limit is either
  truncated with an explicit flag or refused, never silently dropped.
* No code runs. Spreadsheet formulas are never evaluated (only cached values are
  read), macro-enabled workbooks are refused, and formula-like text cells are
  flagged so a later CSV export cannot turn them into spreadsheet injection.
* Archives are never extracted. The only zip container read is ``.xlsx``, and
  only after its member list, total uncompressed size and compression ratio pass
  checks, read in memory.
* The declared format must match the file signature.

The result is an ingested-dataset profile (``record_type`` ``dataset_ingested``),
distinct from a search result describing a dataset that was not read.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable
import csv
import datetime as _dt
import hashlib
import io
import json
import re
import zipfile

SUPPORTED_FORMATS = ("csv", "tsv", "json", "jsonl", "parquet", "xlsx")
_EXTENSIONS = {".csv": "csv", ".tsv": "tsv", ".tab": "tsv", ".json": "json", ".jsonl": "jsonl",
               ".ndjson": "jsonl", ".parquet": "parquet", ".xlsx": "xlsx"}
_REFUSED_EXTENSIONS = {
    ".xlsm": "macro-enabled workbooks are not read", ".xlsb": "binary workbooks are not read",
    ".xls": "legacy binary workbooks are not read", ".zip": "archives are not extracted",
    ".gz": "archives are not extracted", ".tgz": "archives are not extracted", ".tar": "archives are not extracted",
    ".bz2": "archives are not extracted", ".xz": "archives are not extracted", ".7z": "archives are not extracted",
    ".rar": "archives are not extracted", ".pkl": "pickle files can execute code and are not read",
    ".pickle": "pickle files can execute code and are not read", ".npy": "binary arrays are not read",
    ".h5": "HDF5 files are not read", ".sav": "proprietary statistics files are not read",
}
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class DatasetReadError(ValueError):
    """A file could not be read safely; the message never contains cell contents."""


@dataclass(frozen=True)
class ReadLimits:
    max_bytes: int = 50 * 1024 * 1024
    max_rows: int = 100_000
    max_columns: int = 500
    max_cell_chars: int = 10_000
    max_json_depth: int = 32
    preview_rows: int = 20
    sample_values: int = 5
    max_xlsx_uncompressed: int = 200 * 1024 * 1024
    max_xlsx_ratio: float = 100.0
    max_xlsx_members: int = 2_000
    max_parquet_uncompressed: int = 200 * 1024 * 1024


@dataclass
class _Table:
    columns: list[str]
    rows: list[list[Any]]
    warnings: list[str] = field(default_factory=list)
    truncated: bool = False
    total_rows_seen: int = 0
    encoding: str = ""
    sheets: list[str] = field(default_factory=list)
    # 1-based data-row numbers with a structural problem (ragged rows, invalid JSON lines).
    parse_issues: list[dict[str, Any]] = field(default_factory=list)


def detect_format(path: Path, declared_format: str | None = None) -> str:
    suffix = path.suffix.lower()
    if suffix in _REFUSED_EXTENSIONS:
        raise DatasetReadError(f"Refused {suffix} file: {_REFUSED_EXTENSIONS[suffix]}.")
    fmt = (declared_format or "").strip().lower() or _EXTENSIONS.get(suffix, "")
    if fmt not in SUPPORTED_FORMATS:
        raise DatasetReadError("Unsupported dataset format; supported: " + ", ".join(SUPPORTED_FORMATS) + ".")
    return fmt


def _check_signature(fmt: str, head: bytes, tail: bytes) -> None:
    is_zip = head.startswith(b"PK\x03\x04")
    is_parquet = head.startswith(b"PAR1") and tail.endswith(b"PAR1")
    if fmt == "xlsx" and not is_zip:
        raise DatasetReadError("File content does not match the declared xlsx format.")
    if fmt == "parquet" and not is_parquet:
        raise DatasetReadError("File content does not match the declared parquet format.")
    if fmt in {"csv", "tsv", "json", "jsonl"}:
        wide = wide_encoding_bom(head)
        if wide:
            raise DatasetReadError(f"File is {wide} text; save it as UTF-8 and upload it again.")
        if is_zip or is_parquet or head.startswith((b"\x1f\x8b", b"BZh", b"\xfd7zXZ", b"7z\xbc\xaf")):
            raise DatasetReadError("File content is binary or compressed, not the declared text format.")
        if b"\x00" in head:
            raise DatasetReadError("File content contains NUL bytes; not a text dataset.")


_WIDE_BOMS = ((b"\x00\x00\xfe\xff", "UTF-32"), (b"\xff\xfe\x00\x00", "UTF-32"),
              (b"\xfe\xff", "UTF-16"), (b"\xff\xfe", "UTF-16"))


def wide_encoding_bom(head: bytes) -> str:
    """Return ``UTF-16``/``UTF-32`` when the bytes start with that byte-order mark, else ``""``."""
    for bom, label in _WIDE_BOMS:
        if head.startswith(bom):
            return label
    return ""


def _decode(data: bytes) -> tuple[str, str, list[str]]:
    wide = wide_encoding_bom(data[:4])
    if wide:
        raise DatasetReadError(f"File is {wide} text; save it as UTF-8 and upload it again.")
    try:
        return data.decode("utf-8-sig"), "utf-8", []
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1252"), "cp1252", ["File is not valid UTF-8; decoded as Windows-1252. Check characters."]
    except UnicodeDecodeError:
        raise DatasetReadError("File is not valid UTF-8 or Windows-1252 text.") from None


def _cell(value: Any, limits: ReadLimits, flags: dict[str, int]) -> Any:
    if isinstance(value, str):
        if len(value) > limits.max_cell_chars:
            flags["cells_truncated"] = flags.get("cells_truncated", 0) + 1
            value = value[: limits.max_cell_chars]
        if value.startswith(_FORMULA_PREFIXES) and not _looks_numeric(value):
            flags["formula_like_cells"] = flags.get("formula_like_cells", 0) + 1
    return value


def _looks_numeric(text: str) -> bool:
    return bool(re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?", text.strip()))


def _unique_columns(raw: Iterable[Any]) -> tuple[list[str], list[str]]:
    seen: dict[str, int] = {}
    out, warnings = [], []
    for i, name in enumerate(raw):
        text = str(name).strip() if name not in (None, "") else ""
        if not text:
            text = f"column_{i + 1}"
            warnings.append(f"Column {i + 1} has no header; named {text}.")
        if text in seen:
            seen[text] += 1
            new = f"{text}_{seen[text]}"
            warnings.append(f"Duplicate column header {text!r} renamed to {new!r}.")
            text = new
        else:
            seen[text] = 1
        out.append(text)
    return out, warnings


def _read_delimited(data: bytes, delimiter: str, limits: ReadLimits) -> _Table:
    text, encoding, warnings = _decode(data)
    csv.field_size_limit(max(limits.max_cell_chars * 4, 131072))
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=False)
    try:
        header = next(reader)
    except StopIteration:
        raise DatasetReadError("Dataset is empty.") from None
    except csv.Error as exc:
        raise DatasetReadError(f"Malformed header row: {type(exc).__name__}.") from None
    if len(header) > limits.max_columns:
        raise DatasetReadError(f"Dataset has {len(header)} columns; the limit is {limits.max_columns}.")
    columns, header_warnings = _unique_columns(header)
    warnings += header_warnings
    rows, ragged, truncated, seen = [], 0, False, 0
    issues: list[dict[str, Any]] = []
    try:
        for row in reader:
            if not row:
                continue
            seen += 1
            if seen > limits.max_rows:
                truncated = True
                continue
            if len(row) != len(columns):
                ragged += 1
                if len(issues) < 1000:
                    issues.append({"row": seen, "issue": "field_count_mismatch", "fields": len(row),
                                   "expected": len(columns)})
                row = (row + [None] * len(columns))[: len(columns)]
            rows.append(row)
    except csv.Error as exc:
        raise DatasetReadError(f"Malformed row after data row {seen}: {type(exc).__name__}.") from None
    if ragged:
        warnings.append(f"{ragged} row(s) had a different number of fields than the header; padded or cut to fit.")
    return _Table(columns, rows, warnings, truncated, seen, encoding, parse_issues=issues)


def _bracket_depth_exceeds(text: str, limit: int) -> bool:
    """Scan JSON text for container nesting deeper than ``limit`` without recursing.

    ``json.loads`` recurses per nesting level, so a file of a few hundred
    thousand ``[`` characters would raise ``RecursionError`` (or worse) before
    any depth check on the parsed value could run. This linear scan runs first.
    """
    depth, in_string, escaped = 0, False, False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            if depth > limit:
                return True
        elif ch in "]}":
            depth -= 1
    return False


def _depth(value: Any, limit: int) -> None:
    stack = [(value, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > limit:
            raise DatasetReadError(f"JSON nesting is deeper than {limit} levels.")
        if isinstance(node, dict):
            stack.extend((v, depth + 1) for v in node.values())
        elif isinstance(node, list):
            stack.extend((v, depth + 1) for v in node)


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise DatasetReadError("JSON object repeats a key; the value to keep is ambiguous.")
        out[key] = value
    return out


def _records_to_table(records: list[Any], limits: ReadLimits, warnings: list[str], encoding: str) -> _Table:
    if not records:
        raise DatasetReadError("Dataset has no records.")
    columns: list[str] = []
    non_objects = 0
    seen_total = len(records)
    truncated = seen_total > limits.max_rows
    kept = records[: limits.max_rows]
    for rec in kept:
        if not isinstance(rec, dict):
            non_objects += 1
            continue
        for key in rec:
            if key not in columns:
                columns.append(str(key))
                if len(columns) > limits.max_columns:
                    raise DatasetReadError(f"Dataset has more than {limits.max_columns} distinct fields.")
    if non_objects == len(kept):
        columns = ["value"]
        rows = [[rec] for rec in kept]
    else:
        if non_objects:
            warnings.append(f"{non_objects} record(s) were not JSON objects and were skipped.")
        rows = []
        for rec in kept:
            if isinstance(rec, dict):
                rows.append([_jsonish(rec.get(c)) for c in columns])
    return _Table(columns, rows, warnings, truncated, seen_total, encoding)


def _jsonish(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, ensure_ascii=False)
    return value


def _read_json(data: bytes, limits: ReadLimits) -> _Table:
    text, encoding, warnings = _decode(data)
    if _bracket_depth_exceeds(text, limits.max_json_depth):
        raise DatasetReadError(f"JSON nesting is deeper than {limits.max_json_depth} levels.")
    try:
        payload = json.loads(text, object_pairs_hook=_no_duplicate_keys,
                             parse_constant=lambda c: (_ for _ in ()).throw(DatasetReadError("JSON contains NaN or Infinity.")))
    except json.JSONDecodeError as exc:
        raise DatasetReadError(f"Malformed JSON at line {exc.lineno}, column {exc.colno}.") from None
    _depth(payload, limits.max_json_depth)
    if isinstance(payload, dict):
        lists = [(k, v) for k, v in payload.items() if isinstance(v, list)]
        if len(lists) != 1:
            raise DatasetReadError("JSON object must hold exactly one list of records, or be a list itself.")
        warnings.append(f"Records read from the {lists[0][0]!r} field.")
        payload = lists[0][1]
    if not isinstance(payload, list):
        raise DatasetReadError("JSON dataset must be a list of records.")
    return _records_to_table(payload, limits, warnings, encoding)


def _read_jsonl(data: bytes, limits: ReadLimits) -> _Table:
    text, encoding, warnings = _decode(data)
    records, bad, seen = [], [], 0
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        seen += 1
        if len(records) >= limits.max_rows:
            continue  # counted, not parsed
        try:
            if _bracket_depth_exceeds(line, limits.max_json_depth):
                raise DatasetReadError("too deep")
            value = json.loads(line, object_pairs_hook=_no_duplicate_keys)
            _depth(value, limits.max_json_depth)
            records.append(value)
        except (json.JSONDecodeError, DatasetReadError, RecursionError):
            bad.append(number)
    if bad:
        warnings.append(f"{len(bad)} line(s) were not valid JSON and were skipped (first: line {bad[0]}).")
    if not records:
        raise DatasetReadError("JSON Lines file has no valid records.")
    table = _records_to_table(records, limits, warnings, encoding)
    table.parse_issues = [{"row": n, "issue": "invalid_json_line"} for n in bad[:1000]]
    table.total_rows_seen = seen
    table.truncated = seen - len(bad) > len(records)
    return table


def _read_parquet(path: Path, limits: ReadLimits) -> _Table:
    try:
        import pyarrow.parquet as pq
    except ImportError:
        raise DatasetReadError("Parquet reading needs the optional pyarrow package, which is not installed.") from None
    try:
        pf = pq.ParquetFile(str(path))
    except Exception as exc:
        raise DatasetReadError(f"Malformed Parquet file ({type(exc).__name__}).") from None
    schema = pf.schema_arrow
    if len(schema.names) > limits.max_columns:
        raise DatasetReadError(f"Dataset has {len(schema.names)} columns; the limit is {limits.max_columns}.")
    columns, warnings = _unique_columns(schema.names)
    total = pf.metadata.num_rows
    meta = pf.metadata
    uncompressed = sum(meta.row_group(i).total_byte_size for i in range(meta.num_row_groups))
    if uncompressed > limits.max_parquet_uncompressed:
        raise DatasetReadError("Parquet uncompressed size is over the limit (possible decompression bomb).")
    rows: list[list[Any]] = []
    for batch in pf.iter_batches(batch_size=4096):
        for rec in batch.to_pylist():
            if len(rows) >= limits.max_rows:
                break
            rows.append([_jsonish(_plain(v)) for v in rec.values()])
        if len(rows) >= limits.max_rows:
            break
    return _Table(columns, rows, warnings, total > limits.max_rows, total, "binary")


def _plain(value: Any) -> Any:
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    return value


def _check_xlsx_container(data: bytes, limits: ReadLimits) -> None:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise DatasetReadError("Malformed xlsx container.") from None
    with zf:
        infos = zf.infolist()
        if len(infos) > limits.max_xlsx_members:
            raise DatasetReadError("Workbook container has too many members.")
        names = {i.filename for i in infos}
        for info in infos:
            name = info.filename
            if name.startswith("/") or ".." in name.split("/") or "\\" in name:
                raise DatasetReadError("Workbook container has an unsafe member path.")
            if name.lower().endswith("vbaproject.bin"):
                raise DatasetReadError("Workbook contains macros; macro-enabled workbooks are not read.")
            if info.flag_bits & 0x1:
                raise DatasetReadError("Workbook container is encrypted.")
            if info.compress_size and info.file_size / info.compress_size > limits.max_xlsx_ratio:
                raise DatasetReadError("Workbook member compression ratio is too high (possible zip bomb).")
        total = sum(i.file_size for i in infos)
        if total > limits.max_xlsx_uncompressed:
            raise DatasetReadError("Workbook uncompressed size is over the limit (possible zip bomb).")
        if "xl/workbook.xml" not in names:
            raise DatasetReadError("File is a zip archive but not an Excel workbook.")
        if any(n.lower().startswith("xl/externallinks/") for n in names):
            raise DatasetReadError("Workbook links to external workbooks; it is not read.")
        # Entity declarations in workbook XML are how "billion laughs" and external-entity
        # attacks work; a genuine Excel file never contains a DTD. Sizes were checked above.
        for info in infos:
            if info.filename.lower().endswith((".xml", ".rels", ".vml")):
                with zf.open(info) as member:
                    head = member.read(min(info.file_size, 1024 * 1024)).lower()
                if b"<!doctype" in head or b"<!entity" in head:
                    raise DatasetReadError("Workbook XML declares a DTD or entities; it is not read.")


def _read_xlsx(data: bytes, limits: ReadLimits, sheet: str | None) -> _Table:
    _check_xlsx_container(data, limits)
    try:
        import openpyxl
    except ImportError:
        raise DatasetReadError("Excel reading needs the optional openpyxl package, which is not installed.") from None
    try:
        # read_only streams rows; data_only returns cached values and never evaluates formulas.
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    except Exception as exc:
        raise DatasetReadError(f"Malformed workbook ({type(exc).__name__}).") from None
    try:
        sheets = list(wb.sheetnames)
        if sheet is not None and sheet not in sheets:
            raise DatasetReadError("Requested sheet is not in the workbook.")
        ws = wb[sheet or sheets[0]]
        rows_iter = ws.iter_rows(values_only=True)
        try:
            header = next(rows_iter)
        except StopIteration:
            raise DatasetReadError("Worksheet is empty.") from None
        while header and header[-1] in (None, ""):
            header = header[:-1]
        if len(header) > limits.max_columns:
            raise DatasetReadError(f"Worksheet has {len(header)} columns; the limit is {limits.max_columns}.")
        columns, warnings = _unique_columns(header)
        if len(sheets) > 1:
            warnings.append(f"Workbook has {len(sheets)} sheets; read {ws.title!r} only.")
        rows, seen, truncated = [], 0, False
        for raw in rows_iter:
            if raw is None or all(v in (None, "") for v in raw):
                continue
            seen += 1
            if seen > limits.max_rows:
                truncated = True
                continue
            row = [_plain(v) for v in list(raw)[: len(columns)]]
            rows.append(row + [None] * (len(columns) - len(row)))
        return _Table(columns, rows, warnings, truncated, seen, "binary", sheets)
    finally:
        wb.close()


_INT = re.compile(r"^[+-]?\d+$")
_FLOAT = re.compile(r"^[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$")
_BOOL = {"true", "false"}
_NULLS = {"", "na", "n/a", "nan", "null", "none", "-"}


def _infer(values: list[Any]) -> str:
    kinds = set()
    for v in values:
        if v is None:
            continue
        if isinstance(v, bool):
            kinds.add("boolean")
        elif isinstance(v, int):
            kinds.add("integer")
        elif isinstance(v, float):
            kinds.add("number")
        else:
            s = str(v).strip()
            if s.lower() in _NULLS:
                continue
            if s.lower() in _BOOL:
                kinds.add("boolean")
            elif _INT.match(s):
                kinds.add("integer")
            elif _FLOAT.match(s):
                kinds.add("number")
            elif _DATE.match(s):
                kinds.add("date")
            else:
                kinds.add("string")
    if not kinds:
        return "empty"
    if kinds <= {"integer", "number"}:
        return "number" if "number" in kinds else "integer"
    return kinds.pop() if len(kinds) == 1 else "mixed"


def _is_null(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip().lower() in _NULLS)


def read_dataset(path: str | Path, *, declared_format: str | None = None, sheet: str | None = None,
                 limits: ReadLimits | None = None, source_record_id: str | None = None) -> dict[str, Any]:
    """Read a local dataset file within limits and return an ingested-dataset profile."""
    return read_dataset_table(path, declared_format=declared_format, sheet=sheet, limits=limits,
                              source_record_id=source_record_id)["profile"]


def read_dataset_table(path: str | Path, *, declared_format: str | None = None, sheet: str | None = None,
                       limits: ReadLimits | None = None, source_record_id: str | None = None) -> dict[str, Any]:
    """Like :func:`read_dataset`, but also return the bounded rows for validation.

    Returns ``{"profile", "columns", "rows", "parse_issues"}``. ``rows`` holds at most
    ``limits.max_rows`` lists in column order, after cell bounding; nothing is evaluated.
    """
    limits = limits or ReadLimits()
    p = Path(path)
    if p.is_symlink():
        raise DatasetReadError("Symbolic links are not read; pass the file itself.")
    if not p.is_file():
        raise DatasetReadError("Dataset path is not a regular file.")
    fmt = detect_format(p, declared_format)
    size = p.stat().st_size
    if size == 0:
        raise DatasetReadError("Dataset is empty.")
    if size > limits.max_bytes:
        raise DatasetReadError(f"Dataset is {size} bytes; the limit is {limits.max_bytes} bytes.")
    data = p.read_bytes()
    if len(data) > limits.max_bytes:  # file grew between stat and read
        raise DatasetReadError("Dataset changed size while being read.")
    _check_signature(fmt, data[:8], data[-8:])
    if fmt == "csv":
        table = _read_delimited(data, ",", limits)
    elif fmt == "tsv":
        table = _read_delimited(data, "\t", limits)
    elif fmt == "json":
        table = _read_json(data, limits)
    elif fmt == "jsonl":
        table = _read_jsonl(data, limits)
    elif fmt == "parquet":
        table = _read_parquet(p, limits)
    else:
        table = _read_xlsx(data, limits, sheet)

    flags: dict[str, int] = {}
    rows = [[_cell(v, limits, flags) for v in row] for row in table.rows]
    profile_columns = []
    for idx, name in enumerate(table.columns):
        values = [r[idx] if idx < len(r) else None for r in rows]
        non_null = [v for v in values if not _is_null(v)]
        samples = []
        for v in non_null:
            if v not in samples:
                samples.append(v)
            if len(samples) >= limits.sample_values:
                break
        profile_columns.append({"name": name, "inferred_type": _infer(values),
                                "null_count": len(values) - len(non_null),
                                "distinct_sampled": len(set(map(str, non_null[:1000]))), "sample_values": samples})
    warnings = list(table.warnings)
    if flags.get("formula_like_cells"):
        warnings.append(f"{flags['formula_like_cells']} cell(s) start with a formula character; they are kept as "
                        "text and must be escaped before any spreadsheet export.")
    if flags.get("cells_truncated"):
        warnings.append(f"{flags['cells_truncated']} cell(s) were longer than {limits.max_cell_chars} characters "
                        "and were cut.")
    if table.truncated:
        warnings.append(f"Only the first {limits.max_rows} of {table.total_rows_seen} rows were read.")
    profile = {
        "record_type": "dataset_ingested",
        "format": fmt,
        "file_name": p.name,
        "size_bytes": size,
        "sha256": hashlib.sha256(data).hexdigest(),
        "encoding": table.encoding,
        "sheets": table.sheets,
        "row_count_read": len(rows),
        "row_count_seen": table.total_rows_seen,
        "truncated": table.truncated,
        "column_count": len(table.columns),
        "columns": profile_columns,
        "preview": [dict(zip(table.columns, r)) for r in rows[: limits.preview_rows]],
        "warnings": warnings,
        "safety": {"formulas_evaluated": False, "macros_executed": False, "archives_extracted": False,
                   "formula_like_cells": flags.get("formula_like_cells", 0)},
        "source_record_id": source_record_id,
        "licence_note": "Reading a file does not establish a licence; carry the licence from the source record.",
    }
    return {"profile": profile, "columns": list(table.columns), "rows": rows,
            "parse_issues": list(table.parse_issues)}


def escape_for_spreadsheet(value: Any) -> Any:
    """Prefix formula-like text with an apostrophe so exported CSV cannot run as a formula."""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES) and not _looks_numeric(value):
        return "'" + value
    return value
