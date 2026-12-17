"""Synthetic checks for the fixes found by the expert-labelled validation.

Real-data numbers live in docs/EXPERT_LABELLED_VALIDATION.md; these cases pin
the behaviour that produced them so a later change cannot quietly undo it.
"""
import pytest

from sycophancy_search import ranker, strict_screen
from sycophancy_search.causal_propositions import RelationshipType, classify_relationship_text
from sycophancy_search.ranker import score_papers


@pytest.mark.parametrize("text,expected", [
    ("Exercise improves memory in older adults.", RelationshipType.DIRECT_CAUSAL),
    ("Obesity contributes to insulin resistance.", RelationshipType.DIRECT_CAUSAL),
    ("The drug was effective in lowering blood pressure.", RelationshipType.DIRECT_CAUSAL),
    ("Smoking was associated with a higher risk of stroke.", RelationshipType.ASSOCIATION),
    ("Rates of asthma were higher among children living near highways than among other children.",
     RelationshipType.ASSOCIATION),
    ("Vitamin D may reduce fracture risk.", RelationshipType.HYPOTHESIS),
    ("Aspirin did not reduce mortality.", RelationshipType.NULL_EFFECT),
    ("Future studies should test whether statins prevent dementia.", RelationshipType.INSUFFICIENT),
])
def test_causal_language_triage_synthetic(text, expected):
    assert classify_relationship_text(text)["relationship_type"] == expected


def test_recommendation_with_reported_finding_still_reads_the_finding():
    out = classify_relationship_text("We found that the intervention reduced falls, and clinicians should consider it.")
    assert out["relationship_type"] == RelationshipType.DIRECT_CAUSAL


def _paper(pid, title, abstract):
    return {"paper_id": pid, "title": title, "abstract": abstract}


def test_strong_keyword_matches_are_not_flattened_by_a_cap():
    query = "statin therapy lowers LDL cholesterol in adults with diabetes"
    strong = _paper("strong", "Lipid outcomes in a diabetes cohort",
                    "Statin therapy lowers LDL cholesterol in adults with diabetes. Statin therapy reduced LDL "
                    "cholesterol by a third in adults with type 2 diabetes; cholesterol lowering persisted.")
    weaker = _paper("weaker", "Lipid outcomes in a diabetes cohort",
                    "Adults with diabetes received statin therapy and we measured cholesterol.")
    filler = [_paper(f"f{i}", "Unrelated title", f"Soil nitrogen and crop yield study {i}.") for i in range(5)]
    scored = {p["paper_id"]: p for p in score_papers([strong, weaker, *filler], query)}
    assert scored["strong"]["bm25_score"] > scored["weaker"]["bm25_score"]
    assert scored["strong"]["relevance_score"] > scored["weaker"]["relevance_score"]


def test_title_overlap_no_longer_outweighs_abstract_evidence():
    query = "vitamin D supplementation reduces fracture risk in older women"
    title_only = _paper("title", "Vitamin D in older women", "A survey of dietary habits in a city.")
    evidence = _paper("evidence", "A randomized trial in elderly participants",
                      "Vitamin D supplementation reduced fracture risk in older women over five years; "
                      "fracture risk fell with supplementation.")
    scored = {p["paper_id"]: p for p in score_papers([title_only, evidence], query)}
    assert scored["evidence"]["relevance_score"] > scored["title"]["relevance_score"]


def test_long_claim_query_keeps_a_paraphrased_relevant_paper_out_of_the_bottom_tier():
    query = "Blocking interleukin six signalling improves survival of septic mice after caecal ligation"
    paper = _paper("p", "IL-6 blockade in sepsis",
                   "Anti-IL-6 antibody improved survival after caecal ligation and puncture in a mouse sepsis model.")
    screen = strict_screen.screen_paper(paper, query)
    assert screen["strict_relevance_label"] == "adjacent"


def test_generic_constants_do_not_touch_the_sycophancy_score(monkeypatch):
    query = "Sycophancy in AI"
    papers = [_paper("a", "Sycophancy in large language models", "Models agree with users even when wrong."),
              _paper("b", "Reward hacking", "Language models exploit reward functions.")]
    before = [p["relevance_score"] for p in score_papers(papers, query)]
    monkeypatch.setattr(ranker, "GENERIC_TITLE_WEIGHT", 50.0)
    monkeypatch.setattr(ranker, "GENERIC_BM25_FLOOR", 1000.0)
    assert [p["relevance_score"] for p in score_papers(papers, query)] == before
