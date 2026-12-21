"""The New Research page runs NeuroSync only when asked, and shows its answer with the search results."""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "app.py")
LABEL = "Also answer this as a causal question (NeuroSync)"


@pytest.fixture()
def page(monkeypatch, tmp_path):
    from sycophancy_search import causal_engine_service, engine
    from sycophancy_search.facets import search as facet_search

    paper = {"title": "Warfarin and stroke prevention in atrial fibrillation", "doi": "10.1/a",
             "abstract": "Warfarin reduced stroke.", "relevance_band": "direct", "sources": ["stub"]}
    calls = []

    def answer(question, **kwargs):
        calls.append(question)
        return {"pool_size": 1, "candidate_records": [{"pmid": "111", "title": paper["title"],
                                                       "identifiers": {"doi": "10.1/a"}}],
                "summary": {"verdict": "SUPPORTED", "direction": "decrease",
                            "evidence": [{"paper_id": "111", "role": "for the claim", "snippet": "reduced stroke"}]},
                "result": {"candidates": ["111"], "final_top": ["111"]}}

    monkeypatch.chdir(tmp_path)  # the workspace store is relative to the working directory
    monkeypatch.setattr(engine, "run_search", lambda *a, **k: {"papers": [dict(paper)], "capability_status": {}})
    monkeypatch.setattr(facet_search, "run_facet_search", lambda *a, **k: {"results": []})
    monkeypatch.setattr(causal_engine_service, "answer_causal_question", answer)
    app = AppTest.from_file(APP, default_timeout=60).run()
    app.text_area(key="research_question").input("Does warfarin reduce stroke?")
    return app, calls


def _search(app):
    next(b for b in app.button if b.label == "Search literature").click()
    app.run()
    assert not app.exception
    return " ".join(str(m.value) for m in app.markdown)


def test_plain_search_does_not_call_the_engine(page):
    app, calls = page
    text = _search(app)
    assert calls == []
    assert "NeuroSync causal answer" not in text


def test_ticked_search_shows_verdict_and_paper_reading(page):
    app, calls = page
    next(c for c in app.checkbox if c.label == LABEL).check()
    text = _search(app)
    assert calls == ["Does warfarin reduce stroke?"]
    assert "**Verdict:** SUPPORTED" in text
    assert "NeuroSync: used as evidence" in text
    assert not [e for e in app.expander if e.label.startswith("Causal question")]


def test_engine_failure_keeps_the_search_results(page, monkeypatch):
    from sycophancy_search import causal_engine_service

    def boom(*a, **k):
        raise RuntimeError("claude not available")

    monkeypatch.setattr(causal_engine_service, "answer_causal_question", boom)
    app, _ = page
    next(c for c in app.checkbox if c.label == LABEL).check()
    _search(app)
    assert any("claude not available" in e.value for e in app.error)
    assert app.session_state["last_result"]["papers"]
