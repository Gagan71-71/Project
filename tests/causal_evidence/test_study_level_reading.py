"""Study-level reading: design names, numeric direction, quote selection, study profiles and the verdict."""
from __future__ import annotations

import pytest

from sycophancy_search import scientific_context as sc
from sycophancy_search.causal_verdict import relationship, study_profile
from sycophancy_search.collection_analysis import analyse_collection, select_quotes_with_basis
from sycophancy_search.proposition_evidence import Proposition, numeric_direction

P = lambda exposure="drug Z", outcome="stroke", comparator="placebo", direction="decrease": Proposition(
    exposure=exposure, outcome=outcome, direction=direction, comparator=comparator)


@pytest.mark.parametrize("declared,family", [
    ("double-blind randomised controlled trial", "randomized_controlled_trial"),
    ("Randomised placebo-controlled trial", "randomized_controlled_trial"),
    ("cluster-randomised trial", "randomized_controlled_trial"),
    ("meta-analysis of randomised trials", "meta_analysis_of_rcts"),
    ("prospective population-based cohort", "cohort"),
    ("national survey", "cross_sectional"),
    ("mendelian randomisation", "mendelian_randomization"),
])
def test_declared_designs_with_modifiers_map_to_their_family(declared, family):
    assert sc.canonical_design(declared) == family


@pytest.mark.parametrize("sentence,direction", [
    ("Stroke occurred in 2.1% of the drug Z group and 3.4% of the placebo group (hazard ratio 0.61, 95% CI 0.48 to 0.78).", "decrease"),
    ("The rate of stroke was 0.92 per person-year with drug Z and 0.70 with placebo (rate ratio 1.31, 95% CI 1.08 to 1.59).", "increase"),
    ("For placebo versus drug Z, the hazard ratio for stroke was 1.35 (95% CI 1.10 to 1.66).", "decrease"),
    ("Mean stroke score was 4.2 in the intervention arm versus 5.0 in the control arm (difference -0.8, 95% CI -1.9 to 0.3).",
     "none_detected"),
    ("At 12 months, 61% of the drug Z group and 72% of controls remained free of stroke (p=0.01).", "increase"),
])
def test_numeric_direction_reads_groups_order_and_significance(sentence, direction):
    assert numeric_direction(P(), sentence)["direction"] == direction


def test_a_difference_without_stated_order_does_not_set_direction():
    assert numeric_direction(P(), "Stroke differed between groups (difference 0.6, 95% CI 0.4 to 0.8).")["direction"] == "unknown"


def _rec(text, title="[Synthetic] trial", design=""):
    return {"id": "S1", "title": title, "abstract": text, "facet": "articles", "study_design": design}


def test_results_are_quoted_before_methods_and_shortened_names_are_resolved_from_the_paper():
    text = ("We randomised 640 adults to compound QX-7 or placebo. The primary outcome was HbA1c at 26 weeks. "
            "Mean HbA1c was 7.1% with QX-7 and 7.7% with placebo (95% CI for the difference -0.8 to -0.4).")
    quotes, basis = select_quotes_with_basis(_rec(text), P("compound QX-7", "HbA1c at 26 weeks"))
    assert quotes and quotes[0].startswith("Mean HbA1c")


def test_a_related_compound_is_not_the_exposure():
    text = ("We randomised 900 adults with angina to dorvalimide or placebo. Weekly angina episodes were fewer with "
            "dorvalimide (rate ratio 0.68, 95% CI 0.58 to 0.80). Dorvalimide is a related compound in the same class as corvalimide.")
    out = analyse_collection({"records": [_rec(text, design="randomised controlled trial")]},
                             {"exposure": "corvalimide", "outcome": "weekly angina episodes", "direction": "decrease", "comparator": "placebo"})
    assert out["synthesis"]["verdict"]["status"] != "SUPPORTED"


def test_study_profile_reads_design_dose_follow_up_and_analysis():
    p = study_profile(_rec("In this cluster-randomised trial, 1,200 adults aged 40 to 70 received 20 mg daily or placebo "
                           "for 12 months. The intention-to-treat analysis was adjusted for site."))
    assert p["design"] == "randomized_controlled_trial" and p["causal_design"]
    assert p["sample_size"] == 1200 and p["follow_up_months"] == 12 and p["itt"] and p["adjusted"]
    assert "20 mg daily" in p["doses"] and p["age_range"] == [40, 70]


def _finding(direction, use="causal"):
    return {"direction": direction, "use": use, "reasons": []}


def test_relationship_explains_before_calling_a_contradiction():
    base = study_profile(_rec("We randomised 600 adults aged 40 to 70 to drug Z 20 mg or placebo for 12 weeks."))
    same = study_profile(_rec("In a separate trial, 640 adults aged 40 to 70 received drug Z 20 mg or placebo for 12 weeks."))
    kids = study_profile(_rec("We randomised 500 children aged 5 to 11 to drug Z 20 mg or placebo for 12 weeks."))
    long = study_profile(_rec("We randomised 610 adults aged 40 to 70 to drug Z 20 mg or placebo for 5 years."))
    dose = study_profile(_rec("We randomised 620 adults aged 40 to 70 to drug Z 80 mg or placebo for 12 weeks."))
    prop = {"population": "adults", "direction": "decrease"}
    assert relationship(_finding("decrease"), _finding("increase"), base, same, prop)[0] == "DIRECT_CONTRADICTION"
    assert relationship(_finding("decrease"), _finding("increase"), base, kids, prop)[0] == "DIFFERENT_POPULATION"
    assert relationship(_finding("decrease"), _finding("increase"), base, long, prop)[0] == "DIFFERENT_TIME_HORIZON"
    assert relationship(_finding("decrease"), _finding("increase"), base, dose, prop)[0] == "DIFFERENT_ESTIMAND"
    assert relationship(_finding("decrease"), _finding("none_detected", "inconclusive"), base, same, prop)[0] == "NULL_VS_POSITIVE"


def test_reports_sharing_participants_are_overlap_or_analysis_disagreement():
    a = study_profile(_rec("We followed 4,812 adults recruited from Northvale district clinics between 2009 and 2012."))
    b = study_profile(_rec("Among 4,790 adults recruited from Northvale district clinics between 2009 and 2012, the hazard ratio was 1.3."))
    c = study_profile(_rec("In the unadjusted analysis of 4,812 adults recruited from Northvale district clinics between 2009 and 2012, risk was higher."))
    prop = {"population": "", "direction": "increase"}
    assert relationship(_finding("increase", "association"), _finding("increase", "association"), a, b, prop)[0] == "COHORT_OVERLAP"
    a_adj = study_profile(_rec("After adjustment, 4,812 adults recruited from Northvale district clinics between 2009 and 2012 showed no difference."))
    assert relationship(_finding("none_detected", "inconclusive"), _finding("increase", "association"), a_adj, c, prop)[0] \
        == "METHODOLOGICAL_DISAGREEMENT"


def _verdict(texts, prop):
    return analyse_collection({"records": [dict(_rec(t, title=f"[Synthetic] study {i}", design="randomised controlled trial"), id=f"S{i}")
                                           for i, t in enumerate(texts)]}, prop)["synthesis"]["verdict"]


PROP = {"exposure": "drug Z", "outcome": "stroke", "direction": "decrease", "comparator": "placebo", "population": "adults"}


def test_verdict_supported_by_a_randomised_effect_and_refuted_by_the_opposite():
    good = "We randomised 900 adults to drug Z or placebo for 2 years. Stroke occurred in 2.0% of the drug Z group and 3.5% of the placebo group (hazard ratio 0.57, 95% CI 0.42 to 0.77)."
    bad = "We randomised 900 adults to drug Z or placebo for 2 years. Stroke occurred in 4.0% of the drug Z group and 2.5% of the placebo group (hazard ratio 1.60, 95% CI 1.20 to 2.13)."
    assert _verdict([good], PROP)["status"] == "SUPPORTED"
    v = _verdict([bad], PROP)
    assert v["status"] == "REFUTED" and v["direction"] == "increase"


def test_verdict_does_not_upgrade_an_association_or_a_population_mismatch():
    cohort = {"records": [_rec("We followed a cohort of 12,000 adults for 8 years. Drug Z users had a lower rate of stroke than "
                               "non-users (hazard ratio 0.80, 95% CI 0.70 to 0.91).", design="prospective cohort")]}
    assert analyse_collection(cohort, PROP)["synthesis"]["verdict"]["status"] == "ASSOCIATION_ONLY"
    kids = "We randomised 500 children aged 5 to 11 to drug Z or placebo. Stroke occurred in 1.0% of the drug Z group and 2.0% of the placebo group (95% CI 0.30 to 0.80, hazard ratio 0.50)."
    assert _verdict([kids], PROP)["status"] != "SUPPORTED"


def test_a_larger_null_study_blocks_support():
    small = "We randomised 300 adults to drug Z or placebo. Stroke occurred in 2.0% of the drug Z group and 4.0% of the placebo group (hazard ratio 0.50, 95% CI 0.30 to 0.83)."
    large = "We randomised 3,000 adults to drug Z or placebo. Stroke occurred in 3.0% of the drug Z group and 3.1% of the placebo group (hazard ratio 0.97, 95% CI 0.85 to 1.11)."
    assert _verdict([small, large], PROP)["status"] == "INSUFFICIENT_EVIDENCE"


@pytest.mark.parametrize("caveat", [
    "Pre-intervention trends differed between regions, so the parallel-trends assumption was not met.",
    "A carryover effect was evident in the second period.",
    "The instrument was weak (F-statistic below 10).",
    "Differential loss to follow-up was observed between arms.",
])
def test_a_failed_design_assumption_removes_causal_standing(caveat):
    text = ("We randomised 900 adults to drug Z or placebo for 2 years. " + caveat +
            " Stroke occurred in 2.0% of the drug Z group and 3.5% of the placebo group (hazard ratio 0.57, 95% CI 0.42 to 0.77).")
    assert _verdict([text], PROP)["status"] != "SUPPORTED"


def test_a_per_protocol_only_analysis_is_not_a_randomised_comparison():
    text = ("We randomised 900 adults to drug Z or placebo. In the per-protocol analysis of completers, stroke occurred in 2.0% "
            "of the drug Z group and 3.5% of the placebo group (hazard ratio 0.57, 95% CI 0.42 to 0.77).")
    assert _verdict([text], PROP)["status"] != "SUPPORTED"


def test_an_unread_study_of_the_same_question_blocks_a_firm_verdict():
    good = ("We randomised 900 adults to drug Z or placebo for 2 years. Stroke occurred in 2.0% of the drug Z group and 3.5% "
            "of the placebo group (hazard ratio 0.57, 95% CI 0.42 to 0.77).")
    unread = "We randomised 1,100 adults to drug Z or placebo for 2 years. Findings on stroke are described in the full report."
    assert _verdict([good, unread], PROP)["status"] == "INSUFFICIENT_EVIDENCE"


def test_an_effect_in_one_named_population_and_none_in_another_is_context_dependent():
    prop = dict(PROP, population="people with asthma (children and adults)", outcome="exacerbations")
    kids = ("We randomised 760 children aged 5 to 11 to drug Z or placebo for 12 months. Exacerbations occurred in 12% of the "
            "drug Z group and 20% of the placebo group (rate ratio 0.60, 95% CI 0.45 to 0.80).")
    adults = ("We randomised 2,400 adults aged 18 to 65 to drug Z or placebo for 12 months. Exacerbations occurred in 15% of the "
              "drug Z group and 15.5% of the placebo group (rate ratio 0.97, 95% CI 0.85 to 1.10).")
    assert _verdict([kids, adults], prop)["status"] == "CONTEXT_DEPENDENT"
