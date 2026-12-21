"""NeuroSync is on by default for a search; Developer options switches it off."""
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


def test_switched_off_search_does_not_call_the_engine(page):
    app, calls = page
    app.toggle(key="search_neurosync").set_value(False)
    text = _search(app)
    assert calls == []
    assert "NeuroSync causal answer" not in text


def test_default_search_shows_verdict_and_paper_reading(page):
    app, calls = page
    assert app.toggle(key="search_neurosync").value is True
    text = _search(app)
    assert calls == ["Does warfarin reduce stroke?"]
    assert "**Verdict:** SUPPORTED" in text
    assert "NeuroSync: used as evidence" in text
    assert not [e for e in app.expander if e.label.startswith("Causal question")]


def test_choice_survives_a_visit_to_another_page(page):
    app, _ = page
    app.toggle(key="search_neurosync").set_value(False).run()
    app.session_state["page"] = "Evidence Lab"
    app.run()
    app.session_state["page"] = "New Research"
    app.run()
    assert not app.exception
    assert app.toggle(key="search_neurosync").value is False


def test_engine_failure_keeps_the_search_results(page, monkeypatch):
    from sycophancy_search import causal_engine_service

    def boom(*a, **k):
        raise RuntimeError("claude not available")

    monkeypatch.setattr(causal_engine_service, "answer_causal_question", boom)
    app, _ = page
    _search(app)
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
    assert "SYCO_PUBLIC_EGRESS_PROXY" in rows["Reason"][1]
    assert rows["Link"][0] == "https://doi.org/10.1/a"
