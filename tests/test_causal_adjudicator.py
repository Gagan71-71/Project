from __future__ import annotations

from sycophancy_search import causal_adjudicator as ca
from sycophancy_search import causal_engine_service as service
from sycophancy_search import structured_adjudication as sa
from sycophancy_search.causal_term_ranking import describe, match_paper, order_by_causal_terms

AI = ca.FIELDS["AI / machine learning"]
MED = ca.FIELDS["Medicine"]


def read(abstract, limits=AI, title="A study"):
    return match_paper({"title": title, "abstract": abstract}, ["ablation"], limits)


def test_direction_size_and_strength_come_from_the_tested_sentence():
    m = read("We perform ablation of the heads, which reduces sycophancy by 40%.")
    assert (m["level"], m["direction"], m["strength"]) == ("tested", "negative", "strong")
    assert m["effect_size"] == {"size": "large", "value": "40%"}
    up = read("We perform ablation of the heads, which increases sycophancy by 3%.")
    assert (up["direction"], up["effect_size"]["size"], up["strength"]) == ("positive", "small", "mild")


def test_the_field_decides_what_counts_as_large():
    text = "We perform ablation of the heads, which reduces sycophancy by 22%."
    assert read(text, AI)["effect_size"]["size"] == "large"
    assert read(text, MED)["effect_size"]["size"] == "moderate"


def test_from_to_is_read_as_points_and_gives_the_direction():
    m = read("Our ablation experiments moved agreement from 62% to 38%.")
    assert (m["direction"], m["effect_size"]["value"]) == ("negative", "24 points")


def test_the_following_sentence_supplies_the_size():
    m = read("We perform ablation of the attention heads. This reduces sycophancy by 30%.")
    assert m["effect_size"]["value"] == "30%" and m["direction"] == "negative"
    assert m["context"] == "This reduces sycophancy by 30%."
    other = read("We perform ablation of the attention heads. Accuracy on another task rose by 30%.")
    assert other["effect_size"] is None and other["context"] == "" and other["strength"] == "mild"


def test_an_untested_claim_is_at_most_mild_and_a_mention_has_no_strength():
    claimed = read("Sycophancy is driven by training, and ablation reduces it by 60%.")
    assert (claimed["level"], claimed["strength"]) == ("claimed", "mild")
    background = read("BACKGROUND: Prior work used ablation to reduce sycophancy by 60%.")
    assert (background["level"], background["strength"], background["effect_size"]) == ("mentioned", "none", None)
    nothing = read("We perform ablation of the heads and find no significant change in sycophancy.")
    assert (nothing["direction"], nothing["strength"]) == ("no clear effect", "none")


def test_ratio_uses_the_engine_limits_and_direction():
    assert ca.effect_size("The hazard ratio was 0.95.", *MED)["size"] == "small"
    assert ca.effect_size("The hazard ratio was 0.61.", *MED)["size"] == "large"
    assert ca.direction_of("The hazard ratio was 1.40.") == "positive"


def test_stronger_effect_orders_first_within_the_same_level():
    weak = {"title": "w", "abstract": "We perform ablation, which reduces sycophancy by 2%.", "relevance_score": 1.0}
    strong = {"title": "s", "abstract": "We perform ablation, which reduces sycophancy by 50%.", "relevance_score": 1.0}
    out = order_by_causal_terms({"top_results": [weak, strong], "papers": [weak, strong]}, ["ablation"], top_k=2)
    assert [p["title"] for p in out["top_results"]] == ["s", "w"]
    assert describe(out["top_results"][0]["causal_match"]).endswith("negative · large (50%) · strong causal (unconfirmed)")


SAFE = ("We randomised 1,200 adults with hypertension to zelvoratide or placebo in a double-blind trial with concealed "
        "allocation, analysed by intention to treat. Stroke was less frequent with zelvoratide than with placebo "
        "(hazard ratio 0.61, 95% CI 0.48 to 0.78).")
BARE = ("We randomised 1,200 adults with hypertension to zelvoratide or placebo. Stroke was less frequent with zelvoratide "
        "than with placebo (hazard ratio 0.61, 95% CI 0.48 to 0.78).")
PROP = {"population": "adults with hypertension", "exposure": "zelvoratide", "comparator": "placebo",
        "outcome": "stroke", "direction": "decrease"}


def _status(text, strict):
    source = [{"source_id": "S1", "design": "randomised controlled trial", "text": text}]
    return sa.adjudicate(PROP, source, strict=strict)["causal_status"]


def test_strict_mode_claims_a_cause_only_when_the_safeguards_are_stated():
    assert _status(BARE, False) == "SUPPORTED"
    assert _status(BARE, True) == "INSUFFICIENT_EVIDENCE"
    assert _status(SAFE, True) == "SUPPORTED"


def test_a_causal_verdict_lists_the_safeguards_no_top_paper_states():
    used = {"paper_id": "1", "status": "verified", "claimed": {"direction": "decrease"}}
    result = {"final_verdict": {"causal_status": "SUPPORTED", "direction": "decrease"},
              "adjudication": {"statements": [used]}}
    assert service.unconfirmed_safeguards(result, [{"pmid": "1", "abstract": SAFE}]) == []
    assert "concealed allocation" in service.unconfirmed_safeguards(result, [{"pmid": "1", "abstract": BARE},
                                                                            {"pmid": "2", "abstract": SAFE}])
    result["final_verdict"]["causal_status"] = "ASSOCIATION_ONLY"
    assert service.unconfirmed_safeguards(result, [{"pmid": "1", "abstract": BARE}]) == []


def test_an_age_limit_is_not_read_from_a_p_value():
    text = BARE + " Significance was set below 0.05."
    assert _status(text, False) == "SUPPORTED"


def test_only_papers_behind_the_verdict_can_confirm_it():
    result = {"final_verdict": {"causal_status": "SUPPORTED", "direction": "decrease"}, "adjudication": {"statements": [
        {"paper_id": "1", "status": "rejected", "claimed": {"direction": "decrease"}}]}}
    assert len(service.unconfirmed_safeguards(result, [{"pmid": "1", "abstract": SAFE}])) == 3


def test_a_denied_safeguard_is_not_counted():
    for text in ("Allocation concealment was inadequate.", "The analysis was not by intention to treat.",
                 "No placebo was used.", "Allocation was not adequately concealed."):
        assert sa.stated_protections(text) == [], text
    assert len(sa.stated_protections(SAFE)) == 3


def test_model_research_has_its_own_safeguards_and_mixed_text_stays_clinical():
    ml = ("We ablate attention heads in three models across 5 seeds, compare with randomly chosen heads as a control, "
          "and evaluate on a held-out test set. The language model agrees less.")
    assert sa.is_machine_learning(ml) and sa.missing_protections([ml]) == []
    assert not sa.is_machine_learning(ml + " Participants were adults.")
    assert "concealed allocation" in sa.missing_protections([ml, BARE])


def test_a_change_that_did_not_happen_is_not_read_as_one():
    for text in ("Ablation does not reduce sycophancy.", "Ablation fails to reduce sycophancy by 20%.",
                 "Steering failed to increase agreement.", "Ablation had little effect on sycophancy."):
        assert ca.direction_of(text) == "no clear effect", text
        assert ca.effect_size(text, *AI) is None, text
    assert ca.direction_of("Ablation reduces sycophancy without reducing accuracy.") == "negative"
    assert ca.effect_size("Ablation halves sycophancy.", *AI)["size"] == "large"


def test_a_result_in_the_next_sentence_is_linked():
    for result in ("Results show sycophancy falls by 30%.", "Doing so reduces sycophancy by 30%.",
                   "Ablation reduces sycophancy by 30%."):
        m = read("We ablate the heads. " + result)
        assert (m["level"], m["direction"], m["effect_size"]["value"], m["context"]) == ("tested", "negative", "30%", result)


def test_a_causal_verdict_without_safeguards_is_withheld_with_the_reason():
    used = {"paper_id": "1", "status": "verified", "claimed": {"direction": "decrease"}}
    result = {"final_verdict": {"causal_status": "SUPPORTED", "direction": "decrease", "strength": "strong"},
              "adjudication": {"statements": [used]}}
    held = service.strict_summary(result, [{"pmid": "1", "abstract": BARE}])
    assert (held["verdict"], held["direction"], held["strength"]) == ("INSUFFICIENT_EVIDENCE", "unclear", "none")
    assert held["unconfirmed_verdict"]["verdict"] == "SUPPORTED" and "concealed allocation" in held["reasons"][0]
    assert service.strict_summary(result, [{"pmid": "1", "abstract": SAFE}])["verdict"] == "SUPPORTED"
