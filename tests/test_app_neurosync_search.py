"""A search only searches and ranks; NeuroSync runs when its button is pressed."""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "app.py")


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


def _analyse(app):
    app.button(key="run_neurosync_analysis").click()
    app.run()
    assert not app.exception
    return " ".join(str(m.value) for m in app.markdown)


def test_search_alone_does_not_call_the_engine(page):
    app, calls = page
    text = _search(app)
    assert calls == []
    assert "NeuroSync causal answer" not in text
    assert "NeuroSync: used as evidence" not in text
    assert not app.error
    assert app.session_state["last_result"]["papers"]


def test_button_shows_verdict_and_paper_reading(page):
    app, calls = page
    _search(app)
    text = _analyse(app)
    assert calls == ["Does warfarin reduce stroke?"]
    assert "**Verdict:** SUPPORTED" in text
    assert "NeuroSync: used as evidence" in text
    assert not [e for e in app.expander if e.label.startswith("Causal question")]


def test_non_causal_question_gets_a_hint_not_an_error(page, monkeypatch):
    from sycophancy_search import causal_engine_service

    monkeypatch.setattr(causal_engine_service, "answer_causal_question", lambda *a, **k: {
        "error": "the question does not appear to be causal", "summary": {"verdict": "NOT_CAUSAL"}})
    app, _ = page
    _search(app)
    text = _analyse(app)
    assert any("cause-and-effect" in i.value for i in app.info)
    assert not app.error
    assert "**Verdict:**" not in text
    assert app.session_state["last_result"]["papers"]


def test_engine_failure_keeps_the_search_results(page, monkeypatch):
    from sycophancy_search import causal_engine_service

    def boom(*a, **k):
        raise RuntimeError("claude not available")

    monkeypatch.setattr(causal_engine_service, "answer_causal_question", boom)
    app, _ = page
    _search(app)
    _analyse(app)
    assert any("claude not available" in e.value for e in app.error)
    assert app.session_state["last_result"]["papers"]


def test_expanded_paper_names_each_browser_engine_and_its_link(page):
    import hashlib

    app, _ = page
    _search(app)
    key = "browser_access_" + hashlib.sha256(b"10.1/a").hexdigest()[:16]
    app.session_state[key + "_results"] = {
        "chromium": {"results": [{"navigation": {"state": "loaded", "final_url": "https://doi.org/10.1/a"}}]},
        "firefox": {"availability": "egress_proxy_unconfigured", "results": []},
    }
    app.run()
    rows = app.table[0].value
    assert list(rows["Engine"]) == ["Blink (Chromium)", "Gecko", "WebKit"]
    assert list(rows["Link loads"]) == ["YES", "NOT TESTED", "NOT TESTED"]
    assert "PUBLIC_EGRESS_PROXY" in rows["Reason"][1]
    assert rows["Link"][0] == "https://doi.org/10.1/a"


def test_field_choice_sets_what_counts_as_large(page, monkeypatch):
    from sycophancy_search import engine

    paper = {"title": "Heads", "abstract": "We perform ablation of the heads, which reduces sycophancy by 22%.",
             "relevance_band": "direct", "sources": ["stub"]}
    monkeypatch.setattr(engine, "run_search",
                        lambda *a, **k: {"papers": [p := dict(paper)], "top_results": [p], "capability_status": {}})
    app, _ = page
    app.text_area(key="research_causal_terms").input("ablation")
    app.run()

    def size():
        _search(app)
        return app.session_state["last_result"]["papers"][0]["causal_match"]["effect_size"]["size"]

    assert size() == "large"
    app.selectbox(key="research_causal_field").select("Medicine")
    app.run()
    assert size() == "moderate"
    app.selectbox(key="research_causal_field").select("Custom")
    app.run()
    app.number_input(key="research_small_below").set_value(30.0)
    app.number_input(key="research_large_from").set_value(40.0)
    app.run()
    assert size() == "small"
