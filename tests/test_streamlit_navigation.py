"""Offline Streamlit app smoke across all eight user-visible sections."""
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
    sections=("New Research","Access & Evidence","Evidence Lab","Systematic Review",
              "Projects","Chats","Research Map","Settings")
    for section in sections:
        app.button(key="nav_"+section).click().run(timeout=30)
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
