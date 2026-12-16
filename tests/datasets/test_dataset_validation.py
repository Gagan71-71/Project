"""DS-04: schema validation with a validation report (required columns, types, nullability, parse errors)."""
import json

import pytest

from sycophancy_search import dataset_upload as du
from sycophancy_search.dataset_validation import (SchemaError, conforms, infer_schema, parse_schema,
                                                  validate_table, validate_upload_table)

SCHEMA = {"fields": [
    {"name": "id", "type": "integer", "nullable": False, "constraints": {"unique": True}},
    {"name": "glucose", "type": "number", "constraints": {"minimum": 0, "maximum": 40}},
    {"name": "arm", "type": "string", "constraints": {"enum": ["control", "treated"]}},
    {"name": "visit", "type": "date"},
]}


def _table(csv: bytes, name="x.csv"):
    return du.process_upload_table(csv, name)


def test_clean_file_is_valid_and_report_has_per_column_results():
    t = _table(b"id,glucose,arm,visit\n1,5.4,control,2024-01-02\n2,6.0,treated,2024-01-03\n")
    report = validate_upload_table(t, SCHEMA)
    assert report["status"] == "valid" and report["errors"] == [] and report["error_count"] == 0
    assert report["dataset_sha256"] == t["profile"]["sha256"] and len(report["schema_sha256"]) == 64
    assert [c["name"] for c in report["column_results"]] == ["id", "glucose", "arm", "visit"]
    assert all(c["passed"] for c in report["column_results"])


def test_each_violation_is_reported_with_code_column_and_row_numbers_but_no_values():
    secret = "PATIENT-SECRET-VALUE"
    csv = ("id,glucose,arm,visit\n"
           "1,5.4,control,2024-01-02\n"
           "1,-3,placebo,2024-13-40\n"       # duplicate id, below min, not in enum, bad date
           f",{secret},treated,2024-01-05\n"  # null id, wrong type
           "4,99,treated,\n").encode()       # above max, missing optional date allowed
    report = validate_upload_table(_table(csv), SCHEMA)
    codes = {(e["code"], e["column"]): e for e in report["errors"]}
    assert report["status"] == "invalid"
    assert codes[("duplicate_in_unique_column", "id")]["rows"] == [2]
    assert codes[("null_in_non_nullable", "id")]["rows"] == [3]
    assert codes[("below_minimum", "glucose")]["rows"] == [2]
    assert codes[("above_maximum", "glucose")]["rows"] == [4]
    assert codes[("type_mismatch", "glucose")]["rows"] == [3]
    assert codes[("value_not_in_enum", "arm")]["rows"] == [2]
    assert codes[("type_mismatch", "visit")]["rows"] == [2]
    assert secret not in json.dumps(report) and "placebo" not in json.dumps(report)


def test_missing_required_and_unexpected_columns():
    t = _table(b"id,extra\n1,x\n")
    report = validate_upload_table(t, {"fields": [{"name": "id", "type": "integer"},
                                                  {"name": "dose", "type": "number"},
                                                  {"name": "note", "type": "string", "required": False}],
                                       "allow_extra_columns": False})
    assert report["columns"] == {"missing_required": ["dose"], "missing_optional": ["note"], "unexpected": ["extra"]}
    codes = {e["code"] for e in report["errors"]}
    assert {"missing_required_column", "unexpected_column"} <= codes


def test_extra_columns_are_warnings_when_allowed():
    report = validate_upload_table(_table(b"id,extra\n1,x\n"), {"fields": [{"name": "id", "type": "integer"}]})
    assert report["status"] == "valid_with_warnings"
    assert report["warnings"][0]["code"] == "unexpected_column"


def test_parse_errors_from_ragged_rows_make_the_file_invalid():
    t = _table(b"a,b\n1,2\n3\n4,5,6\n")
    report = validate_upload_table(t, {"fields": [{"name": "a"}, {"name": "b"}]})
    assert report["status"] == "invalid"
    parse = next(e for e in report["errors"] if e["code"] == "parse_error")
    assert parse["rows"] == [2, 3] and len(report["parse_errors"]) == 2


def test_invalid_json_lines_are_parse_errors():
    t = _table(b'{"a": 1}\nnot json\n{"a": 2}\n', "x.jsonl")
    report = validate_upload_table(t, {"fields": [{"name": "a", "type": "integer"}]})
    assert any(e["code"] == "parse_error" and e["rows"] == [2] for e in report["errors"])


def test_truncated_file_cannot_be_reported_fully_valid():
    t = du.process_upload_table(b"a\n" + b"1\n" * 50, "x.csv", limits=du.UploadLimits(max_rows=10))
    report = validate_upload_table(t, {"fields": [{"name": "a", "type": "integer"}]})
    assert report["status"] == "valid_with_warnings" and report["truncated"]
    assert "first 10 of 50" in report["warnings"][-1]["message"]


def test_frictionless_required_constraint_means_not_nullable_and_custom_missing_values():
    schema = {"fields": [{"name": "a", "type": "integer", "constraints": {"required": True}}],
              "missingValues": ["", "-999"]}
    report = validate_table(["a"], [["1"], ["-999"], ["NA"]], schema)
    errors = {e["code"]: e for e in report["errors"]}
    assert errors["null_in_non_nullable"]["rows"] == [2]
    assert errors["type_mismatch"]["rows"] == [3]  # "NA" is not a missing value under this schema


def test_native_types_from_columnar_formats():
    assert conforms(3, "integer") and conforms(3.0, "integer") and not conforms(True, "integer")
    assert conforms(2.5, "number") and not conforms(float("inf"), "number") and not conforms(False, "number")
    assert conforms(True, "boolean") and conforms("FALSE", "boolean") and not conforms("yes", "boolean")
    assert conforms("2024-02-29", "date") and not conforms("2023-02-29", "date")
    assert conforms("2024-01-01T10:00:00Z", "datetime") and not conforms("2024-01-01", "datetime")


def test_parquet_validates_with_native_types(tmp_path):
    pa = pytest.importorskip("pyarrow")
    import io
    import pyarrow.parquet as pq
    buf = io.BytesIO()
    pq.write_table(pa.table({"id": [1, 2, None], "score": [0.5, 1.5, 2.5]}), buf)
    t = du.process_upload_table(buf.getvalue(), "x.parquet")
    report = validate_upload_table(t, {"fields": [{"name": "id", "type": "integer", "nullable": False},
                                                  {"name": "score", "type": "number"}]})
    assert [(e["code"], e["rows"]) for e in report["errors"]] == [("null_in_non_nullable", [3])]


def test_inferred_schema_round_trips_on_its_own_file():
    t = _table(b"id,value,note\n1,5.5,a\n2,,NA\n3,7,b\n")
    schema = infer_schema(t["profile"])
    assert [f["type"] for f in schema["fields"]] == ["integer", "number", "string"]
    assert validate_upload_table(t, schema)["status"] == "valid"


@pytest.mark.parametrize("schema,message", [
    ("not json", "not valid JSON"),
    ({"fields": []}, "no fields"),
    ({"fields": [{"name": "a"}, {"name": "a"}]}, "appears twice"),
    ({"fields": [{"name": "a", "type": "blob"}]}, "unknown type"),
    ({"fields": [{"name": "a", "type": "string", "constraints": {"minimum": 1}}]}, "integer or number"),
    ({"fields": [{"name": "a", "constraints": {"enum": []}}]}, "enum"),
    ({"fields": [{}]}, "no name"),
    ({"fields": [{"name": "a"}], "missing_values": "NA"}, "missing_values"),
])
def test_bad_schemas_are_refused_with_a_reason(schema, message):
    with pytest.raises(SchemaError, match=message):
        parse_schema(schema)
