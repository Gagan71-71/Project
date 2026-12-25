"""Unfinished drafts have the ⋯ menu; deleted drafts can be restored from Trash."""
from pathlib import Path

import pytest

from sycophancy_search import research_sessions as rs
from sycophancy_search.workspace_store import WorkspaceStore

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def _draft(store, text="half typed question"):
    rs.save_draft(store, "local", None, {"research_question": text})
    return "draft-unassigned.json"


def test_name_and_notes_survive_autosave_and_export(tmp_path):
    store = WorkspaceStore(tmp_path)
    name = _draft(store)
    rs.rename_draft(store, "local", name, "My name")
    rs.add_draft_note(store, "local", name, "Idea", "check baselines")
    _draft(store, "typed more")
    assert rs.list_drafts(store, "local")[0]["title"] == "My name"
    for fmt in rs.DRAFT_EXPORT_FORMATS:
        data = rs.draft_export_bytes(store, "local", name, fmt)[0].decode()
        assert "My name" in data and "check baselines" in data and "typed more" in data


def test_trash_restore_and_purge(tmp_path):
    store = WorkspaceStore(tmp_path)
    name = _draft(store)
    rs.trash_draft(store, "local", name)
    assert rs.list_drafts(store, "local") == []
    trashed = rs.list_trashed_drafts(store, "local")[0]["id"]
    _draft(store, "a newer one")
    with pytest.raises(ValueError):
        rs.restore_draft(store, "local", trashed)
    with pytest.raises(ValueError):
        rs.purge_draft(store, "local", name)  # not in Trash
    rs.trash_draft(store, "local", name)
    rs.restore_draft(store, "local", trashed)
    assert rs.load_draft(store, "local", None)["research_question"] == "half typed question"
    for row in rs.list_trashed_drafts(store, "local"):
        rs.purge_draft(store, "local", row["id"])
    assert rs.list_trashed_drafts(store, "local") == []


def test_names_outside_the_scope_folder_are_refused(tmp_path):
    with pytest.raises(ValueError):
        rs.trash_draft(WorkspaceStore(tmp_path), "local", "../projects/x.json")


def test_purging_a_project_removes_its_trashed_drafts(tmp_path):
    store = WorkspaceStore(tmp_path)
    project = store.create_project("P")
    rs.save_draft(store, "local", project["id"], {"research_question": "q"})
    rs.trash_draft(store, "local", f"draft-{project['id']}.json")
    store.trash_project(project["id"])
    store.purge_project(project["id"])
    assert not list(tmp_path.glob(".research_sessions/*/*draft-*"))


def test_deleting_from_the_sidebar_does_not_bring_the_draft_back(tmp_path, monkeypatch):
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    monkeypatch.delenv("FORMIDABLE_UI_ROLE", raising=False)
    app = AppTest.from_file(APP, default_timeout=60)
    app.run()
    next(a for a in app.text_area if a.key == "research_question").input("half typed question").run()
    assert rs.list_drafts(WorkspaceStore(), "local")
    name = rs.list_drafts(WorkspaceStore(), "local")[0]["file"]
    app.button(key=f"menu_delete_btn_draft_{name}").click().run()
    app.button(key=f"draft_trash_{name}").click().run()
    app.run()
    assert not app.exception
    assert rs.list_drafts(WorkspaceStore(), "local") == []
    assert next(a for a in app.text_area if a.key == "research_question").value == ""
    assert len(rs.list_trashed_drafts(WorkspaceStore(), "local")) == 1
