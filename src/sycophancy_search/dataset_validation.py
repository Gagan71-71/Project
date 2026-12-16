"""Schema validation for an uploaded or read dataset, with a structured validation report.

A schema is a small JSON object modelled on the Frictionless Table Schema::

    {"fields": [{"name": "id", "type": "integer", "required": true, "nullable": false,
                 "constraints": {"unique": true}},
                {"name": "glucose", "type": "number", "constraints": {"minimum": 0}},
                {"name": "arm", "type": "string", "constraints": {"enum": ["control", "treated"]}}],
     "allow_extra_columns": true,
     "missing_values": ["", "NA"]}

* ``required`` (default true): the column must be present.
* ``nullable`` (default true): whether a missing value is allowed. Frictionless's
  ``constraints.required: true`` is read as ``nullable: false``.
* ``type``: ``string``, ``integer``, ``number``, ``boolean``, ``date``, ``datetime`` or ``any``.

The report names columns, check codes, counts and 1-based data-row numbers. It never
echoes cell values, so it can be shared without leaking the data it describes.
Validation runs only over the rows the bounded reader kept; when the file was
truncated the report says so and cannot be ``valid``.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Iterable, Mapping, Sequence
import hashlib
import json
import math
import re

REPORT_SCHEMA = "formidable-dataset-validation-v1"
FIELD_TYPES = ("string", "integer", "number", "boolean", "date", "datetime", "any")
DEFAULT_MISSING_VALUES = ("", "na", "n/a", "nan", "null", "none", "-")
MAX_FIELDS = 500
MAX_ENUM = 1_000
MAX_ROWS_LISTED = 20
_INT = re.compile(r"^[+-]?\d+$")
_FLOAT = re.compile(r"^[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?$")
_PROFILE_TYPE = {"integer": "integer", "number": "number", "boolean": "boolean", "date": "date",
                 "string": "string", "mixed": "any", "empty": "any"}


class SchemaError(ValueError):
    """The schema itself is unusable; the message names the problem."""


def _canonical_sha(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def parse_schema(schema: Any) -> dict[str, Any]:
    """Return a normalised schema or raise :class:`SchemaError`. Accepts a dict or JSON text."""
    if isinstance(schema, (str, bytes)):
        try:
            schema = json.loads(schema)
        except (ValueError, RecursionError):
            raise SchemaError("Schema is not valid JSON.") from None
    if not isinstance(schema, Mapping) or not isinstance(schema.get("fields"), list):
        raise SchemaError("Schema must be an object with a 'fields' list.")
    fields = schema["fields"]
    if not fields:
        raise SchemaError("Schema has no fields.")
    if len(fields) > MAX_FIELDS:
        raise SchemaError(f"Schema has more than {MAX_FIELDS} fields.")
    out, seen = [], set()
    for n, raw in enumerate(fields, start=1):
        if not isinstance(raw, Mapping):
            raise SchemaError(f"Field {n} must be an object.")
        name = str(raw.get("name") or "").strip()
        if not name:
            raise SchemaError(f"Field {n} has no name.")
        if name in seen:
            raise SchemaError(f"Field name {name!r} appears twice.")
        seen.add(name)
        ftype = str(raw.get("type") or "any").strip().lower()
        if ftype not in FIELD_TYPES:
            raise SchemaError(f"Field {name!r} has unknown type {ftype!r}; use one of {', '.join(FIELD_TYPES)}.")
        constraints = raw.get("constraints") or {}
        if not isinstance(constraints, Mapping):
            raise SchemaError(f"Field {name!r}: constraints must be an object.")
        nullable = raw.get("nullable", True)
        if constraints.get("required") is True:
            nullable = False
        enum = constraints.get("enum")
        if enum is not None:
            if not isinstance(enum, list) or not enum or len(enum) > MAX_ENUM:
                raise SchemaError(f"Field {name!r}: enum must be a list of 1 to {MAX_ENUM} values.")
            enum = [str(v) for v in enum]
        bounds = {}
        for key in ("minimum", "maximum"):
            if key in constraints:
                value = constraints[key]
                if ftype not in {"integer", "number"}:
                    raise SchemaError(f"Field {name!r}: {key} applies to integer or number fields only.")
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    raise SchemaError(f"Field {name!r}: {key} must be a finite number.")
                bounds[key] = float(value)
        out.append({"name": name, "type": ftype, "required": bool(raw.get("required", True)),
                    "nullable": bool(nullable), "unique": bool(constraints.get("unique", False)),
                    "enum": enum, **bounds})
    missing = schema.get("missing_values", schema.get("missingValues"))
    if missing is None:
        missing_values = list(DEFAULT_MISSING_VALUES)
    elif isinstance(missing, list) and all(isinstance(v, str) for v in missing):
        missing_values = [v.strip().lower() for v in missing]
    else:
        raise SchemaError("missing_values must be a list of strings.")
    return {"fields": out, "allow_extra_columns": bool(schema.get("allow_extra_columns", True)),
            "missing_values": missing_values}


def infer_schema(profile: Mapping[str, Any]) -> dict[str, Any]:
    """Suggest a schema from a profile's inferred column types (a starting point the user edits)."""
    fields = []
    for column in profile.get("columns", []):
        missing = column.get("missing_count", column.get("null_count", 0))
        fields.append({"name": column["name"], "type": _PROFILE_TYPE.get(column.get("inferred_type"), "any"),
                       "required": True, "nullable": bool(missing)})
    return {"fields": fields, "allow_extra_columns": False}


def _is_missing(value: Any, missing_values: Sequence[str]) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return isinstance(value, str) and value.strip().lower() in missing_values


def _as_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, str) and _FLOAT.match(value.strip()):
        number = float(value.strip())
        return number if math.isfinite(number) else None
    return None


def conforms(value: Any, ftype: str) -> bool:
    """Whether a non-missing value fits a schema type (strings are parsed, never evaluated)."""
    if ftype in {"any", "string"}:
        return True
    text = value.strip() if isinstance(value, str) else None
    if ftype == "integer":
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            return True
        if isinstance(value, float):
            return math.isfinite(value) and value.is_integer()
        return bool(text is not None and _INT.match(text))
    if ftype == "number":
        return _as_number(value) is not None
    if ftype == "boolean":
        return isinstance(value, bool) or (text is not None and text.lower() in {"true", "false"})
    if text is None:
        return False
    try:
        if ftype == "date":
            date.fromisoformat(text)
            return True
        if ftype == "datetime":
            if "T" not in text and " " not in text:
                return False
            datetime.fromisoformat(text.replace("Z", "+00:00"))
            return True
    except ValueError:
        return False
    return False


class _Check:
    def __init__(self, code: str, column: str | None, severity: str, message: str):
        self.code, self.column, self.severity, self.message = code, column, severity, message
        self.count, self.rows = 0, []

    def add(self, row: int | None = None) -> None:
        self.count += 1
        if row is not None and len(self.rows) < MAX_ROWS_LISTED:
            self.rows.append(row)

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "column": self.column, "severity": self.severity, "count": self.count,
                "rows": list(self.rows), "message": self.message}


def validate_table(columns: Sequence[str], rows: Iterable[Sequence[Any]], schema: Any, *,
                   profile: Mapping[str, Any] | None = None,
                   parse_issues: Iterable[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """Validate rows against a schema and return a validation report (never echoes cell values)."""
    parsed = parse_schema(schema)
    missing_values = parsed["missing_values"]
    present = {name: i for i, name in enumerate(columns)}
    checks: list[_Check] = []
    missing_required = [f["name"] for f in parsed["fields"] if f["required"] and f["name"] not in present]
    missing_optional = [f["name"] for f in parsed["fields"] if not f["required"] and f["name"] not in present]
    declared = {f["name"] for f in parsed["fields"]}
    unexpected = [c for c in columns if c not in declared]
    for name in missing_required:
        c = _Check("missing_required_column", name, "error", f"Required column {name!r} is not in the file.")
        c.add()
        checks.append(c)
    for name in unexpected:
        severity = "warning" if parsed["allow_extra_columns"] else "error"
        c = _Check("unexpected_column", name, severity, f"Column {name!r} is not declared in the schema.")
        c.add()
        checks.append(c)

    per_field = []
    for f in parsed["fields"]:
        if f["name"] not in present:
            continue
        per_field.append((f, present[f["name"]], {
            "type": _Check("type_mismatch", f["name"], "error", f"Values in {f['name']!r} are not of type {f['type']}."),
            "null": _Check("null_in_non_nullable", f["name"], "error", f"{f['name']!r} must not have missing values."),
            "unique": _Check("duplicate_in_unique_column", f["name"], "error", f"{f['name']!r} must have unique values."),
            "enum": _Check("value_not_in_enum", f["name"], "error", f"Values in {f['name']!r} are outside the allowed set."),
            "min": _Check("below_minimum", f["name"], "error", f"Values in {f['name']!r} are below the minimum."),
            "max": _Check("above_maximum", f["name"], "error", f"Values in {f['name']!r} are above the maximum."),
        }, set(), {"missing": 0, "checked": 0}))

    row_count = 0
    for row_number, row in enumerate(rows, start=1):
        row_count += 1
        for f, index, fc, seen, counts in per_field:
            value = row[index] if index < len(row) else None
            counts["checked"] += 1
            if _is_missing(value, missing_values):
                counts["missing"] += 1
                if not f["nullable"]:
                    fc["null"].add(row_number)
                continue
            if not conforms(value, f["type"]):
                fc["type"].add(row_number)
                continue
            if f["unique"]:
                key = str(value).strip() if isinstance(value, str) else repr(value)
                if key in seen:
                    fc["unique"].add(row_number)
                else:
                    seen.add(key)
            if f["enum"] is not None and str(value).strip() not in f["enum"]:
                fc["enum"].add(row_number)
            if "minimum" in f or "maximum" in f:
                number = _as_number(value)
                if number is not None and "minimum" in f and number < f["minimum"]:
                    fc["min"].add(row_number)
                if number is not None and "maximum" in f and number > f["maximum"]:
                    fc["max"].add(row_number)

    column_results = []
    for f, _, fc, _, counts in per_field:
        checks.extend(c for c in fc.values() if c.count)
        column_results.append({"name": f["name"], "declared_type": f["type"], "nullable": f["nullable"],
                               "values_checked": counts["checked"], "missing": counts["missing"],
                               "type_errors": fc["type"].count, "null_violations": fc["null"].count,
                               "unique_violations": fc["unique"].count, "enum_violations": fc["enum"].count,
                               "range_violations": fc["min"].count + fc["max"].count,
                               "passed": not any(c.count for c in fc.values())})

    parse = list(parse_issues)
    if parse:
        c = _Check("parse_error", None, "error", "Some rows could not be parsed cleanly (see parse_errors).")
        for issue in parse:
            c.add(issue.get("row"))
        checks.append(c)
    warnings = []
    truncated = bool(profile and profile.get("truncated"))
    if truncated:
        warnings.append(f"Only the first {row_count} of {profile.get('row_count_seen')} rows were read and "
                        "validated; the rest of the file was not checked.")
    if row_count == 0:
        warnings.append("The dataset has no data rows; only the columns were checked.")
    errors = [c.to_dict() for c in checks if c.severity == "error"]
    soft = [c.to_dict() for c in checks if c.severity == "warning"]
    if errors:
        status = "invalid"
    elif soft or warnings:
        status = "valid_with_warnings"
    else:
        status = "valid"
    return {
        "record_type": "dataset_validation_report",
        "schema_version": REPORT_SCHEMA,
        "status": status,
        "dataset_sha256": (profile or {}).get("sha256"),
        "schema_sha256": _canonical_sha(parsed),
        "schema": parsed,
        "validated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "rows_checked": row_count,
        "rows_seen": (profile or {}).get("row_count_seen", row_count),
        "truncated": truncated,
        "columns": {"missing_required": missing_required, "missing_optional": missing_optional,
                    "unexpected": unexpected},
        "column_results": column_results,
        "errors": errors,
        "warnings": soft + [{"code": "note", "column": None, "severity": "warning", "count": 1, "rows": [],
                             "message": w} for w in warnings],
        "parse_errors": parse[:MAX_ROWS_LISTED],
        "error_count": sum(e["count"] for e in errors),
        "note": "Row numbers count data rows from 1 (the header is not counted). Cell values are never "
                "included in this report.",
    }


def validate_upload_table(table: Mapping[str, Any], schema: Any) -> dict[str, Any]:
    """Validate the output of :func:`dataset_upload.process_upload_table`."""
    return validate_table(table["columns"], table["rows"], schema, profile=table["profile"],
                          parse_issues=table.get("parse_issues", ()))
