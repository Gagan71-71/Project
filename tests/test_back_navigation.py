"""The Back button returns to the earlier page without dropping what was entered there."""
from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from sycophancy_search import back_navigation as nav

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def _app(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    monkeypatch.setenv("DISABLE_RERANKER", "1")
    return AppTest.from_file(APP, default_timeout=60).run()


def _go(at, page):
    at.session_state["page"] = page
    return at.run()


def _back(at):
    return at.button(key="nav_back")


def test_back_is_disabled_until_there_is_somewhere_to_return_to(tmp_path, monkeypatch):
    at = _app(tmp_path, monkeypatch)
    assert _back(at).disabled
    _go(at, "Access & Evidence")
    assert not _back(at).disabled


def test_back_retraces_pages_and_keeps_typed_text(tmp_path, monkeypatch):
    at = _app(tmp_path, monkeypatch)
    _go(at, "Access & Evidence")
    at.text_input(key="access_title").input("My paper").run()
    _go(at, "Evidence Lab")
    at.text_area(key="research_claim").input("A claim").run()
    _go(at, "Scientific Assurance")

    _back(at).click().run()
    assert at.session_state["page"] == "Evidence Lab"
    assert at.text_area(key="research_claim").value == "A claim"
    _back(at).click().run()
    assert at.session_state["page"] == "Access & Evidence"
    assert at.text_input(key="access_title").value == "My paper"
    _back(at).click().run()
    assert at.session_state["page"] == "New Research"
    assert _back(at).disabled
    assert not at.exception


def test_back_restores_the_papers_that_were_on_the_page():
    first = {"step": "Access & Evidence", "papers": [{"title": "One"}]}
    state = {"page": "Access & Evidence", "workflow_focus": first}
    nav.record(state)
    state.update(page="Evidence Lab", workflow_focus={"step": "Evidence Lab", "papers": [{"title": "One"}]})
    nav.record(state)

    nav.go_back(state, ["Access & Evidence", "Evidence Lab"])

    assert state["page"] == "Access & Evidence"
    assert state["workflow_focus"] == first
    nav.record(state)
    assert state["nav_history"] == []  # going back is not a new visit


def test_back_skips_a_page_the_user_may_no_longer_open():
    state = {"page": "New Research"}
    for page in ("New Research", "Access Admin", "Saved Papers"):
        state["page"] = page
        nav.record(state)

    nav.go_back(state, ["New Research", "Saved Papers"])

    assert state["page"] == "New Research"
