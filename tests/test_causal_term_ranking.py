"""The causal terms box orders results by what a paper reports, not by the word alone."""
from __future__ import annotations

from pathlib import Path

import pytest

from sycophancy_search.causal_term_ranking import match_paper, order_by_causal_terms, parse_terms, relevance_only

TERMS = ["driven by", "induced by", "root cause", "intervention", "ablation"]


@pytest.mark.parametrize("sentence,level", [
    ("We ablate the identified attention heads and sycophancy decreases.", "tested"),
    ("Ablating these heads reduced sycophantic answers.", "tested"),
    ("Our ablation experiments show the effect depends on one layer.", "tested"),
    ("Sycophancy is driven by human preference feedback.", "claimed"),
    ("Future work could use ablation to find the root cause.", "mentioned"),
    ("We did not perform any ablation.", "mentioned"),
    ("The root cause remains unclear.", "mentioned"),
    ("We ablate one head and the bias remains.", "tested"),
    ("Prior work argues that sycophancy is induced by RLHF.", "mentioned"),
    ("Sycophancy may be induced by reward model bias.", "mentioned"),
    ("We survey intervention methods for sycophancy.", "mentioned"),
])
def test_level_of_a_sentence(sentence, level):
    assert match_paper({"abstract": sentence}, TERMS)["level"] == level


def test_no_term_no_match():
    assert match_paper({"title": "Sycophancy", "abstract": "Models agree with users."}, TERMS) is None


def test_boolean_query_text_becomes_terms():
    assert parse_terms('"AI sycophancy" AND ("driven by" OR "root cause")') == ["AI sycophancy", "driven by", "root cause"]


def _paper(title, band, abstract):
    return {"title": title, "relevance_band": band, "abstract": abstract}


def test_tested_papers_move_up_within_their_band_and_the_old_order_is_kept():
    survey = _paper("survey", "direct", "We survey intervention methods.")
    claim = _paper("claim", "direct", "Sycophancy is driven by feedback.")
    test = _paper("test", "direct", "We ablate one head and sycophancy decreases.")
    off = _paper("off", "adjacent", "We ablate one head and accuracy changes.")
    outside = _paper("outside", "direct", "Ablating the head reduced sycophancy.")
    result = {"papers": [survey, claim, test, off, outside], "top_results": [survey, claim, test, off]}
    order_by_causal_terms(result, TERMS, top_k=4)
    assert [p["title"] for p in result["top_results"]] == ["test", "outside", "claim", "survey"]
    assert [p["title"] for p in relevance_only(result)] == ["survey", "claim", "test", "off"]


def test_empty_box_changes_nothing():
    paper = _paper("a", "direct", "We ablate a head.")
    result = {"papers": [paper], "top_results": [paper]}
    assert order_by_causal_terms(result, [], top_k=5) == {"papers": [paper], "top_results": [paper]}
    assert "causal_match" not in paper


def test_neurosync_uses_the_lighter_model_unless_set(monkeypatch):
    from sycophancy_search import causal_engine_service, claude_code_client

    seen = []
    monkeypatch.setattr(claude_code_client, "ClaudeCodeClient", lambda **kw: seen.append(kw["model"]))
    monkeypatch.delenv("NEUROSYNC_CLAUDE_MODEL", raising=False)
    causal_engine_service.default_client()
    monkeypatch.setenv("NEUROSYNC_CLAUDE_MODEL", "sonnet")
    causal_engine_service.default_client()
    assert seen == ["haiku", "sonnet"]


def test_box_reorders_results_in_the_app_without_calling_neurosync(monkeypatch, tmp_path):
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    from sycophancy_search import causal_engine_service, engine
    from sycophancy_search.facets import search as facet_search

    papers = [{"title": "A survey of sycophancy mitigation", "doi": "10.1/a", "relevance_band": "direct",
               "relevance_score": 0.9, "abstract": "We survey intervention methods for sycophancy.", "sources": ["s"]},
              {"title": "Removing heads in language models", "doi": "10.1/b", "relevance_band": "direct",
               "relevance_score": 0.8, "abstract": "We ablate attention heads and sycophancy decreases.",
               "sources": ["s"]}]
    seen, calls = [], []

    def run(query, *a, **k):
        seen.append(k.get("extra_queries"))
        return {"papers": [dict(p) for p in papers], "capability_status": {}}

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(engine, "run_search", run)
    monkeypatch.setattr(engine, "rank_merged_records", lambda records, *a, **k: (list(records), list(records)))
    monkeypatch.setattr(facet_search, "run_facet_search", lambda *a, **k: {"results": []})
    monkeypatch.setattr(causal_engine_service, "answer_causal_question", lambda *a, **k: calls.append(a))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=60).run()
    app.text_area(key="research_question").input("sycophancy in language models")
    app.text_area(key="research_causal_terms").input("ablation, intervention")
    next(b for b in app.button if b.label == "Search literature").click()
    app.run()
    assert not app.exception and calls == []
    assert seen == [["sycophancy in language models ablation", "sycophancy in language models intervention"]]
    assert [p["title"] for p in app.session_state["last_result"]["top_results"]][0] == papers[1]["title"]
    assert any("Reports its own test: ablation" in e.label for e in app.expander)
    app.selectbox(key="results_sort").set_value("Relevance only").run()
    assert not app.exception
