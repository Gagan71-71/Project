"""Offline Streamlit app smoke across all eleven user-visible sections."""
import shutil
from pathlib import Path

import pytest


def test_streamlit_navigation_sections_render_without_app_errors(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest

    root=Path(__file__).resolve().parents[1]
    app_copy=tmp_path/"app.py"
    shutil.copy2(root/"app.py",app_copy)
    shutil.copytree(root/"src",tmp_path/"src")
    # The copied app has no .env; all project persistence is contained in tmp_path.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS","1")
    app=AppTest.from_file(str(app_copy)).run(timeout=30)
    assert not app.exception
    # Sidebar sections. The evidence tools open from papers, Research Map and Write are the
    # two views of Plan & Write, and Source Tools opens from New Research.
    for section in ("Projects","New Research","Plan & Write","Chats","Settings"):
        app.button(key="nav_"+section).click().run(timeout=30)
        assert not app.exception, f"section {section} raised an app exception"
        assert app.session_state["page"]==section
    app.button(key="nav_New Research").click().run(timeout=30)
    app.button(key="open_source_tools").click().run(timeout=30)
    assert not app.exception and app.session_state["page"]=="Research Facets"
    for section in ("Access & Evidence","Evidence Lab","Scientific Assurance","Systematic Review","Research Map","Write"):
        app.session_state["page"]=section; app.run(timeout=30)
        assert not app.exception, f"section {section} raised an app exception"
        assert app.session_state["page"]==section


def test_evidence_lab_exposes_reviewer_confirmed_study_synthesis():
    source=(Path(__file__).resolve().parents[1]/"app.py").read_text(encoding="utf-8")
    required=(
        "study_finding_from_extraction",
        "synthesize_study_findings",
        "Run conservative study-level synthesis",
        "Download study-level synthesis",
        "Save study-level synthesis",
        "recommend_risk_of_bias_framework",
        "study_appraisal_question_type",
    )
    for item in required:
        assert item in source


def test_evidence_lab_runs_reviewer_confirmed_synthesis_end_to_end(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest

    root=Path(__file__).resolve().parents[1]
    app_copy=tmp_path/"app.py"
    shutil.copy2(root/"app.py",app_copy)
    shutil.copytree(root/"src",tmp_path/"src")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS","1")
    app=AppTest.from_file(str(app_copy))
    quote_a="The intervention increased the measured outcome."
    quote_b="The intervention decreased the measured outcome."
    quote_c="The intervention had no clear measured effect."
    base_study={
        "population":"adults",
        "intervention":"intervention X",
        "comparator":"usual care",
        "outcomes":"measured outcome",
        "timeframe":"12 weeks",
        "design":"randomized controlled trial",
        "measurement":"validated scale",
    }
    app.session_state["evidence_lab_studies"]=[
        {"file_name":"study-a.pdf","file_sha256":"a"*64,"chunks":[{"evidence_id":"a1","page":1,"text":quote_a}],
         "extraction":{"study":base_study,"claims":[{"statement":quote_a,"evidence":[{"evidence_id":"a1","page":1,"quote":quote_a}]}]}},
        {"file_name":"study-b.pdf","file_sha256":"b"*64,"chunks":[{"evidence_id":"b1","page":1,"text":quote_b}],
         "extraction":{"study":base_study,"claims":[{"statement":quote_b,"evidence":[{"evidence_id":"b1","page":1,"quote":quote_b}]}]}},
        {"file_name":"study-c.pdf","file_sha256":"c"*64,"chunks":[{"evidence_id":"c1","page":1,"text":quote_c}],
         "extraction":{"study":base_study,"claims":[{"statement":quote_c,"evidence":[{"evidence_id":"c1","page":1,"quote":quote_c}]}]}},
    ]
    app.run(timeout=30)
    app.session_state["page"] = "Evidence Lab"; app.run(timeout=30)
    assert not app.exception
    app.selectbox(key="study_synthesis_direction_0").set_value("positive")
    app.selectbox(key="study_synthesis_direction_1").set_value("negative")
    app.selectbox(key="study_synthesis_direction_2").set_value("null")
    app.text_input(key="study_synthesis_cohort_0").set_value("cohort-A")
    app.text_input(key="study_synthesis_cohort_1").set_value("cohort-A")
    app.text_input(key="study_synthesis_cohort_2").set_value("unknown")
    app.button(key="run_study_level_synthesis").click().run(timeout=30)
    assert not app.exception
    result=app.session_state["evidence_lab_study_synthesis"]
    assert result["study_count"]==3
    assert len(result["pairwise_comparisons"])==3
    classes={row["classification"] for row in result["pairwise_comparisons"]}
    assert "not_independent" in classes
    assert "independence_unverified_candidate" in classes



def test_scientific_assurance_page_exposes_manifest_doi_split_and_adjudication():
    source=(Path(__file__).resolve().parents[1]/"app.py").read_text(encoding="utf-8")
    for item in ("Create content-addressed manifest", "Assign DOI-held-out splits",
                 "Adjudicate reviewer labels", "Evaluate scientific benchmark",
                 "build_reproducibility_manifest", "evaluate_adjudicated_cases", "evidence_records_json", "reviewer_record_json", "align_study_contexts"):
        assert item in source


def test_scientific_assurance_page_renders_without_app_errors(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest

    root=Path(__file__).resolve().parents[1]
    app_copy=tmp_path/"app.py"
    shutil.copy2(root/"app.py",app_copy)
    shutil.copytree(root/"src",tmp_path/"src")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS","1")
    app=AppTest.from_file(str(app_copy)).run(timeout=30)
    app.session_state["page"] = "Scientific Assurance"; app.run(timeout=30)
    assert not app.exception
    assert app.session_state["page"]=="Scientific Assurance"


def test_new_research_draft_survives_navigation_and_app_restart(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest

    root = Path(__file__).resolve().parents[1]
    app_copy = tmp_path / "app.py"
    shutil.copy2(root / "app.py", app_copy)
    shutil.copytree(root / "src", tmp_path / "src")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")

    app = AppTest.from_file(str(app_copy)).run(timeout=30)
    assert not app.exception
    app.text_area(key="research_question").set_value(
        "How does targeted human review improve automated property valuation?"
    )
    app.slider(key="search_discovery_depth").set_value(6)
    app.run(timeout=30)
    assert not app.exception

    app.button(key="nav_Projects").click().run(timeout=30)
    assert not app.exception
    app.button(key="nav_New Research").click().run(timeout=30)
    assert not app.exception
    assert app.text_area(key="research_question").value == (
        "How does targeted human review improve automated property valuation?"
    )
    assert app.slider(key="search_discovery_depth").value == 6

    # A fresh Streamlit session against the same workspace directory simulates reload.
    reopened = AppTest.from_file(str(app_copy)).run(timeout=30)
    assert not reopened.exception
    assert reopened.text_area(key="research_question").value == (
        "How does targeted human review improve automated property valuation?"
    )
    assert reopened.slider(key="search_discovery_depth").value == 6


def test_reopened_session_fills_the_question_once_and_stays_editable(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest
    from sycophancy_search.research_sessions import create_session
    from sycophancy_search.workspace_store import WorkspaceStore

    root = Path(__file__).resolve().parents[1]
    app_copy = tmp_path / "app.py"
    shutil.copy2(root / "app.py", app_copy)
    shutil.copytree(root / "src", tmp_path / "src")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")

    app = AppTest.from_file(str(app_copy)).run(timeout=30)
    store = WorkspaceStore(tmp_path / "data" / "workspace")
    session = create_session(store, "local", None, "Saved question", {})
    app.run(timeout=30)
    app.button(key="recent_research_" + session["id"]).click().run(timeout=30)
    assert not app.exception
    assert app.text_area(key="research_question").value == "Saved question"

    app.text_area(key="research_question").set_value("Edited question").run(timeout=30)
    assert not app.exception
    assert app.text_area(key="research_question").value == "Edited question"
