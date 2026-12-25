"""New Research is the main sidebar action with a chat beside it; Plan & Write has one Export menu."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from sycophancy_search.roadmap_export import roadmap_markdown, roadmap_pdf
from sycophancy_search.ui_panels.manuscript_assistant_panel import chat_papers
from sycophancy_search.workspace_store import WorkspaceStore

ROOT = Path(__file__).resolve().parents[1]


def _app(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest
    shutil.copy2(ROOT / "app.py", tmp_path / "app.py")
    shutil.copytree(ROOT / "src", tmp_path / "src")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    return AppTest.from_file(str(tmp_path / "app.py"))


def test_new_research_has_the_project_chat(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    project = WorkspaceStore(tmp_path / "data" / "workspace").create_project("Steganography")
    app.session_state["active_project"] = project["id"]
    app.run(timeout=30)
    assert not app.exception
    assert app.chat_input(key="research_chat_input_" + project["id"]) is not None
    assert any(m.value == "#### Chat" for m in app.markdown)


def test_new_research_without_a_project_says_how_to_chat(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch).run(timeout=30)
    assert not app.exception
    assert any("create a project" in c.value for c in app.caption)


def test_chat_reads_saved_papers_then_new_results_without_duplicates():
    saved = [{"title": "Saved", "doi": "10.1/A"}]
    result = {"papers": [{"title": "Saved again", "doi": "10.1/a"}, {"title": "Fresh"}]}
    assert [p["title"] for p in chat_papers(saved, result)] == ["Saved", "Fresh"]
    assert chat_papers(saved, None) == saved


def test_planning_tools_sit_inside_their_collapsible_section(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    project = WorkspaceStore(tmp_path / "data" / "workspace").create_project("Steganography")
    app.session_state["active_project"] = project["id"]
    app.run(timeout=30)
    app.session_state["page"] = "Write"; app.run(timeout=30)
    assert not app.exception
    tools = next(e for e in app.expander if e.label.startswith("Planning tools"))
    assert [s.value for s in tools.subheader] == ["Evidence you can draw on", "References"]


def test_research_plan_export_carries_evidence_and_references():
    roadmap = {"mode": "Audio book", "steps": [], "limitations": []}
    evidence = [{"title": "Claim", "type": "claim_analysis", "reviewed": False, "review_status": "not recorded"}]
    text = roadmap_markdown(roadmap, evidence, ["Paper (2025)"])
    assert "- Claim [claim_analysis, needs review (not recorded)]" in text
    assert "1. Paper (2025)" in text
    assert "## References" not in roadmap_markdown(roadmap)
    assert roadmap_pdf(roadmap, evidence, ["Paper (2025)"]).startswith(b"%PDF")
