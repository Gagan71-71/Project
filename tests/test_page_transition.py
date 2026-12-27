"""Each view is drawn in its own slot, so the previous one is cleared before it loads."""
from __future__ import annotations

from pathlib import Path

import pytest

from sycophancy_search import page_transition as pt

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def test_view_identity_ignores_first_fill_in_of_the_write_view():
    before = {"page": "Plan & Write"}
    after = {"page": "Plan & Write", "plan_write_view": "Research Map", "plan_write_page_seen": "Plan & Write"}
    assert pt.view_identity(before) == pt.view_identity(after)
    assert pt.view_identity({**after, "plan_write_view": "Manuscript"}) != pt.view_identity(after)


def test_view_identity_follows_the_open_chat_only_on_chats():
    assert pt.view_identity({"page": "Chats", "active_chat": "a"}) != pt.view_identity({"page": "Chats", "active_chat": "b"})
    assert pt.view_identity({"page": "Trash", "active_chat": "a"}) == pt.view_identity({"page": "Trash", "active_chat": "b"})


@pytest.fixture()
def app(monkeypatch, tmp_path):
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    monkeypatch.chdir(tmp_path)  # the workspace store is relative to the working directory
    running = AppTest.from_file(APP, default_timeout=60).run()
    assert not running.exception
    return running


def _slot(app):
    return app.session_state[pt.SHOWN_KEY][0]


def test_navigation_changes_slot_and_reruns_keep_it(app):
    first = _slot(app)
    app.run()
    assert _slot(app) == first
    app.button(key="nav_Settings").click().run()
    assert not app.exception
    assert _slot(app) != first
    second = _slot(app)
    app.run()
    assert _slot(app) == second


def test_a_new_search_over_old_results_keeps_typed_values(app, monkeypatch):
    from sycophancy_search import engine

    def run_search(query, *args, **kwargs):
        paper = {"title": "A result for " + query, "relevance_band": "direct", "sources": ["stub"]}
        return {"papers": [paper], "top_results": [paper], "capability_status": {}}

    monkeypatch.setattr(engine, "run_search", run_search)
    app.text_area(key="research_question").input("first question")
    app.button(key="search_literature_submit").click().run()
    before = _slot(app)
    app.text_area(key="research_causal_terms").input("driven by")
    app.text_area(key="research_question").input("second question")
    app.button(key="search_literature_submit").click().run()
    assert not app.exception
    assert _slot(app) != before
    assert app.text_area(key="research_question").value == "second question"
    assert app.text_area(key="research_causal_terms").value == "driven by"
    assert app.session_state["last_query"] == "second question"


@pytest.mark.parametrize("page", ["Plan & Write", "Research Map", "Write", "Saved Papers"])
def test_view_identity_follows_the_project(page):
    key = "Project_select" if page == "Saved Papers" else (
        "Choose project for this output_select" if page == "Write" else "Choose project_select")
    assert pt.view_identity({"page": page, key: "Alpha"}) != pt.view_identity({"page": page, key: "Beta"})
