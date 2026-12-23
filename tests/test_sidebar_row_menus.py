"""The ⋯ menu covers recent chats, saved research and unfinished drafts."""
from pathlib import Path

import pytest

from sycophancy_search import research_sessions as rs
from sycophancy_search.workspace_store import WorkspaceStore

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def _seed(tmp_path):
    store = WorkspaceStore(tmp_path)
    session = rs.create_session(store, "local", None, "AI steganography", {})
    rs.save_draft(store, "local", None, {"research_question": "half typed question"})
    return store, session["id"] + ".json", "draft-unassigned.json"


def test_rename_note_export_duplicate(tmp_path):
    store, research, draft = _seed(tmp_path)
    for name in (research, draft):
        rs.rename_entry(store, "local", name, "My name")
        rs.add_entry_note(store, "local", name, "Idea", "check baselines")
        for fmt in rs.ENTRY_EXPORT_FORMATS:
            data = rs.export_entry_bytes(store, "local", name, fmt)[0].decode()
            assert "My name" in data and "check baselines" in data
    rs.save_draft(store, "local", None, {"research_question": "typed more"})
    assert rs.list_drafts(store, "local")[0]["title"] == "My name"  # autosave keeps the name
    rs.duplicate_session(store, "local", research)
    assert len(rs.list_sessions(store, "local")) == 2


def test_delete_goes_to_trash_and_restores(tmp_path):
    store, research, draft = _seed(tmp_path)
    for name in (research, draft):
        rs.trash_entry(store, "local", name)
    assert rs.list_sessions(store, "local") == [] and rs.list_drafts(store, "local") == []
    for row in rs.list_trashed_entries(store, "local"):
        rs.restore_entry(store, "local", row["name"])
    assert len(rs.list_sessions(store, "local")) == 1 and len(rs.list_drafts(store, "local")) == 1


def test_deleted_research_does_not_return_as_a_draft(tmp_path):
    store = WorkspaceStore(tmp_path)
    session = rs.create_session(store, "local", None, "same text", {})
    rs.save_draft(store, "local", None, {"research_question": "same text"})
    rs.trash_entry(store, "local", session["id"] + ".json")
    assert rs.list_drafts(store, "local") == []


def test_names_outside_the_scope_folder_are_refused(tmp_path):
    with pytest.raises(ValueError):
        rs.trash_entry(WorkspaceStore(tmp_path), "local", "../projects/x.json")


def test_sidebar_shows_menus(tmp_path, monkeypatch):
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    monkeypatch.chdir(tmp_path)
    store, research, _ = _seed(tmp_path / "data" / "workspace")
    project = store.create_project("P")
    chat = store.create_chat("Hello", project["id"])
    app = AppTest.from_file(APP, default_timeout=60).run()
    assert not app.exception
    keys = {button.key for button in app.button}
    assert {f"menu_rename_chat_recent_{chat['id']}", f"menu_delete_btn_research_{research[:-5]}",
            "menu_rename_draft_draft-unassigned"} <= keys
    app.button(key=f"menu_delete_btn_research_{research[:-5]}").click().run()
    app.button(key=f"research_trash_{research[:-5]}").click().run()
    assert not app.exception and rs.list_sessions(store, "local") == []
