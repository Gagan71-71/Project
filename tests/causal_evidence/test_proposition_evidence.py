"""Proposition-level evidence, cross-study comparison and double-count safeguards (issue #215)."""
import copy
import json

import pytest

from sycophancy_search.causal_graph import find_causal_paths, graph_from_json, graph_to_json
from sycophancy_search.proposition_evidence import (Proposition, assess_evidence, effect_direction, evidence_graph, group_studies,
                                                    synthesise_proposition, verify_synthesis_links)
from sycophancy_search.scientific_context import verify_locator

PROP = Proposition("statins", "stroke", "decrease", population="adults")
SUPPORT = "Statins reduced stroke compared with placebo."
OPPOSE = "Statins increased stroke compared with placebo."
RCT = "Adults were randomly assigned to statins or placebo. "


def paper(n, text, **extra):
    return {"doi": f"10.5555/unit{n}", "title": f"Study {n}", "abstract": text, **extra}


def test_proposition_ids_are_stable_and_content_bound():
    same = Proposition("Statins", " stroke ", "decrease", population="Adults")
    assert same.proposition_id == PROP.proposition_id
    assert Proposition("statins", "stroke", "increase", population="adults").proposition_id != PROP.proposition_id
    assert Proposition.from_dict(PROP.to_dict()) == PROP
    tampered = {**PROP.to_dict(), "direction": "increase"}
    with pytest.raises(ValueError, match="does not match"):
        Proposition.from_dict(tampered)


def test_default_wording_is_grammatical_for_any_exposure():
    assert PROP.text == "Lower stroke in adults is caused by statins"
    assert Proposition("smoking", "asthma", "increase", claim_type="association").text == "Higher asthma is associated with smoking"


@pytest.mark.parametrize("bad", [{"exposure": "", "outcome": "x", "direction": "increase"},
                                 {"exposure": "a1", "outcome": "stroke", "direction": "up"},
                                 {"exposure": "stroke", "outcome": "stroke", "direction": "increase"},
                                 {"exposure": "x1", "outcome": "stroke", "direction": "increase", "verdict": "true"}])
def test_invalid_propositions_are_rejected(bad):
    with pytest.raises(ValueError):
        Proposition.from_dict(bad)


def test_generic_drug_names_must_match_literally():
    prop = Proposition("Drug A", "stroke", "decrease")
    text = "Adults were randomly assigned to {0} or placebo. {0} reduced stroke compared with placebo."
    quote = "{0} reduced stroke compared with placebo."
    same = assess_evidence(prop, paper(1, text.format("Drug A")), quote.format("Drug A"))
    other = assess_evidence(prop, paper(2, text.format("Drug B")), quote.format("Drug B"))
    assert same["label"] == "direct_support"
    assert other["label"] == "neutral" and other["reasons"] == ["different_exposure"]


def test_unidentified_exposure_never_becomes_support():
    row = assess_evidence(PROP, paper(1, RCT + "Treatment reduced stroke."), "Treatment reduced stroke.")
    assert row["label"] not in {"direct_support", "partial_support"}


def test_evidence_keeps_quote_locator_identity_and_access():
    record = paper(1, RCT + SUPPORT, pmid="123", access_status="abstract_available", provenance={"provider": "PubMed"})
    row = assess_evidence(PROP, record, SUPPORT)
    assert row["label"] == "direct_support" and row["exact_quote"] == SUPPORT
    assert verify_locator(row["locator"], record)
    assert row["identifiers"] == {"doi": "10.5555/unit1", "pmid": "123"}
    assert row["access_status"] == "abstract_available" and row["license_status"] == "licence_unknown"
    assert row["provenance"] == {"provider": "PubMed"}
    assert row["risk_of_bias"]["status"] == "not_assessed"
    assert row["risk_of_bias"]["suggested_tool"]["framework"] == "RoB 2"
    assert row["review_status"] == "automated_not_expert_validated"


def test_fabricated_quote_is_insufficient():
    row = assess_evidence(PROP, paper(1, RCT + "Nothing happened."), SUPPORT)
    assert row["label"] == "insufficient_evidence" and row["exact_quote"] is None


def test_assessment_does_not_change_the_record():
    record = paper(1, RCT + SUPPORT, identifiers={"doi": "10.5555/unit1"})
    before = copy.deepcopy(record)
    assess_evidence(PROP, record, SUPPORT)
    synthesise_proposition(PROP, [(record, SUPPORT)])
    assert record == before


def test_ten_repeats_of_one_trial_count_once():
    items = [(paper(i, RCT + "Registered as NCT01234567. " + SUPPORT), SUPPORT) for i in range(10)]
    out = synthesise_proposition(PROP, items)
    assert out["paper_count"] == 10 and out["primary_study_count"] == 1
    assert out["confidence"]["level"] == "low"


def test_independent_trials_raise_confidence_only_to_moderate():
    out = synthesise_proposition(PROP, [(paper(i, RCT + SUPPORT), SUPPORT) for i in range(5)])
    assert out["conclusion"] == "evidence_for" and out["confidence"]["level"] == "moderate"


def test_shared_named_cohort_is_flagged_not_merged():
    text = "We analysed adults in the Riverside Health Study, a cohort. Statins were associated with lower stroke."
    quote = "Statins were associated with lower stroke."
    out = synthesise_proposition(PROP, [(paper(i, text), quote) for i in (1, 2)])
    assert out["primary_study_count"] == 2
    assert out["overlap"]["uncertain_overlaps"][0]["basis"] == "shared_cohort_name"
    assert any("share participants" in step for step in out["verification_plan"])


def test_pooled_paper_naming_several_trials_is_uncertain_not_merged():
    grouping = group_studies([paper(1, "Trial NCT00000001."), paper(2, "We pooled NCT00000001 and NCT00000002.")])
    assert grouping["primary_study_count"] == 2
    assert grouping["uncertain_overlaps"][0]["basis"] == "shared_trial_registration"


def test_review_never_counts_as_an_extra_study():
    review = paper(9, "We pooled randomised trials in adults. " + SUPPORT, title="Statins: a systematic review")
    listed = {**review, "included_studies": [{"doi": "10.5555/unit1"}]}
    for record, status in ((review, "overlap_uncertain"), (listed, "double_count_prevented")):
        out = synthesise_proposition(PROP, [(paper(1, RCT + SUPPORT), SUPPORT), (record, SUPPORT)])
        assert (out["primary_study_count"], out["review_count"]) == (1, 1)
        assert out["overlap"]["uncertain_overlaps"][0]["status"] == status


def test_reviews_alone_do_not_produce_a_conclusion():
    review = paper(9, "We pooled randomised trials in adults. " + SUPPORT, title="Statins: a systematic review")
    out = synthesise_proposition(PROP, [(review, SUPPORT)])
    assert out["abstained"] and out["conclusion"] == "insufficient_evidence"


def test_no_evidence_abstains():
    out = synthesise_proposition(PROP, [])
    assert out["abstained"] and out["statements"] == [] and out["confidence"]["level"] == "none"


def test_conflict_is_reported_with_both_sides():
    out = synthesise_proposition(PROP, [(paper(1, RCT + SUPPORT), SUPPORT), (paper(2, RCT + OPPOSE), OPPOSE)])
    assert out["conclusion"] == "conflicting_evidence"
    assert [c["relation"] for c in out["comparisons"]] == ["genuine_contradiction"]
    assert {s["section"] for s in out["statements"]} >= {"direct_support", "contradiction", "comparison"}


def test_unstated_population_blocks_a_contradiction():
    prop = Proposition("statins", "stroke", "decrease")
    text = "Statins or placebo were randomly assigned. "
    out = synthesise_proposition(prop, [(paper(1, text + SUPPORT), SUPPORT), (paper(2, text + OPPOSE), OPPOSE)])
    assert out["comparisons"][0]["relation"] == "insufficient_information"


def test_observational_agreement_is_never_direct_support_for_causation():
    quote = "Statins were associated with lower stroke."
    items = [(paper(i, "We followed a cohort of adults. " + quote), quote) for i in range(8)]
    out = synthesise_proposition(PROP, items)
    assert out["conclusion"] == "limited_evidence_for" and out["confidence"]["level"] == "low"
    assert out["alternative_explanations"]
    association = Proposition("statins", "stroke", "decrease", population="adults", claim_type="association")
    assert synthesise_proposition(association, items)["primary_study_counts"]["direct_support"] == 8


def test_every_statement_links_to_evidence_and_tampering_is_caught():
    out = synthesise_proposition(PROP, [(paper(1, RCT + SUPPORT + " A limitation was short follow-up."), SUPPORT),
                                        (paper(2, RCT + OPPOSE), OPPOSE)])
    assert verify_synthesis_links(out)["valid"]
    out["statements"][0]["evidence_ids"] = ["ev_missing"]
    assert not verify_synthesis_links(out)["valid"]


def test_graph_keeps_evidence_and_separates_causal_from_associational():
    quote = "Statins were associated with lower stroke."
    out = synthesise_proposition(PROP, [(paper(1, RCT + SUPPORT), SUPPORT),
                                        (paper(2, "We followed a cohort of adults. " + quote), quote),
                                        (paper(3, RCT + "Nothing."), SUPPORT)])
    graph = evidence_graph(out)
    assert graph_from_json(graph_to_json(graph)) == graph
    assert sorted(e["edge_class"] for e in graph["edges"]) == ["causal", "non_causal"]
    for edge in graph["edges"]:
        assert edge["exact_quote"] and edge["locator"] and edge["evidence_label"] and edge["label_reasons"]
        assert edge["claim_id"] == PROP.proposition_id
    assert graph["rejected_claims"][0]["reason"] == "no_exact_source"
    paths = find_causal_paths(graph, "statins", "stroke")
    assert len(paths) == 1 and paths[0]["edges"][0]["paper_id"] == "doi:10.5555/unit1"


def test_output_is_deterministic_json():
    items = [(paper(1, RCT + SUPPORT), SUPPORT), (paper(2, RCT + OPPOSE), OPPOSE)]
    first, second = (json.dumps(synthesise_proposition(PROP, items), sort_keys=True) for _ in range(2))
    assert first == second


def test_benchmark_contract():
    from benchmark.causal_evidence_benchmark import run
    report = run()
    assert report == run() and report["leakage"]["leak_free"]
    for result in report["results"].values():
        assert result["false_support_upgrade_rate"]["numerator"] == 0
        assert result["false_contradiction_rate"]["numerator"] == 0
        for key in ("locator_validity", "study_identity_accuracy", "statement_link_validity"):
            assert result[key]["value"] == 1.0
    assert report["results"]["development"]["failed_cases"] == []


# ------------------------------------------------------------------ which group a comparison describes

def _direction(sentence, exposure="drug X", comparator="placebo", outcome="pain"):
    return effect_direction(Proposition(exposure, outcome, "increase", comparator=comparator), sentence)


@pytest.mark.parametrize("sentence,expected", [
    ("Pain was higher in the drug X group than in the placebo group.", "increase"),
    ("Pain was higher in the placebo group than in the drug X group.", "decrease"),
    ("Pain was lower in the placebo group than with drug X.", "increase"),
    ("The placebo group had lower pain than the drug X group.", "increase"),
    ("Drug X led to lower pain compared with placebo.", "decrease"),
    ("Pain was significantly higher with placebo (P < 0.05).", "decrease"),
])
def test_direction_follows_the_group_not_the_word(sentence, expected):
    assert _direction(sentence) == expected


@pytest.mark.parametrize("sentence,outcome,expected", [
    ("Drug X gave greater reductions in glucose than placebo.", "glucose", "decrease"),
    ("Reductions in glucose were greater with drug X compared with placebo.", "glucose", "decrease"),
    ("Drug X gave a smaller decrease in glucose than placebo.", "glucose", "increase"),
    ("Pain reduction was greater with drug X than placebo.", "pain reduction", "increase"),
    ("Drug X improved pain compared with placebo.", "pain", "decrease"),
    ("Drug X improved mobility compared with placebo.", "mobility", "increase"),
])
def test_size_of_change_outcome_names_and_better(sentence, outcome, expected):
    assert _direction(sentence, outcome=outcome) == expected


@pytest.mark.parametrize("sentence", ["Pain was higher in one group than in the other.", "Pain improved in both groups.",
                                      "Pain was lower in group A than in group B."])
def test_unidentified_groups_leave_the_direction_unknown(sentence):
    assert _direction(sentence) == "unknown"


def test_higher_outcome_in_the_comparator_is_not_support_for_an_increase():
    quote = "Stroke was higher in the placebo group than in the statins group."
    row = assess_evidence(Proposition("statins", "stroke", "increase", comparator="placebo"), paper(1, RCT + quote), quote)
    assert row["evidence_direction"] == "decrease"
    # Formerly a known gap (the role check abstained). The comparator is stated first, so the sentence is
    # read for statins: stroke was lower with statins, which is evidence against "statins increase stroke".
    assert row["label"] == "contradiction" and "exposure_is_comparator" not in row["reasons"]


def test_another_drug_as_comparator_still_abstains():
    quote = "Stroke was higher with aspirin than with statins."
    row = assess_evidence(Proposition("aspirin", "stroke", "decrease", comparator="placebo"), paper(1, RCT + quote), quote)
    assert row["label"] != "direct_support"


def test_evidence_inference_scoring_rules():
    from benchmark import evidence_inference_validation as ei
    case = {"pmcid": "1", "intervention": "statins", "comparator": "placebo", "outcome": "stroke", "gold": "decrease",
            "spans": ["Statins gave a lower rate of stroke than placebo (p < 0.01)."]}
    assert ei.predict(case, scope_given=True)[0] == "decrease"
    null = {**case, "spans": ["Statins reduced stroke compared with placebo (p = 0.31)."]}
    assert ei.predict(null, scope_given=True)[0] == "none"
    clash = {**case, "spans": case["spans"] + ["Statins increased stroke compared with placebo (p < 0.01)."]}
    assert ei.predict(clash, scope_given=True)[0] == ei.ABSTAIN
    summary = ei.summarise([case, null], ["increase", ei.ABSTAIN])
    assert summary["wrong_direction_rate"] == {"numerator": 1, "denominator": 1, "value": 1.0}
    assert summary["coverage"]["value"] == 0.5
