import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from sycophancy_search import dataset_upload as du
from sycophancy_search.dataset_provenance import verify_dataset_provenance_manifest
from sycophancy_search.facets.saved_map import import_items_to_map
from sycophancy_search.research_map.service import ResearchMapService
from sycophancy_search.research_map.store import ResearchMapStore
from sycophancy_search.unified_research_item import UnifiedResearchItem

CSV = b"id,value,note\n1,5.5,a\n2,,NA\n3,7,b\n"


def _xlsx(rows, *, formula=False, extra_members=None):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    for r in rows:
        ws.append(r)
    if formula:
        ws["C2"] = "=A2*1000"
        ws["D2"] = "=HYPERLINK(\"http://x\")"
    buf = io.BytesIO()
    wb.save(buf)
    data = buf.getvalue()
    if extra_members:
        out = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                dst.writestr(info, src.read(info.filename))
            for name, content in extra_members.items():
                dst.writestr(name, content)
        data = out.getvalue()
    return data


def _zip(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in members.items():
            z.writestr(name, content)
    return buf.getvalue()


# ---------------------------------------------------------------- profile

def test_csv_profile_counts_types_missing_preview_and_hash():
    p = du.process_upload(CSV, "glucose.csv", uploaded_at="2026-12-16T00:00:00+00:00")
    assert p["detected_format"] == "csv" and p["file_name"] == "glucose.csv"
    assert p["row_count"] == 3 and p["column_count"] == 3 and not p["truncated"]
    cols = {c["name"]: c for c in p["columns"]}
    assert cols["id"]["inferred_type"] == "integer" and cols["value"]["inferred_type"] == "number"
    assert cols["value"]["missing_count"] == 1 and cols["value"]["missing_percent"] == 33.33
    assert cols["note"]["missing_count"] == 1  # "NA" counts as missing
    assert p["preview"][0] == {"id": "1", "value": "5.5", "note": "a"}
    import hashlib
    assert p["sha256"] == hashlib.sha256(CSV).hexdigest() and p["size_bytes"] == len(CSV)
    assert p["safety"]["contents_executed"] is False and p["safety"]["formulas_evaluated"] is False


def test_preview_is_bounded_in_rows_and_cell_length():
    data = b"a,b\n" + b"".join(b"%d,%s\n" % (i, b"x" * 500) for i in range(50))
    p = du.process_upload(data, "big.csv", limits=du.UploadLimits(preview_rows=5, preview_cell_chars=10))
    assert len(p["preview"]) == 5 and p["row_count"] == 50
    assert p["preview"][0]["b"] == "x" * 10 + "…"


def test_row_limit_truncation_is_reported():
    data = b"n\n" + b"\n".join(str(i).encode() for i in range(30)) + b"\n"
    p = du.process_upload(data, "n.csv", limits=du.UploadLimits(max_rows=10))
    assert p["truncated"] and p["row_count"] == 10 and p["row_count_seen"] == 30
    assert any("rows that were read" in w for w in p["warnings"])


def test_tsv_json_jsonl_and_parquet_are_detected_by_content():
    assert du.process_upload(b"a\tb\n1\t2\n", "x.tsv")["detected_format"] == "tsv"
    assert du.process_upload(b'[{"a": 1}, {"a": null}]', "x.json")["columns"][0]["missing_count"] == 1
    assert du.process_upload(b'{"a": 1}\n{"a": 2}\n', "x.jsonl")["row_count"] == 2
    pa = pytest.importorskip("pyarrow")
    import pyarrow.parquet as pq
    buf = io.BytesIO()
    pq.write_table(pa.table({"id": [1, 2]}), buf)
    assert du.process_upload(buf.getvalue(), "t.parquet")["detected_format"] == "parquet"


def test_header_only_csv_is_profiled_with_a_warning():
    p = du.process_upload(b"a,b\n", "h.csv")
    assert p["row_count"] == 0 and any("no data rows" in w for w in p["warnings"])
    assert p["columns"][0]["missing_percent"] == 0.0


def test_xlsx_formulas_are_data_not_evaluated():
    p = du.process_upload(_xlsx([["a", "b", "c", "d"], [1, "x", None, None]], formula=True), "w.xlsx")
    assert p["detected_format"] == "xlsx"
    row = p["preview"][0]
    assert row["c"] is None  # no cached value, never computed to 1000
    assert row["d"] is None
    assert p["safety"]["formulas_evaluated"] is False and p["safety"]["macros_executed"] is False


def test_formula_like_text_in_csv_is_kept_as_text_and_flagged():
    p = du.process_upload(b'name\n"=cmd|\' /C calc\'!A0"\n', "inj.csv")
    assert p["preview"][0]["name"].startswith("=cmd")
    assert p["safety"]["formula_like_cells"] == 1


# ---------------------------------------------------------------- refusals

def test_oversize_refused_before_parsing():
    with pytest.raises(du.UploadTooLargeError) as err:
        du.process_upload(CSV, "x.csv", limits=du.UploadLimits(max_bytes=10))
    assert err.value.code == "too_large"


def test_empty_and_whitespace_refused():
    with pytest.raises(du.EmptyUploadError):
        du.process_upload(b"", "x.csv")
    with pytest.raises(du.EmptyUploadError):
        du.process_upload(b"   \n\n", "x.csv")


@pytest.mark.parametrize("name", ["../etc/passwd.csv", "..\\x.csv", "/abs/x.csv", "a/b.csv", "C:x.csv",
                                  "x\x00.csv", ".hidden.csv", "bad\nname.csv", ""])
def test_traversal_and_unsafe_names_refused(name):
    with pytest.raises(du.UnsafeFileNameError):
        du.process_upload(CSV, name)


def test_odd_characters_in_names_are_sanitised():
    assert du.sanitize_filename("my data<1>.csv") == "my data_1_.csv"


@pytest.mark.parametrize("name", ["x.zip", "x.gz", "x.exe", "x.sh", "x.pkl", "x.xlsm", "x.xls", "x.txt", "noext"])
def test_refused_extensions(name):
    with pytest.raises(du.RefusedFileTypeError):
        du.process_upload(CSV, name)


@pytest.mark.parametrize("content", [
    b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 64, b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 16,
    b"#!/bin/sh\nrm -rf /\n", b"\x1f\x8b\x08\x00" + b"\x00" * 16, b"%PDF-1.7\n",
    b"\x80\x04\x95\x00\x00", b"<!DOCTYPE html><html></html>",
])
def test_wrong_magic_refused_even_with_dataset_extension(content):
    with pytest.raises(du.RefusedFileTypeError):
        du.process_upload(content, "data.csv")


def test_csv_header_starting_with_mz_is_not_mistaken_for_an_executable():
    assert du.process_upload(b"MZ_code,value\nA,1\n", "x.csv")["row_count"] == 1


def test_extension_content_mismatch_refused():
    with pytest.raises(du.FormatMismatchError):
        du.process_upload(b'[{"a": 1}]', "x.csv")
    with pytest.raises(du.FormatMismatchError):
        du.process_upload(b"a,b\n1,2\n", "x.json")
    with pytest.raises(du.FormatMismatchError):
        du.process_upload(b"a\tb\n1\t2\n", "x.csv")
    with pytest.raises(du.FormatMismatchError):
        du.process_upload(b"a,b\n1,2\n", "x.parquet")
    with pytest.raises(du.FormatMismatchError, match="JSON Lines"):
        du.process_upload(b'{"a": 1}\n{"a": 2}\n', "x.json")
    with pytest.raises(du.FormatMismatchError):
        du.process_upload(_xlsx([["a"], [1]]), "x.csv")


def test_plain_zip_archive_refused_under_any_dataset_name():
    archive = _zip({"inner.csv": "a\n1\n"})
    for name in ("x.csv", "x.xlsx"):
        with pytest.raises(du.RefusedFileTypeError, match="archive"):
            du.process_upload(archive, name)


def test_zip_bomb_like_workbook_refused():
    bomb = _xlsx([["a"], [1]], extra_members={"xl/bomb.xml": b"0" * 2_000_000})
    with pytest.raises(du.RefusedFileTypeError, match="zip bomb"):
        du.process_upload(bomb, "w.xlsx")


def test_macro_workbook_refused():
    with pytest.raises(du.RefusedFileTypeError, match="macro"):
        du.process_upload(_xlsx([["a"], [1]], extra_members={"xl/vbaProject.bin": b"x"}), "w.xlsx")


def test_malformed_csv_and_json_refused_with_typed_errors():
    with pytest.raises(du.MalformedDatasetError, match="Malformed JSON"):
        du.process_upload(b'[{"a": 1},', "x.json")
    with pytest.raises(du.MalformedDatasetError, match="repeats a key"):
        du.process_upload(b'[{"a": 1, "a": 2}]', "x.json")
    with pytest.raises(du.MalformedDatasetError):
        du.process_upload(b"a\n" + b'"' + b"x" * 200_000 + b'"\n', "x.csv", limits=du.UploadLimits())
    with pytest.raises(du.MalformedDatasetError):
        du.process_upload(b"PK\x03\x04garbage-not-a-zip", "x.xlsx")


def test_binary_text_refused():
    with pytest.raises(du.RefusedFileTypeError, match="binary"):
        du.process_upload(b"\xff\xfea\x00,\x00b\x00", "x.csv")


def test_limit_from_env_is_clamped_and_tolerant():
    assert du.upload_limits_from_env({}).max_bytes == du.DEFAULT_MAX_UPLOAD_BYTES
    assert du.upload_limits_from_env({du.MAX_UPLOAD_ENV: "2"}).max_bytes == 2 * 1024 * 1024
    assert du.upload_limits_from_env({du.MAX_UPLOAD_ENV: "9999"}).max_bytes == du.HARD_MAX_UPLOAD_BYTES
    assert du.upload_limits_from_env({du.MAX_UPLOAD_ENV: "lots"}).max_bytes == du.DEFAULT_MAX_UPLOAD_BYTES
    with pytest.raises(ValueError):
        du.UploadLimits(max_bytes=0)


# ---------------------------------------------------------------- provenance and links

def test_provenance_licence_unknown_unless_stated_and_manifest_verifies():
    p = du.process_upload(CSV, "g.csv")
    prov = du.build_upload_provenance(p)
    assert prov["licence"] == "unknown" and prov["licence_basis"] == "not_stated"
    assert prov["source_url"] is None and prov["source_doi"] is None
    assert verify_dataset_provenance_manifest(prov["manifest"])["valid"]
    stated = du.build_upload_provenance(p, licence="CC-BY-4.0", source_url="https://zenodo.org/records/1",
                                        source_doi="https://doi.org/10.5281/ZENODO.1")
    assert stated["licence"] == "CC-BY-4.0" and stated["licence_basis"] == "user_stated_unverified"
    assert stated["source_doi"] == "10.5281/zenodo.1" and stated["source_url_basis"] == "user_stated_unverified"
    assert stated["manifest"]["sources"][0]["origin_type"] == "user_upload"


def test_licence_is_never_inferred_from_file_contents():
    p = du.process_upload(b"licence,value\nCC0-1.0,1\n", "lic.csv")
    assert du.build_upload_provenance(p)["licence"] == "unknown"


@pytest.mark.parametrize("url", ["http://x.org/a", "ftp://x.org", "https://user:pw@x.org/", "not a url",
                                 "https://x.org/\x07"])
def test_bad_source_urls_refused(url):
    p = du.process_upload(CSV, "g.csv")
    with pytest.raises(du.InvalidProvenanceError):
        du.build_upload_provenance(p, source_url=url)


def test_bad_source_doi_refused():
    p = du.process_upload(CSV, "g.csv")
    with pytest.raises(du.InvalidIdentifierError):
        du.build_upload_provenance(p, source_doi="11.1234/abc")


@pytest.mark.parametrize("text,kind,value", [
    ("10.1000/ABC", "doi", "10.1000/abc"), ("https://doi.org/10.1000/x.y", "doi", "10.1000/x.y"),
    ("PMID: 12345678", "pmid", "12345678"), ("pmc1234", "pmcid", "PMC1234"),
    ("arXiv:2101.00001v2", "arxiv_id", "2101.00001v2"),
])
def test_publication_identifiers_parsed_exactly(text, kind, value):
    assert du.parse_publication_identifier(text) == {"identifier_type": kind, "identifier": value}


@pytest.mark.parametrize("text", ["Glucose sensors in adults", "10.12/x", "doi", "0", "PMC0"])
def test_titles_and_malformed_identifiers_never_link(text):
    with pytest.raises(du.InvalidIdentifierError):
        du.parse_publication_identifier(text)


def test_link_is_user_asserted_exact_identifier_relationship():
    link = du.link_dataset_to_publication("a" * 64, "10.1000/abc")
    assert link["relation"] == "dataset_supplements_article" and link["origin"] == "user_asserted"
    assert link["verification"] == "user_asserted_unverified"
    assert link["target_record_id"] == "doi:10.1000/abc"
    assert link["evidence"]["title_similarity_used"] is False


# ---------------------------------------------------------------- saved map

def _item(link_to=None, licence=""):
    p = du.process_upload(CSV, "glucose.csv")
    prov = du.build_upload_provenance(p, licence=licence)
    link = du.link_dataset_to_publication(p["sha256"], link_to) if link_to else None
    return p, du.to_research_item(p, prov, publication_link=link)


def test_research_item_keeps_provenance_and_no_rows():
    p, item = _item(link_to="10.1000/abc")
    assert item.facet == "datasets" and item.record_type == "dataset_ingested"
    assert item.extension["kind"] == "dataset" and item.extension["ingested"] is True
    assert item.license_status == "licence_unknown"
    assert item.provenance["sha256"] == p["sha256"] and item.provenance["provider"] == "user_upload"
    assert item.extension["provenance_manifest"]["final_dataset_sha256"] == p["sha256"]
    assert item.extension["related_identifiers"][0]["identifier"] == "10.1000/abc"
    assert "preview" not in json.dumps(item.to_map_payload())
    assert "5.5" not in json.dumps(item.to_map_payload()["extension"]["columns"])


def test_provenance_from_another_file_is_refused():
    p = du.process_upload(CSV, "a.csv")
    other = du.build_upload_provenance(du.process_upload(b"x\n1\n", "b.csv"))
    with pytest.raises(du.InvalidProvenanceError):
        du.to_research_item(p, other)


def test_add_to_map_uses_import_path_and_skips_duplicates(tmp_path):
    store = ResearchMapStore(tmp_path / "maps")
    service = ResearchMapService(store)
    _, item = _item()
    first = du.add_upload_to_map(service, store, item)
    assert first["added"] == 1 and first["linked_to_node"] is None
    root = store.get(first["map_id"]).nodes[store.get(first["map_id"]).root_node_id]
    assert root.paper["record_type"] == "dataset_ingested" and root.metadata["facet"] == "datasets"
    again = du.add_upload_to_map(service, store, item, map_id=first["map_id"])
    assert again["skipped"] == 1 and len(store.get(first["map_id"]).nodes) == 1


def test_add_to_map_attaches_under_publication_only_on_exact_identifier(tmp_path):
    store = ResearchMapStore(tmp_path / "maps")
    service = ResearchMapService(store)
    article = UnifiedResearchItem.from_native({"title": "Glucose sensor trial", "doi": "10.1000/ABC",
                                               "record_type": "article"}, facet="articles", provider="OpenAlex")
    similar = UnifiedResearchItem.from_native({"title": "glucose.csv", "doi": "10.1000/other",
                                               "record_type": "article"}, facet="articles", provider="OpenAlex")
    map_id = import_items_to_map(service, store, [article, similar])["map_id"]
    _, linked = _item(link_to="https://doi.org/10.1000/abc")
    report = du.add_upload_to_map(service, store, linked, map_id=map_id)
    m = store.get(map_id)
    parent = next(n for n in m.nodes.values() if n.title == "Glucose sensor trial")
    assert report["linked_to_node"] == parent.id
    edge = next(e for e in m.edges if m.nodes[e.target_id].paper.get("facet") == "datasets")
    assert edge.source_id == parent.id and edge.relation == "dataset_supplements_article"

    store2 = ResearchMapStore(tmp_path / "maps2")
    service2 = ResearchMapService(store2)
    map2 = import_items_to_map(service2, store2, [similar])["map_id"]  # same title as the file, other DOI
    _, unmatched = _item(link_to="10.1000/abc")
    assert du.add_upload_to_map(service2, store2, unmatched, map_id=map2)["linked_to_node"] is None


# ---------------------------------------------------------------- Streamlit page

def _app(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest
    root = Path(__file__).resolve().parents[2]
    shutil.copy2(root / "app.py", tmp_path / "app.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    from sycophancy_search.workspace_store import WorkspaceStore
    project = WorkspaceStore().create_project("Upload test")
    pid = project["id"] if isinstance(project, dict) else project
    app = AppTest.from_file(str(tmp_path / "app.py")).run(timeout=30)
    app.button(key="nav_Research Facets").click().run(timeout=30)
    assert not app.exception
    return app, pid


def test_research_facets_page_uploads_csv_shows_profile_and_adds_to_map(tmp_path, monkeypatch):
    app, pid = _app(tmp_path, monkeypatch)
    assert any(h.value == "Dataset upload" for h in app.subheader)
    app.file_uploader(key="dataset_upload_file").set_value(("glucose.csv", CSV, "text/csv")).run(timeout=30)
    assert not app.exception
    assert not app.error
    metrics = {m.label: m.value for m in app.metric}
    assert metrics["Rows read"] == "3" and metrics["Columns"] == "3" and metrics["Format"] == "CSV"
    profile_table = app.table[-1].value
    assert list(profile_table["column"]) == ["id", "value", "note"]
    assert list(profile_table["missing"]) == [0, 1, 1]
    assert any("SHA-256" in c.value for c in app.caption)
    assert any("Licence: unknown" in c.value for c in app.caption)

    app.text_input(key="dataset_upload_publication_id").input("Some article title").run(timeout=30)
    assert any("invalid_identifier" in e.value for e in app.error)
    assert app.button(key="dataset_upload_add_to_map").disabled
    app.text_input(key="dataset_upload_publication_id").input("10.1000/abc").run(timeout=30)
    assert not app.error
    app.button(key="dataset_upload_add_to_map").click().run(timeout=30)
    assert not app.exception
    assert any("Added the dataset to the map" in s.value for s in app.success)
    maps_dir = tmp_path / "data" / "workspace" / "research_maps" / pid
    saved = [json.loads(p.read_text()) for p in maps_dir.glob("map_*.json")]
    assert len(saved) == 1
    node = next(iter(saved[0]["nodes"].values()))
    assert node["paper"]["record_type"] == "dataset_ingested"
    assert node["paper"]["provenance"]["licence"] == "unknown"


def test_research_facets_page_shows_refusal_for_disguised_executable(tmp_path, monkeypatch):
    app, _ = _app(tmp_path, monkeypatch)
    app.file_uploader(key="dataset_upload_file").set_value(
        ("data.csv", b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 32, "text/csv")).run(timeout=30)
    assert not app.exception
    assert any("refused_file_type" in e.value for e in app.error)
    assert not app.metric
