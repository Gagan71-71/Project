"""Analyse and export a collection through the real Streamlit app (issue #213)."""
import shutil
from pathlib import Path

import pytest


def test_analyse_then_export_and_detect_a_stale_analysis(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest

    from sycophancy_search.saved_collections import project_collections
    from sycophancy_search.workspace_store import WorkspaceStore
    root = Path(__file__).resolve().parents[2]
    shutil.copy2(root / "app.py", tmp_path / "app.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    workspace = WorkspaceStore()
    store = project_collections(workspace.root, workspace.create_project("Analysis test")["id"])
    cid = store.create("Statins")["id"]
    paper = {"record_id": "r1", "facet": "articles", "title": "Trial one", "doi": "10.5555/app1", "identifiers": {"doi": "10.5555/app1"},
             "provider": "OpenAlex", "access_status": "abstract_available", "license_status": "licence_unknown",
             "abstract": "We randomly assigned 900 adults to statins or placebo. Statins reduced stroke compared with placebo."}
    store.add_records(cid, [paper])

    app = AppTest.from_file(str(tmp_path / "app.py")).run(timeout=30)
    app.session_state["page"] = "Research Map"; app.run(timeout=30)
    app.text_input(key="collection_exposure_" + cid).set_value("statins")
    app.button(key="collection_analyse_" + cid).click().run(timeout=30)
    assert any("both an exposure and an outcome" in w.value for w in app.warning)
    app.text_input(key="collection_outcome_" + cid).set_value("stroke")
    app.button(key="collection_analyse_" + cid).click().run(timeout=30)
    assert not app.exception
    assert app.session_state["collection_analysis_" + cid]["synthesis"]["conclusion"] == "evidence_for"
    for kind in ("executive_brief", "evidence_report", "slides", "narration"):
        app.selectbox(key="collection_export_kind_" + cid).set_value(kind).run(timeout=30)
        assert not app.exception and not app.error

    store.add_records(cid, [{**paper, "record_id": "r2", "doi": "10.5555/app2", "identifiers": {"doi": "10.5555/app2"}}])
    app.run(timeout=30)
    assert any("changed after this analysis" in w.value for w in app.warning)
