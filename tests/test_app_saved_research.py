"""A finished search comes back with its saved results and can be re-run."""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

from sycophancy_search.workspace_store import WorkspaceStore

APP = str(Path(__file__).resolve().parents[1] / "app.py")
QUESTION = "AI steganography"


@pytest.fixture()
def searches(monkeypatch, tmp_path):
    """Queries sent to the stub engine; set ``fail`` to make the next search raise."""
    from sycophancy_search import engine
    from sycophancy_search.facets import search as facet_search

    class Calls(list):
        fail = False

    calls = Calls()

    def run_search(query, *args, **kwargs):
        calls.append(query)
        if calls.fail:
            raise RuntimeError("provider down")
        paper = {"title": f"AI steganography, run {len(calls)}", "relevance_band": "direct", "sources": ["stub"]}
        return {"papers": [paper], "top_results": [paper], "capability_status": {}}

    monkeypatch.chdir(tmp_path)  # the workspace store is relative to the working directory
    monkeypatch.setattr(engine, "run_search", run_search)
    monkeypatch.setattr(facet_search, "run_facet_search", lambda *a, **k: {"results": []})
    return calls


def _open():
    app = AppTest.from_file(APP, default_timeout=60).run()
    assert not app.exception
    return app


def _click(app, label):
    next(b for b in app.button if b.label.endswith(label)).click()
    app.run()
    assert not app.exception


def _searched():
    app = _open()
    app.text_area(key="research_question").input(QUESTION)
    _click(app, "Search literature")
    return app


def _titles(app):
    result = app.session_state["last_result"]
    return [p["title"] for p in result["papers"]] if result else []


def test_a_new_browser_session_shows_the_last_completed_search(searches):
    _searched()
    app = _open()
    assert _titles(app) == ["AI steganography, run 1"]
    assert app.text_area(key="research_question").value == QUESTION
    assert searches == [QUESTION]  # restored from disk, not searched again


def test_recent_research_opens_after_a_project_appears(searches):
    app = _searched()  # no project yet, so the search is saved as unassigned
    WorkspaceStore().create_project("My research")
    app = _open()
    next(b for b in app.button if str(b.key).startswith("recent_research_research_")).click()
    app.run()
    assert not app.exception
    assert _titles(app) == ["AI steganography, run 1"]


def test_a_newer_unsent_question_is_not_replaced(searches):
    app = _searched()
    app.text_area(key="research_question").input("A question still being typed")
    app.run()
    app = _open()
    assert app.text_area(key="research_question").value == "A question still being typed"
    assert _titles(app) == []


def test_rerun_searches_the_saved_question_again(searches):
    _searched()
    app = _open()
    _click(app, "Re-run search")
    assert searches == [QUESTION, QUESTION]
    assert _titles(app) == ["AI steganography, run 2"]
    assert _titles(_open()) == ["AI steganography, run 2"]


def test_a_failed_rerun_keeps_the_saved_results(searches):
    _searched()
    app = _open()
    searches.fail = True
    _click(app, "Re-run search")
    assert any("provider down" in e.value for e in app.error)
    assert _titles(app) == ["AI steganography, run 1"]
    assert _titles(_open()) == ["AI steganography, run 1"]


def test_a_search_with_no_saved_results_says_so_and_can_be_rerun(searches):
    searches.fail = True
    _searched()
    app = _open()
    next(b for b in app.button if str(b.key).startswith("recent_research_research_")).click()
    app.run()
    assert any("No results were saved" in i.value for i in app.info)
    searches.fail = False
    _click(app, "Re-run search")
    assert _titles(app) == ["AI steganography, run 2"]
