import io
import json
import zipfile

import pytest

from sycophancy_search.dataset_readers import (DatasetReadError, ReadLimits, escape_for_spreadsheet,
                                               read_dataset)


def write(tmp_path, name, content):
    p = tmp_path / name
    p.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return p


def test_csv_profile_types_nulls_and_provenance(tmp_path):
    p = write(tmp_path, "glucose.csv", "id,value,flag,date,note\n1,5.5,true,2024-01-02,a\n2,,false,2024-01-03,NA\n3,7,true,2024-01-04,b\n")
    out = read_dataset(p, source_record_id="rec-1")
    assert out["record_type"] == "dataset_ingested" and out["format"] == "csv"
    assert out["row_count_read"] == 3 and not out["truncated"]
    types = {c["name"]: c["inferred_type"] for c in out["columns"]}
    assert types == {"id": "integer", "value": "number", "flag": "boolean", "date": "date", "note": "string"}
    nulls = {c["name"]: c["null_count"] for c in out["columns"]}
    assert nulls["value"] == 1 and nulls["note"] == 1
    assert len(out["sha256"]) == 64 and out["source_record_id"] == "rec-1"
    assert out["safety"] == {"formulas_evaluated": False, "macros_executed": False, "archives_extracted": False,
                             "formula_like_cells": 0}
    assert "does not establish a licence" in out["licence_note"]


def test_tsv_ragged_rows_and_duplicate_headers_are_reported(tmp_path):
    p = write(tmp_path, "x.tsv", "a\ta\t\n1\t2\t3\n4\n5\t6\t7\t8\n")
    out = read_dataset(p)
    assert [c["name"] for c in out["columns"]] == ["a", "a_2", "column_3"]
    assert any("2 row(s) had a different number" in w for w in out["warnings"])
    assert out["preview"][1] == {"a": "4", "a_2": None, "column_3": None}


def test_row_limit_truncates_with_explicit_flag(tmp_path):
    p = write(tmp_path, "big.csv", "n\n" + "\n".join(str(i) for i in range(50)) + "\n")
    out = read_dataset(p, limits=ReadLimits(max_rows=10))
    assert out["truncated"] and out["row_count_read"] == 10 and out["row_count_seen"] == 50
    assert any("first 10 of 50" in w for w in out["warnings"])


def test_byte_and_column_limits_refuse(tmp_path):
    p = write(tmp_path, "x.csv", "a,b,c\n1,2,3\n")
    with pytest.raises(DatasetReadError, match="limit is 5 bytes"):
        read_dataset(p, limits=ReadLimits(max_bytes=5))
    with pytest.raises(DatasetReadError, match="3 columns; the limit is 2"):
        read_dataset(p, limits=ReadLimits(max_columns=2))


def test_formula_like_cells_flagged_not_evaluated_and_escapable(tmp_path):
    p = write(tmp_path, "inj.csv", 'name,val\n"=HYPERLINK(""http://x"")",-5\n@SUM(A1),+3\n')
    out = read_dataset(p)
    assert out["safety"]["formula_like_cells"] == 2  # -5 and +3 are numbers, not formulas
    assert out["preview"][0]["name"].startswith("=HYPERLINK")
    assert escape_for_spreadsheet("=1+1") == "'=1+1" and escape_for_spreadsheet("-5") == "-5"


def test_long_cells_cut_and_reported(tmp_path):
    p = write(tmp_path, "long.csv", "t\n" + "x" * 50 + "\n")
    out = read_dataset(p, limits=ReadLimits(max_cell_chars=10))
    assert out["preview"][0]["t"] == "x" * 10
    assert any("longer than 10" in w for w in out["warnings"])


def test_non_utf8_text_decoded_with_warning(tmp_path):
    p = write(tmp_path, "w.csv", "name\ncaf\xe9\n".encode("cp1252"))
    out = read_dataset(p)
    assert out["encoding"] == "cp1252" and out["preview"][0]["name"] == "café"
    assert any("not valid UTF-8" in w for w in out["warnings"])


def test_json_array_object_wrapper_and_nested_values(tmp_path):
    p = write(tmp_path, "d.json", json.dumps({"data": [{"a": 1, "b": {"c": 2}}, {"a": 2, "d": "x"}]}))
    out = read_dataset(p)
    assert [c["name"] for c in out["columns"]] == ["a", "b", "d"]
    assert out["preview"][0]["b"] == '{"c": 2}'
    assert any("'data' field" in w for w in out["warnings"])


@pytest.mark.parametrize("payload,message", [
    ('{"a": 1, "a": 2}', "repeats a key"),
    ('[{"a": 1, "a": 2}]', "repeats a key"),
    ('[{"a": NaN}]', "NaN or Infinity"),
    ('[{"a": 1}', "Malformed JSON at line 1"),
    ('{"x": [1], "y": [2]}', "exactly one list"),
    ('"just a string"', "list of records"),
    ("[]", "no records"),
])
def test_malformed_json_refused_with_location_not_content(tmp_path, payload, message):
    p = write(tmp_path, "bad.json", payload)
    with pytest.raises(DatasetReadError, match=message):
        read_dataset(p)


def test_json_depth_limit(tmp_path):
    deep = "[" * 40 + "]" * 40
    p = write(tmp_path, "deep.json", deep)
    with pytest.raises(DatasetReadError, match="deeper than 32"):
        read_dataset(p)


def test_jsonl_skips_bad_lines_and_counts_them(tmp_path):
    p = write(tmp_path, "x.jsonl", '{"a": 1}\nnot json\n\n{"a": 3}\n')
    out = read_dataset(p)
    assert out["row_count_read"] == 2 and out["row_count_seen"] == 3
    assert any("1 line(s) were not valid JSON" in w and "line 2" in w for w in out["warnings"])
    with pytest.raises(DatasetReadError, match="no valid records"):
        read_dataset(write(tmp_path, "y.jsonl", "nope\n"))


def test_jsonl_truncation(tmp_path):
    p = write(tmp_path, "z.jsonl", "\n".join(json.dumps({"i": i}) for i in range(30)))
    out = read_dataset(p, limits=ReadLimits(max_rows=5))
    assert out["truncated"] and out["row_count_read"] == 5 and out["row_count_seen"] == 30


@pytest.mark.parametrize("name", ["data.xlsm", "data.xls", "data.zip", "data.csv.gz", "model.pkl", "x.7z"])
def test_refused_extensions(tmp_path, name):
    with pytest.raises(DatasetReadError, match="Refused"):
        read_dataset(write(tmp_path, name, "a\n1\n"))


def test_signature_must_match_declared_format(tmp_path):
    with pytest.raises(DatasetReadError, match="binary or compressed"):
        read_dataset(write(tmp_path, "fake.csv", b"PK\x03\x04rest"))
    with pytest.raises(DatasetReadError, match="binary or compressed"):
        read_dataset(write(tmp_path, "gz.csv", b"\x1f\x8b\x08\x00data"))
    with pytest.raises(DatasetReadError, match="declared parquet"):
        read_dataset(write(tmp_path, "x.parquet", "a,b\n1,2\n"))
    with pytest.raises(DatasetReadError, match="declared xlsx"):
        read_dataset(write(tmp_path, "x.xlsx", "a,b\n1,2\n"))
    with pytest.raises(DatasetReadError, match="NUL"):
        read_dataset(write(tmp_path, "n.csv", b"a\x00b\n"))


def test_unsupported_empty_missing_and_symlink(tmp_path):
    with pytest.raises(DatasetReadError, match="Unsupported"):
        read_dataset(write(tmp_path, "x.txt", "a"))
    with pytest.raises(DatasetReadError, match="empty"):
        read_dataset(write(tmp_path, "e.csv", b""))
    with pytest.raises(DatasetReadError, match="not a regular file"):
        read_dataset(tmp_path / "missing.csv")
    target = write(tmp_path, "real.csv", "a\n1\n")
    link = tmp_path / "link.csv"
    link.symlink_to(target)
    with pytest.raises(DatasetReadError, match="Symbolic links"):
        read_dataset(link)


def test_parquet_reads_with_pyarrow(tmp_path):
    pa = pytest.importorskip("pyarrow", reason="pyarrow is an optional dependency for Parquet")
    import pyarrow.parquet as pq
    table = pa.table({"id": [1, 2, 3], "name": ["a", "b", None], "when": pa.array([None, None, None], pa.date32())})
    p = tmp_path / "t.parquet"
    pq.write_table(table, p)
    out = read_dataset(p, limits=ReadLimits(max_rows=2))
    assert out["format"] == "parquet" and out["row_count_read"] == 2 and out["row_count_seen"] == 3
    assert out["truncated"]
    assert {c["name"]: c["inferred_type"] for c in out["columns"]}["id"] == "integer"


def _xlsx_bytes(rows, *, formula=False, extra_members=None):
    openpyxl = pytest.importorskip("openpyxl", reason="openpyxl is an optional dependency for Excel")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    for r in rows:
        ws.append(r)
    if formula:
        ws["C2"] = "=A2*1000"
    wb.create_sheet("Other")
    buf = io.BytesIO()
    wb.save(buf)
    data = buf.getvalue()
    if extra_members:
        out = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for item in src.infolist():
                dst.writestr(item, src.read(item.filename))
            for name, content in extra_members.items():
                dst.writestr(name, content)
        data = out.getvalue()
    return data


def test_xlsx_reads_cached_values_and_never_evaluates_formulas(tmp_path):
    p = write(tmp_path, "w.xlsx", _xlsx_bytes([["a", "b", "c"], [1, "x", None]], formula=True))
    out = read_dataset(p)
    assert out["sheets"] == ["Data", "Other"]
    # openpyxl wrote the formula without a cached value; data_only gives None, never 1000.
    assert out["preview"][0] == {"a": 1, "b": "x", "c": None}
    assert any("2 sheets" in w for w in out["warnings"])
    with pytest.raises(DatasetReadError, match="Requested sheet"):
        read_dataset(p, sheet="Nope")


@pytest.mark.parametrize("members,message", [
    ({"xl/vbaProject.bin": b"macro"}, "macros"),
    ({"../evil.txt": b"x"}, "unsafe member path"),
    ({"xl/externalLinks/externalLink1.xml": b"<x/>"}, "external workbooks"),
    ({"xl/bomb.xml": b"0" * 2_000_000}, "compression ratio"),
])
def test_hostile_xlsx_containers_refused(tmp_path, members, message):
    p = write(tmp_path, "h.xlsx", _xlsx_bytes([["a"], [1]], extra_members=members))
    with pytest.raises(DatasetReadError, match=message):
        read_dataset(p)


def test_zip_that_is_not_a_workbook_refused(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("readme.txt", "hi")
    with pytest.raises(DatasetReadError, match="not an Excel workbook"):
        read_dataset(write(tmp_path, "z.xlsx", buf.getvalue()))


def test_xlsx_total_uncompressed_limit(tmp_path):
    p = write(tmp_path, "w.xlsx", _xlsx_bytes([["a"], [1]]))
    with pytest.raises(DatasetReadError, match="uncompressed size"):
        read_dataset(p, limits=ReadLimits(max_xlsx_uncompressed=100))
