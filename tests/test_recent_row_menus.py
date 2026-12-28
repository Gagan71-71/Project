"""The ⋯ menu on Recent research. Saved chats are not listed anywhere (user request)."""
from __future__ import annotations

import pytest

from sycophancy_search.research_sessions import (
    create_session, duplicate_session, get_session, list_drafts, list_sessions, purge_session,
    rename_session, restore_session, save_draft, trash_session,
)
from sycophancy_search.workspace_store import WorkspaceStore

from test_app_neurosync_search import page  # noqa: F401  (fixture)


def test_research_can_be_renamed_copied_trashed_restored_and_purged(tmp_path):
    store = WorkspaceStore(tmp_path)
    sid = create_session(store, "local", None, "AI steganography", {})["id"]
    rename_session(store, "local", sid, "Hidden channels")
    copy = duplicate_session(store, "local", sid)
    assert copy["title"] == "Hidden channels copy" and copy["id"] != sid

    save_draft(store, "local", None, {"research_question": "edited"}, slot="session:" + sid)
    with pytest.raises(ValueError):
        purge_session(store, "local", sid)  # only from Trash
    trash_session(store, "local", sid)
    assert [r["id"] for r in list_sessions(store, "local")] == [copy["id"]]
    assert [r["id"] for r in list_sessions(store, "local", deleted=True)] == [sid]
    assert get_session(store, "local", None, sid) is None
    assert list_drafts(store, "local") == []

    restore_session(store, "local", sid)
    assert get_session(store, "local", None, sid)["title"] == "Hidden channels"
    trash_session(store, "local", sid)
    purge_session(store, "local", sid)
    assert list_sessions(store, "local", deleted=True) == []


def test_recent_rows_have_menus_and_delete_goes_to_trash(page):  # noqa: F811
    app, _ = page
    store = WorkspaceStore()
    project = store.create_project("Menus", "")
    chat = store.create_chat("A chat", project["id"])
    research = create_session(store, "local", None, "A question", {})
    app.session_state["expanded_project_ids"] = [project["id"]]
    app.run()
    assert not app.exception
    keys = {str(b.key) for b in app.button}
    assert not any(chat["id"] in key for key in keys)
    assert "nav_Chats" not in keys and not any(key.startswith("project_chats_") for key in keys)
    assert f"menu_rename_research_{research['id']}" in keys
    assert not any(c.value == "No chats yet." for c in app.sidebar.caption)

    app.button(key=f"menu_delete_btn_research_{research['id']}").click().run()
    app.button(key=f"research_trash_{research['id']}").click().run()
    assert not app.exception
    assert list_sessions(store, "local") == []
    app.session_state["page"] = "Trash"
    app.run()
    app.button(key=f"trash_restore_research_{research['id']}").click().run()
    assert not app.exception
    assert [r["id"] for r in list_sessions(store, "local")] == [research["id"]]
