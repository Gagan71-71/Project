"""New Research and Plan & Write have no chat (user request); Plan & Write has one Export menu."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from sycophancy_search.research_sessions import save_draft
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


def test_no_chat_on_new_research_or_write_and_old_chat_data_stays_hidden(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    store = WorkspaceStore(tmp_path / "data" / "workspace")
    project = store.create_project("Steganography")
    chat = store.create_chat("Old discussion", project["id"])
    store.trash_chat(store.create_chat("Trashed discussion")["id"])
    save_draft(store, "local", project["id"], {"composer": "unsent question"}, slot="assistant")
    save_draft(store, "local", project["id"], {"composer": "unsent note"}, slot="chat:" + chat["id"])
    app.session_state["active_project"] = project["id"]
    for page in ("New Research", "Write", "Trash", "Chats"):
        app.session_state["page"] = page
        app.run(timeout=30)
        assert not app.exception, page
        assert not app.chat_input, page
        assert not any(m.value == "#### Chat" for m in app.markdown), page
        shown = [b.label for b in app.button] + [m.value for m in app.markdown]
        assert not any("discussion" in text or "unsent" in text for text in shown), page
    assert app.session_state["page"] == "New Research"  # the removed page cannot be forced
    assert store.get_chat(chat["id"])["title"] == "Old discussion"  # saved data is kept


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
