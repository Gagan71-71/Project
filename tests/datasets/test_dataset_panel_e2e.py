"""DS-10 through the real app (Streamlit AppTest): upload -> parse -> profile -> validate -> link -> cite.

Runs app.py in-process against an isolated working directory. Parsing goes through the
isolated, time- and memory-limited worker exactly as in production.
"""
import io
import json
import shutil
from pathlib import Path

import pytest

from sycophancy_search.dataset_examples import EXAMPLE_NOTICE

ROOT = Path(__file__).resolve().parents[2]
CSV = b"id,glucose,arm\n1,5.4,control\n2,6.1,treated\n3,5.9,treated\n"


def _parquet() -> bytes:
    pa = pytest.importorskip("pyarrow")
    import pyarrow.parquet as pq
    buf = io.BytesIO()
    pq.write_table(pa.table({"id": [1, 2, 3], "glucose": [5.4, 6.1, 5.9], "arm": ["control", "treated", "treated"]}),
                   buf)
    return buf.getvalue()


def _app(tmp_path, monkeypatch, *, role=None):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest
    shutil.copy2(ROOT / "app.py", tmp_path / "app.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    if role:
        monkeypatch.setenv("FORMIDABLE_UI_ROLE", role)
    else:
        monkeypatch.delenv("FORMIDABLE_UI_ROLE", raising=False)
    from sycophancy_search.workspace_store import WorkspaceStore
    pid = WorkspaceStore().create_project("E2E datasets")["id"]
    app = AppTest.from_file(str(tmp_path / "app.py")).run(timeout=60)
    app.button(key="nav_Research Facets").click().run(timeout=60)
    assert not app.exception
    return app, pid


def _texts(elements):
    return [e.value for e in elements]


@pytest.mark.parametrize("name,mime", [("glucose.csv", "text/csv"), ("glucose.parquet", "application/octet-stream")])
def test_upload_parse_profile_validate_link_cite_in_research_output(tmp_path, monkeypatch, name, mime):
    data = CSV if name.endswith(".csv") else _parquet()
    app, pid = _app(tmp_path, monkeypatch)
    app.file_uploader(key="dataset_upload_file").set_value((name, data, mime)).run(timeout=60)
    assert not app.exception and not app.error
    # parse + profile
    metrics = {m.label: m.value for m in app.metric}
    assert metrics["Rows read"] == "3" and metrics["Columns"] == "3"
    assert metrics["Format"] == name.rsplit(".", 1)[1].upper()
    assert any("isolated worker process" in c for c in _texts(app.caption))
    # terms
    app.text_input(key="dataset_upload_licence").input("CC-BY-4.0")
    app.selectbox(key="dataset_upload_access_level").select("open")
    app.run(timeout=60)
    # validate (schema inferred from the file)
    app.button(key="dataset_upload_validate").click().run(timeout=60)
    assert any(s.startswith("Validation: valid") for s in _texts(app.success))
    # link by exact identifier
    app.text_input(key="dataset_upload_publication_id").input("10.1000/glucose").run(timeout=60)
    assert any(c.startswith("Link: confirmed by exact doi 10.1000/glucose") for c in _texts(app.caption))
    # save to the project (workspace binding)
    app.button(key="dataset_upload_save_workspace").click().run(timeout=60)
    assert any("Saved dataset record" in s for s in _texts(app.success))
    records = list((tmp_path / "data" / "workspace" / "datasets" / pid).glob("dataset_*.json"))
    assert len(records) == 1
    record = json.loads(records[0].read_text())
    assert record["workspace_binding"]["project_id"] == pid and record["validation"]["status"] == "valid"
    assert record["terms"]["licence"] == "CC-BY-4.0"
    # cite at the point of use in a research output, then save it to the project
    app.text_input(key="dataset_upload_note_title").input("Glucose by arm")
    app.text_area(key="dataset_upload_note_statements").input("Mean glucose was higher in the treated arm.")
    app.button(key="dataset_upload_create_note").click().run(timeout=60)
    assert not app.exception
    note = app.session_state["dataset_upload_note"]
    sha = record["sha256"]
    assert "- Mean glucose was higher in the treated arm. [D1]" in note["markdown"]
    assert f"SHA-256 {sha}" in note["markdown"] and "Linked publication (confirmed): doi:10.1000/glucose" in note["markdown"]
    assert "Validation: valid" in note["markdown"] and "CC-BY-4.0 (as stated, unverified)" in note["markdown"]
    app.button(key="dataset_upload_save_note").click().run(timeout=60)
    assert any("Saved the research note" in s for s in _texts(app.success))
    project = json.loads((tmp_path / "data" / "workspace" / "projects" / f"{pid}.json").read_text())
    saved = [a for a in project["artifacts"] if a["type"] == "research_output"]
    assert len(saved) == 1 and saved[0]["source_refs"] == [sha] and "[D1]" in saved[0]["payload"]["markdown"]
    # lineage export is offered
    assert any("recorded step(s)" in c for c in _texts(app.caption))


def test_invalid_rows_are_reported_by_column_and_row_without_values(tmp_path, monkeypatch):
    app, _ = _app(tmp_path, monkeypatch)
    app.file_uploader(key="dataset_upload_file").set_value(
        ("bad.csv", b"id,glucose\n1,5.4\n2,SECRETVALUE\n", "text/csv")).run(timeout=60)
    app.radio(key="dataset_upload_schema_mode").set_value("Paste a schema (JSON)").run(timeout=60)
    app.text_area(key="dataset_upload_schema_json").input(json.dumps(
        {"fields": [{"name": "id", "type": "integer"}, {"name": "glucose", "type": "number"}]}))
    app.button(key="dataset_upload_validate").click().run(timeout=60)
    assert any(e.startswith("Validation: invalid") for e in _texts(app.error))
    report = app.session_state["dataset_upload_validation"]
    assert report["errors"][0]["code"] == "type_mismatch" and report["errors"][0]["rows"] == [2]
    assert "SECRETVALUE" not in json.dumps(report)
    app.text_area(key="dataset_upload_schema_json").input("{not json")
    app.button(key="dataset_upload_validate").click().run(timeout=60)
    assert any("Schema not usable" in e for e in _texts(app.error))


def test_restricted_dataset_hides_values_until_revealed(tmp_path, monkeypatch):
    app, _ = _app(tmp_path, monkeypatch)
    app.file_uploader(key="dataset_upload_file").set_value(("p.csv", b"id,name\n1,Jane Secret\n", "text/csv"))
    app.run(timeout=60)
    assert len(app.dataframe) >= 1  # unknown access: preview visible to the uploader in this session
    app.selectbox(key="dataset_upload_access_level").select("restricted").run(timeout=60)
    assert any("Restricted data" in w for w in _texts(app.warning))
    assert not [d for d in app.dataframe if "Jane Secret" in d.value.to_string()]
    app.checkbox(key="dataset_upload_reveal").check().run(timeout=60)
    assert [d for d in app.dataframe if "Jane Secret" in d.value.to_string()]


def test_guided_example_runs_the_whole_path_and_labels_synthetic_data(tmp_path, monkeypatch):
    app, _ = _app(tmp_path, monkeypatch)
    assert any("No dataset yet" in i for i in _texts(app.info))
    assert any("No search yet" in i for i in _texts(app.info))
    assert any(e.label == "Guided example investigation" for e in app.expander)
    app.button(key="facet_example_question").click().run(timeout=60)
    assert app.text_input(key="facet_query").value
    app.button(key="dataset_upload_use_example").click().run(timeout=60)
    assert not app.exception and EXAMPLE_NOTICE in _texts(app.info)
    assert {m.label: m.value for m in app.metric}["Rows read"] == "40"
    app.button(key="dataset_upload_validate").click().run(timeout=60)
    assert any(s.startswith("Validation: valid") for s in _texts(app.success))
    app.button(key="dataset_upload_create_note").click().run(timeout=60)
    assert EXAMPLE_NOTICE in app.session_state["dataset_upload_note"]["markdown"]


def test_tester_role_hides_run_diagnostics(tmp_path, monkeypatch):
    app, _ = _app(tmp_path, monkeypatch, role="tester")
    app.file_uploader(key="dataset_upload_file").set_value(("g.csv", CSV, "text/csv")).run(timeout=60)
    assert not app.exception
    assert not any("isolated worker" in c or "peak memory" in c for c in _texts(app.caption))
    assert any("Tester view" in c for c in _texts(app.sidebar.caption))
