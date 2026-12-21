"""NeuroSync inside the literature search: shared paper pool, labelled readings, one list."""
from __future__ import annotations

import pytest

from sycophancy_search import causal_search_workflow as wf


@pytest.fixture(autouse=True)
def identity_check(monkeypatch):
    """No registry calls in tests; records every paper that was checked."""
    checked = []

    def check(paper):
        checked.append(paper["title"])
        paper["integrity_audit"] = {"publication_decision": "publish"}
        return paper

    monkeypatch.setattr(wf, "verify_live_candidate", check)
    return checked


def _paper(title, doi="", pmid="", abstract="An abstract."):
    return {"title": title, "doi": doi, "pmid": pmid, "abstract": abstract, "relevance_band": "direct"}


FOUND_A = _paper("Warfarin and stroke prevention in atrial fibrillation", doi="10.1/a")
FOUND_B = _paper("A second trial of anticoagulation in older adults", doi="10.1/b")


def _engine(records, *, top, evidence):
    calls = {}

    def answer(question, **kwargs):
        calls.update(kwargs, question=question)
        return {"candidate_records": records, "pool_size": 3, "proposition": {"exposure": "warfarin"},
                "summary": {"verdict": "SUPPORTED", "evidence": evidence},
                "result": {"candidates": [r["pmid"] for r in records], "final_top": top,
                           "rerank": {"judged": {r["pmid"]: {"full_match": True} for r in records}}}}

    return answer, calls


def test_search_papers_are_handed_to_the_engine_and_readings_land_on_them(identity_check):
    records = [
        {"pmid": "111", "title": FOUND_B["title"], "identifiers": {"doi": "10.1/b"}},
        {"pmid": "222", "title": "A trial only the targeted causal search found", "identifiers": {},
         "abstract": "Text.", "providers": ["PubMed"]},
    ]
    answer, calls = _engine(records, top=["111"],
                            evidence=[{"paper_id": "111", "role": "for the claim", "snippet": "fewer strokes"}])
    a, b = dict(FOUND_A), dict(FOUND_B)
    result = {"papers": [a, b], "top_results": [a, b]}
    wf.attach_causal_reading(result, "Does warfarin reduce stroke?", verify=False, answer=answer)

    assert [p["title"] for p in calls["extra_papers"]] == [a["title"], b["title"]]
    assert calls["verify"] is False
    # the deciding paper comes first, and the engine-only paper joins the same list
    assert [p["title"] for p in result["top_results"]] == [b["title"], a["title"], records[1]["title"]]
    assert b["causal_reading"]["status"] == "evidence"
    assert "causal_reading" not in a  # the engine did not read it, so nothing is claimed
    added = result["top_results"][2]
    assert added["relevance_band"] == "causal engine"
    assert added["url"] == "https://pubmed.ncbi.nlm.nih.gov/222/"
    assert added["causal_reading"] == {"status": "read", "full_match": True}
    # only the engine-only paper still needs the identity and licence checks
    assert identity_check == [records[1]["title"]]
    assert added["integrity_audit"] and added["licence_summary"]["reuse_decision"]
    assert result["neurosync"]["summary"]["verdict"] == "SUPPORTED"


def test_engine_only_paper_that_fails_the_identity_check_says_so():
    records = [{"pmid": "222", "title": "A trial with an identifier that does not resolve", "identifiers": {}}]
    answer, _ = _engine(records, top=[], evidence=[])
    result = {"papers": [], "top_results": []}
    wf.attach_causal_reading(result, "q?", answer=answer, verify_record=lambda paper: None)
    assert "did NOT pass" in result["top_results"][0]["explanation"]


def test_deciding_paper_below_the_display_cut_is_shown():
    records = [{"pmid": "111", "title": FOUND_B["title"], "identifiers": {"doi": "10.1/b"}}]
    answer, _ = _engine(records, top=["111"], evidence=[{"paper_id": "111", "role": "context", "snippet": "s"}])
    a, b = dict(FOUND_A), dict(FOUND_B)
    result = {"papers": [a, b], "top_results": [a]}
    wf.attach_causal_reading(result, "q?", answer=answer)
    assert [p["title"] for p in result["top_results"]] == [b["title"], a["title"]]
    assert len(result["papers"]) == 2  # joined, not duplicated


def test_engine_with_no_answer_keeps_the_search_results():
    a = dict(FOUND_A)
    result = {"papers": [a], "top_results": [a]}
    wf.attach_causal_reading(result, "q?", answer=lambda q, **kw: {
        "error": "no papers found for this question", "summary": {"verdict": "INSUFFICIENT_EVIDENCE"}})
    assert result["top_results"] == [a]
    assert result["neurosync"]["error"] == "no papers found for this question"


def test_engine_judges_workspace_papers_together_with_its_own_search():
    """The real service joins ``extra_papers`` with its search and returns what it read."""
    from sycophancy_search import causal_engine_service as svc

    class Client:
        def complete_json(self, system, payload):
            return {}

    def search(query, per_page=100):
        return [{"pmid": "1", "title": "Warfarin reduced stroke in a randomised trial",
                 "abstract": "Warfarin reduced stroke compared with placebo."}]

    out = svc.answer_causal_question(
        "Does warfarin reduce stroke?",
        proposition={"population": "", "exposure": "warfarin", "comparator": "placebo", "outcome": "stroke",
                     "direction": "decrease"},
        client=Client(), verify=False, search=search, trial_search=search, use_registry=False, use_chembl=False,
        harms=0, matcher=None,
        extra_papers=[{"title": "Stroke rates with warfarin in a cohort", "doi": "10.1/c",
                       "abstract": "Warfarin users had fewer strokes."}])
    assert out["pool_size"] == 2
    assert {r["pmid"] for r in out["candidate_records"]} == {"1", "doi:10.1/c"}
