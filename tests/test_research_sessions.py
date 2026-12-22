"""Persistence and lifecycle regression tests for research drafts and Recent sessions."""
from sycophancy_search.workspace_store import WorkspaceStore
from sycophancy_search.research_sessions import (
    create_session, get_session, list_sessions, load_draft, save_draft, update_session,
)


def test_draft_survives_store_reopen_and_is_project_scoped(tmp_path):
    root = tmp_path / "workspace"
    store = WorkspaceStore(root)
    first = store.create_project("First")["id"]
    second = store.create_project("Second")["id"]
    values = {
        "research_question": "How does human review affect automated valuation?",
        "search_discovery_depth": 5,
        "search_embeddings": True,
        "unrelated_secret": "must not persist",
    }
    save_draft(store, "local", first, values)
    reopened = WorkspaceStore(root)
    assert load_draft(reopened, "local", first) == {
        "research_question": values["research_question"],
        "search_discovery_depth": 5,
        "search_embeddings": True,
    }
    assert load_draft(reopened, "local", second) == {}


def test_session_is_visible_before_results_and_updates_in_place(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    project = store.create_project("Research")["id"]
    session = create_session(store, "local", project, "Human oversight in automated valuation", {
        "iterations": 4, "per_provider": 20,
    })
    recent = list_sessions(store, "local", project)
    assert len(recent) == 1
    assert recent[0]["id"] == session["id"]
    assert recent[0]["status"] == "searching"
    assert recent[0]["title"] == "Human oversight in automated valuation"

    update_session(store, "local", project, session["id"], status="completed",
                   result={"papers": [{"title": "Evidence"}]}, recommendations={"recommendations": []})
    restored = get_session(store, "local", project, session["id"])
    assert restored["status"] == "completed"
    assert restored["result"]["papers"][0]["title"] == "Evidence"
    assert len(list_sessions(store, "local", project)) == 1


def test_failed_session_remains_reopenable_and_project_isolated(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    first = store.create_project("First")["id"]
    second = store.create_project("Second")["id"]
    session = create_session(store, "local", first, "A failed research query", {})
    update_session(store, "local", first, session["id"], status="failed", error="provider unavailable")
    assert list_sessions(store, "local", first)[0]["status"] == "failed"
    assert list_sessions(store, "local", second) == []
    assert get_session(store, "local", second, session["id"]) is None


def test_invalid_session_status_is_rejected(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    project = store.create_project("Research")["id"]
    session = create_session(store, "local", project, "A valid query", {})
    import pytest
    with pytest.raises(ValueError):
        update_session(store, "local", project, session["id"], status="unknown")
