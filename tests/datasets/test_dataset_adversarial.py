"""DS-02: adversarial and malformed dataset files fail safely with a typed refusal, never a crash."""
import gzip
import io
import zipfile

import pytest

from sycophancy_search import dataset_upload as du
from sycophancy_search.dataset_readers import DatasetReadError, ReadLimits, read_dataset


def _xlsx_with(member_name: str, content: bytes) -> bytes:
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    wb.active.append(["a", "b"])
    wb.active.append([1, 2])
    buf = io.BytesIO()
    wb.save(buf)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = content if info.filename == member_name else src.read(info.filename)
            dst.writestr(info.filename, data)
    return out.getvalue()


def _refused(data: bytes, name: str, **kw) -> du.DatasetUploadError:
    with pytest.raises(du.DatasetUploadError) as info:
        du.process_upload(data, name, **kw)
    return info.value


# ------------------------------------------------------------------ wrong extension vs content

@pytest.mark.parametrize("data,name,code", [
    (b'{"a": 1}\n{"a": 2}\n', "x.json", "format_mismatch"),        # JSON Lines named .json
    (b"a\tb\n1\t2\n", "x.csv", "format_mismatch"),                  # TSV named .csv
    (b"a,b\n1,2\n", "x.parquet", "format_mismatch"),                # text named .parquet
    (b"PAR1" + b"\x00" * 32 + b"PAR1", "x.csv", "format_mismatch"),  # parquet named .csv
    (gzip.compress(b"a,b\n1,2\n", mtime=0), "x.csv", "refused_file_type"),   # gzip named .csv
    (b"<html><body>a,b</body></html>", "x.csv", "refused_file_type"),
    (b"%PDF-1.7\n%%EOF", "x.tsv", "refused_file_type"),
])
def test_content_that_disagrees_with_extension_is_refused(data, name, code):
    assert _refused(data, name).code == code


# ------------------------------------------------------------------ encodings

def test_utf16_and_utf32_text_get_a_clear_save_as_utf8_message():
    for text in ("a,b\n1,2\n".encode("utf-16"), "a,b\n1,2\n".encode("utf-32")):
        err = _refused(text, "x.csv")
        assert err.code == "refused_file_type" and "UTF-8" in str(err)


def test_reader_names_utf16_directly(tmp_path):
    p = tmp_path / "x.csv"
    p.write_bytes(b"\xff\xfe" + "a,b\n".encode("utf-16-le"))
    with pytest.raises(DatasetReadError, match="UTF-16"):
        read_dataset(p)


def test_bytes_invalid_in_both_utf8_and_cp1252_are_refused():
    # 0x81 is undefined in Windows-1252 and invalid as a UTF-8 start byte.
    err = _refused(b"a,b\n\x81\x81,2\n", "x.csv")
    assert err.code == "malformed" and "UTF-8" in str(err)


def test_mixed_encoding_falls_back_with_warning_not_silently():
    profile = du.process_upload("name,v\nJos\u00e9,1\n".encode("cp1252"), "x.csv")
    assert profile["encoding"] == "cp1252"
    assert any("Windows-1252" in w for w in profile["warnings"])


# ------------------------------------------------------------------ archives and bombs

def test_json_nesting_bomb_is_refused_without_recursion_error():
    err = _refused(b"[" * 200_000 + b"]" * 200_000, "deep.json")
    assert err.code == "malformed" and "nesting" in str(err)


def test_deep_line_in_json_lines_is_skipped_and_counted():
    data = b'{"a": 1}\n' + b"[" * 100_000 + b"]" * 100_000 + b'\n{"a": 2}\n'
    profile = du.process_upload(data, "x.jsonl")
    assert profile["row_count"] == 2
    assert any("not valid JSON" in w for w in profile["warnings"])


def test_brackets_inside_strings_do_not_count_as_nesting(tmp_path):
    p = tmp_path / "x.json"
    p.write_text('[{"a": "' + "[" * 500 + '"}]')
    assert read_dataset(p)["row_count_read"] == 1


def test_parquet_decompression_bomb_refused(tmp_path):
    pa = pytest.importorskip("pyarrow")
    import pyarrow.parquet as pq
    p = tmp_path / "bomb.parquet"
    pq.write_table(pa.table({"a": ["x" * 1000] * 5000}), p, compression="zstd", use_dictionary=False)
    assert p.stat().st_size < 50_000
    with pytest.raises(DatasetReadError, match="decompression bomb"):
        read_dataset(p, limits=ReadLimits(max_parquet_uncompressed=1_000_000))


def test_workbook_with_entity_declaration_is_refused():
    evil = (b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]>'
            b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>')
    data = _xlsx_with("xl/workbook.xml", evil)
    err = _refused(data, "x.xlsx")
    assert err.code in {"refused_file_type", "malformed"} and "DTD" in str(err)


def test_nested_archive_inside_zip_is_refused_not_extracted():
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("data.csv", "a,b\n1,2\n")
    outer = io.BytesIO()
    with zipfile.ZipFile(outer, "w") as z:
        z.writestr("inner.zip", inner.getvalue())
    assert _refused(outer.getvalue(), "x.xlsx").code == "refused_file_type"


# ------------------------------------------------------------------ huge rows and fields

def test_single_huge_field_is_refused_as_malformed():
    err = _refused(b"a,b\n" + b"x" * 2_000_000 + b",1\n", "x.csv")
    assert err.code == "malformed"


def test_row_with_far_too_many_fields_is_cut_and_reported():
    profile = du.process_upload(b"a,b\n" + b",".join([b"1"] * 50_000) + b"\n3,4\n", "x.csv")
    assert profile["column_count"] == 2 and profile["row_count"] == 2
    assert any("different number of fields" in w for w in profile["warnings"])


def test_many_rows_are_truncated_with_an_explicit_flag():
    data = b"a\n" + b"1\n" * 5000
    profile = du.process_upload(data, "x.csv", limits=du.UploadLimits(max_rows=100))
    assert profile["truncated"] and profile["row_count"] == 100 and profile["row_count_seen"] == 5000


def test_too_many_columns_refused():
    header = ",".join(f"c{i}" for i in range(600)).encode()
    assert _refused(header + b"\n" + b"1\n", "x.csv").code == "malformed"


@pytest.mark.parametrize("payload", [b"\x00" * 64, b"\xff" * 64, bytes(range(256)) * 4])
def test_random_binary_never_crashes(payload):
    """Either a typed refusal or (for bytes that are valid Windows-1252 text) an honest profile."""
    for name in ("x.csv", "x.json", "x.jsonl", "x.parquet", "x.xlsx", "x.tsv"):
        try:
            profile = du.process_upload(payload, name)
        except du.DatasetUploadError:
            continue
        assert profile["encoding"] == "cp1252" and profile["row_count"] == 0
