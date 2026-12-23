"""Regression tests for reading gaps found on fresh blind cases (rounds 1 and 2 of the causal-engine loop).

Every sentence here is written for the test; none is copied from a published abstract.
"""
from __future__ import annotations

import json

import pytest

from sycophancy_search import causal_precedents as cp
from sycophancy_search import causal_verdict as cv
from sycophancy_search import study_statistics as stats
from sycophancy_search.proposition_evidence import Proposition, _ratio_inverted, numeric_direction

P = lambda exposure="drug Z", outcome="stroke", comparator="placebo", direction="decrease": Proposition(
    exposure=exposure, outcome=outcome, direction=direction, comparator=comparator)


# Short names and absence aliases -------------------------------------------------------------

def test_aliases_read_abbreviations_whose_initials_match_the_words_before_them():
    found = {a["alias"]: a["phrase"] for a in stats.aliases("The primary outcome was major adverse kidney events (MAKE) at day 90.")}
    assert found == {"MAKE": "major adverse kidney events"}


def test_aliases_ignore_brackets_that_are_not_abbreviations():
    assert stats.aliases("Patients were followed for 12 months (IQR 9-14).") == []


def test_expand_replaces_a_short_name_for_matching_only():
    defined = stats.aliases("The outcome was coronary heart disease (CHD).")
    assert "coronary heart disease" in stats.expand("CHD events were rarer with drug Z.", defined)


def test_an_absence_alias_is_recognised_as_naming_the_outcome():
    text = "Treatment failure was defined as not in clinical remission at week 52 (treatment failure)."
    defined = stats.aliases(text)
    assert any(a["absence"] for a in defined)
    assert stats.names_absence("Treatment failure occurred in 20% with drug Z.", "clinical remission at week 52", defined)


# Estimates -----------------------------------------------------------------------------------

def test_a_signed_value_after_a_label_is_read():
    est = stats.read_estimates("Mean difference in score +9.4 points (95% CI 5.1 to 13.7).")
    assert est and est[0]["value"] == pytest.approx(9.4) and est[0]["significant"] is True


def test_the_level_of_a_confidence_interval_is_not_read_as_the_estimate():
    assert stats.read_estimates("Estimated hazard ratios (nominal 95% confidence intervals) were as follows:") == []


def test_relative_hazard_is_a_ratio_label():
    est = stats.read_estimates("Events were similar (relative hazard [RH], 0.97; 95% CI, 0.81-1.18).")
    assert est and est[0]["scale"] == "ratio" and est[0]["value"] == pytest.approx(0.97) and est[0]["significant"] is False


def test_ratios_listed_under_a_heading_keep_their_outcome_names():
    head = "Hazard ratios (95% CIs) were as follows:"
    items = stats.listed_estimates(head, "stroke, 1.40 (1.10-1.80) with 90 cases; hip fracture, 0.70 (0.50-0.95) with 60 cases.")
    assert [(i["name"], i["direction"], i["significant"]) for i in items] == [
        ("stroke", "increase", True), ("hip fracture", "decrease", True)]
    assert stats.listed_estimates("The trial ran for five years.", "stroke, 1.40 (1.10-1.80)") == []


def test_a_thirty_day_window_is_not_read_as_a_ratio():
    reading = numeric_direction(P(outcome="death"), "The 30-day odds of death were lower with drug Z (odds 0.7, p=0.02).")
    assert reading["direction"] != "increase"


# Which group is the reference ------------------------------------------------------------------

def test_a_stated_reference_group_sets_the_order():
    assert _ratio_inverted(P(), "Hazard ratio for stroke 1.3 with drug Z as the reference.") is True
    assert _ratio_inverted(P(), "Hazard ratio for stroke 0.7 with placebo as the reference.") is False


def test_relative_to_the_active_arm_among_placebo_is_comparator_first():
    sentence = "Relative to the drug Z arm, the hazard ratio for stroke was 1.4 among participants assigned placebo."
    assert numeric_direction(P(), sentence)["direction"] == "decrease"


# Outcome wording -------------------------------------------------------------------------------

def test_survival_counted_against_a_death_outcome_flips_direction():
    sentence = "Survival at one year was 80% with drug Z and 70% with placebo (p=0.01)."
    assert numeric_direction(P(outcome="death"), sentence)["direction"] == "decrease"


def test_a_win_ratio_counts_better_outcomes_so_above_one_is_less_harm():
    text = ("Adults with heart failure were randomised to drug Z or placebo. Win ratio for drug Z versus placebo on the "
            "hierarchy of death and hospitalisation: 1.30 (95% CI 1.10 to 1.55).")
    verdict = cv.causal_verdict({"exposure": "drug Z", "outcome": "death and hospitalisation", "comparator": "placebo",
                                 "direction": "decrease"}, {"studies": [], "evidence": []},
                                [{"id": "S1", "title": "", "abstract": text, "facet": "articles", "study_design": ""}])
    [study] = verdict["studies"]
    assert study["direction"] == "decrease" and study["significant"] is True


# Study profiles --------------------------------------------------------------------------------

def _rec(text, design=""):
    return {"id": "S1", "title": "", "abstract": text, "facet": "articles", "study_design": design}


def test_random_allocation_wording_makes_a_generic_clinical_study_randomised():
    p = cv.study_profile(_rec("Participants were allocated by computer-generated sequence to drug Z or placebo.", "clinical study"))
    assert p["design"] == "randomized_controlled_trial"


def test_a_negated_carryover_is_not_a_design_caveat():
    p = cv.study_profile(_rec("In this randomised crossover trial there was no evidence of carryover between periods.",
                              "randomised crossover trial"))
    assert p["design_caveat"] is False


def test_requiring_vasopressors_is_a_severity_stratum():
    a = cv.study_profile(_rec("Adults with sepsis requiring vasopressors were randomised to drug Z or placebo."))
    b = cv.study_profile(_rec("Adults with sepsis not requiring vasopressors were randomised to drug Z or placebo."))
    finding = {"use": "causal", "direction": "increase", "reasons": []}
    prop = {"exposure": "drug Z", "outcome": "stroke", "direction": "decrease", "comparator": "placebo"}
    assert cv.relationship(finding, finding, a, b, prop) == ("DIFFERENT_POPULATION", "The studies enrolled different severity strata.")


def test_self_report_differs_from_a_verified_outcome():
    assert cv._measurement_differs({"outcome": "biochemically verified abstinence"},
                                   "Abstinence was self-reported at 6 months, with no biochemical verification.")
    assert not cv._measurement_differs({"outcome": "abstinence"}, "Abstinence was self-reported at 6 months.")


def test_an_exposure_written_with_an_alternative_name_matches_either_name():
    text = "Women taking estrogen were followed for ten years; estrogen users had fewer events."
    assert cv._studies_exposure(text, {"exposure": "hormone therapy (estrogen)"})


def test_a_leading_exposure_name_used_throughout_counts_as_the_exposure():
    text = "Users of velarotin had fewer admissions. Velarotin users were older. velarotin was started at diagnosis."
    assert cv._studies_exposure(text, {"exposure": "velarotin maintenance therapy"})


# Precedent lookup ------------------------------------------------------------------------------

def _library(tmp_path, status, n=8):
    rows = [{"id": f"T{i}", "status": status, "relationship": None,
             "text": "registry cohort statin dementia association confounding healthy user adjusted hazard"} for i in range(n)]
    path = tmp_path / "lib.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows))
    return path


def test_precedents_can_make_a_firm_verdict_more_cautious(tmp_path, monkeypatch):
    # The index cache is keyed by the library paths, and each test's tmp_path is unique, so no cache reset is needed.
    monkeypatch.setenv("FORMIDABLE_PRECEDENTS", str(_library(tmp_path, "ASSOCIATION_ONLY")))
    verdict = {"status": "SUPPORTED", "relationship": None, "reasons": [], "studies": [{"use": "association"}]}
    out = cp.review(verdict, {"exposure": "statin", "outcome": "dementia",
                              "population": "registry cohort adjusted hazard confounding healthy user"}, [])
    assert out["status"] in {"ASSOCIATION_ONLY", "INSUFFICIENT_EVIDENCE"}


def test_precedents_never_make_a_verdict_firmer(tmp_path, monkeypatch):
    monkeypatch.setenv("FORMIDABLE_PRECEDENTS", str(_library(tmp_path, "SUPPORTED")))
    verdict = {"status": "INSUFFICIENT_EVIDENCE", "relationship": None, "reasons": [], "studies": []}
    out = cp.review(verdict, {"exposure": "statin", "outcome": "dementia",
                              "population": "registry cohort adjusted hazard confounding healthy user"}, [])
    assert out["status"] == "INSUFFICIENT_EVIDENCE"
