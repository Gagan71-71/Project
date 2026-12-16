"""DS-05 lineage export and DS-10 end-to-end path: upload -> parse -> profile -> validate -> link -> cite."""
import copy
import io
import json

import pytest

from sycophancy_search.dataset_citation import CitationError, cite_dataset, render_research_output
from sycophancy_search.dataset_lineage import (LineageError, build_lineage, export_lineage, verify_lineage)
from sycophancy_search.dataset_registry import DatasetRegistry
from sycophancy_search.dataset_workflow import run_dataset_workflow
from sycophancy_search.workspace_store import WorkspaceStore

CSV = b"id,glucose,arm\n1,5.4,control\n2,6.1,treated\n3,5.9,treated\n"
SCHEMA = {"fields": [{"name": "id", "type": "integer", "nullable": False, "constraints": {"unique": True}},
                     {"name": "glucose", "type": "number", "constraints": {"minimum": 0}},
                     {"name": "arm", "type": "string", "constraints": {"enum": ["control", "treated"]}}]}


def _parquet() -> bytes:
    pa = pytest.importorskip("pyarrow")
    import pyarrow.parquet as pq
    buf = io.BytesIO()
    pq.write_table(pa.table({"id": [1, 2, 3], "glucose": [5.4, 6.1, 5.9], "arm": ["control", "treated", "treated"]}),
                   buf)
    return buf.getvalue()


@pytest.fixture
def workspace(tmp_path):
    store = WorkspaceStore(tmp_path / "ws")
    pid = store.create_project("Glucose")["id"]
    return store, DatasetRegistry(store.root), pid


@pytest.mark.parametrize("name,data", [("glucose.csv", CSV), ("glucose.parquet", None)])
def test_end_to_end_upload_parse_profile_validate_link_cite(workspace, name, data):
    store, registry, pid = workspace
    data = data if data is not None else _parquet()
    out = run_dataset_workflow(data, name, schema=SCHEMA, publication_identifier="10.1000/glucose",
                                   licence="CC-BY-4.0", access_level="open", source_url="https://example.org/data",
                                   title="Fasting glucose sample", question="Does the treated arm differ?",
                                   registry=registry, project_id=pid, isolate=True)
    profile = out["profile"]
    sha = profile["sha256"]
    # parse + profile
    assert profile["detected_format"] == name.rsplit(".", 1)[1] and profile["row_count"] == 3
    assert [c["name"] for c in profile["columns"]] == ["id", "glucose", "arm"]
    # validate
    assert out["validation"]["status"] == "valid" and out["validation"]["dataset_sha256"] == sha
    # link
    assert [link["evidence"]["link_label"] for link in out["links"]] == ["confirmed"]
    # cite, at the point of use in the research output
    citation = out["citation"]
    assert sha in citation["text"] and "CC-BY-4.0 (as stated, unverified)" in citation["text"]
    md = out["research_output"]["markdown"]
    assert "[D1]" in md.split("## Data cited")[0] and "[D1] Fasting glucose sample" in md
    assert "Linked publication (confirmed): doi:10.1000/glucose" in md and "Validation: valid" in md
    # workspace binding and lineage
    assert registry.get(pid, out["record"]["dataset_id"])["validation"]["status"] == "valid"
    kinds = [s["kind"] for s in out["lineage"]["steps"]]
    assert kinds == ["upload", "parse_and_profile", "terms_recorded", "validate", "link_publication", "cite"]
    assert verify_lineage(out["lineage"])["valid"]


def test_workflow_refusal_saves_nothing(workspace):
    _, registry, pid = workspace
    from sycophancy_search import dataset_upload as du
    with pytest.raises(du.DatasetUploadError):
        run_dataset_workflow(b"\x7fELF" + b"\x00" * 60, "x.csv", registry=registry, project_id=pid, isolate=False)
    assert registry.list(pid, include_restricted=True) == []


def test_inferred_schema_and_metadata_links(workspace):
    _, _, _ = workspace
    out = run_dataset_workflow(CSV, "g.csv", schema="infer", isolate=False, related_identifiers=[
        {"relationType": "IsSupplementTo", "relatedIdentifier": "10.5555/x"},
        {"relationType": "IsVersionOf", "relatedIdentifier": "10.5555/y"}])
    assert out["validation"]["status"] == "valid" and out["record"] is None
    assert [l["evidence"]["link_basis"] for l in out["links"]] == ["explicit_identifier_in_dataset_metadata"]
    assert out["skipped_related_identifiers"][0]["entry"] == "2"
    assert out["lineage"]["workspace_project_id"] is None


def test_restricted_dataset_values_never_reach_records_lineage_or_citation(workspace):
    _, registry, pid = workspace
    out = run_dataset_workflow(b"id,name\n1,Jane Secret\n", "p.csv", access_level="restricted",
                               registry=registry, project_id=pid, isolate=False)
    assert out["session_profile"]["preview"] == []
    for blob in (out["record"], out["lineage"], out["citation"], out["research_output"]):
        assert "Jane Secret" not in json.dumps(blob)
    assert registry.list(pid) == []


# ------------------------------------------------------------------ DS-05 lineage export

@pytest.fixture
def lineage():
    return run_dataset_workflow(CSV, "g.csv", schema=SCHEMA, publication_identifier="PMC1234567",
                                isolate=False)["lineage"]


def test_lineage_exports_in_three_formats_without_cell_values(lineage):
    as_json = json.loads(export_lineage(lineage, "json"))
    assert as_json["head_sha256"] == lineage["head_sha256"] and as_json["contains_cell_values"] is False
    prov = json.loads(export_lineage(lineage, "prov-json"))
    assert f"sha256:{lineage['dataset_sha256']}" in prov["entity"]
    assert len(prov["activity"]) == len(lineage["steps"]) and prov["wasGeneratedBy"] and prov["used"]
    md = export_lineage(lineage, "markdown")
    assert md.startswith("# Dataset lineage: g.csv") and "| 4 | link_publication |" in md
    for text in (json.dumps(as_json), json.dumps(prov), md):
        assert "control" not in text and "5.4" not in text


def test_tampered_lineage_fails_verification_and_export(lineage):
    for mutate in (lambda l: l["steps"][1]["details"].update(encoding="latin-1"),
                   lambda l: l["steps"].reverse(),
                   lambda l: l["steps"].pop(3),
                   lambda l: l.update(dataset_sha256="c" * 64),
                   lambda l: l["provenance_manifest"].update(dataset_name="other")):
        bad = copy.deepcopy(lineage)
        mutate(bad)
        assert not verify_lineage(bad)["valid"]
        with pytest.raises(LineageError):
            export_lineage(bad, "json")
    with pytest.raises(LineageError):
        export_lineage(lineage, "xml")


def test_lineage_refuses_records_from_another_dataset():
    a = run_dataset_workflow(CSV, "a.csv", schema=SCHEMA, isolate=False)
    b = run_dataset_workflow(b"q\n1\n", "b.csv", schema="infer", isolate=False)
    with pytest.raises(LineageError):
        build_lineage(a["profile"], b["provenance"])
    with pytest.raises(LineageError):
        build_lineage(a["profile"], a["provenance"], validation=b["validation"])


# ------------------------------------------------------------------ citations

def test_unknown_licence_and_missing_source_are_said_plainly():
    out = run_dataset_workflow(CSV, "g.csv", isolate=False)
    text = out["citation"]["text"]
    assert "Licence: unknown (not stated)." in text and "Source: not stated." in text
    assert out["citation"]["validation_status"] == "not_validated"
    assert out["citation"]["csl_json"]["type"] == "dataset" and out["citation"]["bibtex"].startswith("@misc{")


def test_research_output_refuses_uncited_dataset_statements():
    out = run_dataset_workflow(CSV, "g.csv", isolate=False)
    with pytest.raises(CitationError):
        render_research_output("Note", [{"text": "Claim", "datasets": ["d" * 64]}], [out["citation"]])
    with pytest.raises(CitationError):
        render_research_output("", [], [out["citation"]])
    with pytest.raises(CitationError):
        cite_dataset(out["profile"], {"sha256": "e" * 64})
