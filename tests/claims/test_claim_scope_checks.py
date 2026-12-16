"""CV-03/CV-04/CV-05/CV-06: denominators, time windows, intervention/outcome substitution, certainty upgrade,
polarity - each positive and negative, and their effect through verify_claim_checked."""
import pytest

from sycophancy_search.claim_checks import BLOCKING, CAPPING, evidence_view, run_checks
from sycophancy_search.claim_scope_checks import (check_certainty, check_denominators, check_intervention_outcome,
                                                  check_time_window, extract_intervention_outcome)
from sycophancy_search.claim_verification import verify_claim_checked

CLAIM = "Drug X reduced mortality by 20% in adults compared with placebo."
GOOD = "In adults, Drug X reduced mortality by 20% compared with placebo."


def supports(quote):
    return lambda claim, item: {"relation": "supports", "confidence": 0.99, "quote": quote, "rationale": "r"}


def ev(eid, text, **extra):
    return {"evidence_id": eid, "paper_id": eid, "doi": f"10.1/{eid}", "text": text,
            "source_class": "peer_reviewed_article", **extra}


# ---- CV-03 denominators, rate bases, time windows

@pytest.mark.parametrize("claim, evidence, flag", [
    ("12 of 100 patients died.", "12 of 200 patients died.", "denominator_mismatch"),
    ("The trial enrolled participants (n = 120).", "The trial enrolled participants (n = 240).",
     "sample_size_mismatch"),
    ("Incidence was 5 per 1,000 people.", "Incidence was 5 per 100,000 people.", "rate_base_mismatch"),
    ("The absolute risk reduction was 20%.", "The relative risk reduction was 20%.", "absolute_relative_mismatch"),
    ("12 of 100 patients died.", "Twelve patients died.", "denominator_not_found"),
])
def test_denominator_flags(claim, evidence, flag):
    assert flag in check_denominators(claim, evidence)["flags"]


def test_denominators_consistent_and_not_applicable():
    assert check_denominators("12 of 100 patients died (n = 100).", "Overall 12 of 100 died; n = 100.")["status"] \
        == "consistent"
    assert check_denominators("Mortality fell.", "Mortality fell 12 of 100.")["status"] == "not_applicable"


@pytest.mark.parametrize("claim, evidence, flag", [
    ("Pain fell at 12 weeks.", "Pain fell at 24 weeks.", "time_window_mismatch"),
    ("Pain fell in a 6-month trial.", "Pain fell over 1 year.", "time_window_not_found"),
    ("Cases rose between 2010 and 2015.", "Cases rose between 2012 and 2018.", "time_window_mismatch"),
    ("Cases rose in 2019.", "Cases rose sharply.", "time_window_not_found"),
])
def test_time_window_flags(claim, evidence, flag):
    assert flag in check_time_window(claim, evidence)["flags"]


def test_time_window_equivalent_units_and_ranges():
    assert check_time_window("Pain fell in a 12-week trial.", "Pain fell at 84 days.")["status"] == "consistent"
    assert check_time_window("Cases rose from 2010 to 2015.", "Cases rose 2010-2015.")["status"] == "consistent"
    # months are never converted to days or weeks
    assert "time_window_not_found" in check_time_window("at 3 months", "at 12 weeks")["flags"]


# ---- CV-04 intervention / outcome substitution

def test_intervention_and_outcome_extraction_active_passive_intransitive():
    assert extract_intervention_outcome("Aspirin reduced the risk of stroke in adults.")["intervention"] == "Aspirin"
    passive = extract_intervention_outcome("Mortality was reduced by Drug X in adults.")
    assert passive["intervention"] == "Drug X" and passive["outcome"] == "Mortality"
    intrans = extract_intervention_outcome("Mortality fell by 20% with Drug X.")
    assert intrans["intervention"] is None and intrans["outcome"] == "Mortality"


@pytest.mark.parametrize("evidence, flag", [
    ("In adults, Drug Y reduced mortality by 20% compared with placebo.", "intervention_mismatch"),
    ("In adults, Drug X reduced hospital admissions by 20% compared with placebo.", "outcome_mismatch"),
    ("In adults, Drug X plus Drug Z reduced mortality by 20%.", None),
])
def test_substitution_flags(evidence, flag):
    flags = check_intervention_outcome(CLAIM, evidence)["flags"]
    assert (flag in flags) if flag else not (set(flags) & BLOCKING)


def test_combination_vs_single_intervention_is_scope_difference():
    out = check_intervention_outcome("Aspirin plus clopidogrel reduced stroke.", "Aspirin reduced stroke.")
    assert out["flags"] == ["intervention_scope_differs"]


def test_outcome_synonyms_and_structured_pico():
    assert check_intervention_outcome(CLAIM, "Deaths were reduced by Drug X in adults.")["flags"] == []
    out = check_intervention_outcome(CLAIM, "The treatment arm did better.",
                                     {"intervention": "Drug Y", "outcome": "mortality"})
    assert "intervention_mismatch" in out["flags"]


# ---- CV-05 causal / certainty upgrade

def test_certainty_upgrade_only_for_unhedged_causal_claims():
    assert check_certainty(CLAIM, "Drug X may reduce mortality.", claim_causal=True)["flags"] == ["certainty_upgrade"]
    assert check_certainty("Drug X may reduce mortality.", "Drug X may reduce mortality.",
                           claim_causal=True)["flags"] == []
    assert check_certainty(CLAIM, GOOD, claim_causal=True)["flags"] == []


def test_new_flags_are_classified_blocking_or_capping():
    assert {"denominator_mismatch", "time_window_mismatch", "intervention_mismatch", "outcome_mismatch"} <= BLOCKING
    assert {"certainty_upgrade", "time_window_not_found", "intervention_scope_differs"} <= CAPPING
    assert not BLOCKING & CAPPING


def test_run_checks_reports_scope_block():
    result = run_checks(CLAIM, evidence_view(ev("E1", GOOD)))
    assert result["scope"]["intervention_outcome"]["status"] == "consistent"
    assert result["flags"] == []


# ---- through the verifier pipeline: substitutions cannot be supported

@pytest.mark.parametrize("text, outcome, flag", [
    ("In adults, Drug Y reduced mortality by 20% compared with placebo.", "insufficient_evidence",
     "intervention_mismatch"),
    ("In adults, Drug X reduced hospital admissions by 20% compared with placebo.", "insufficient_evidence",
     "outcome_mismatch"),
    ("In adults, Drug X may reduce mortality by 20% compared with placebo.", "partially_supported",
     "certainty_upgrade"),
    ("In adults, Drug X did not reduce mortality by 20% compared with placebo.", "insufficient_evidence",
     "polarity_reversal"),
])
def test_verifier_support_is_overridden_or_capped(text, outcome, flag):
    out = verify_claim_checked(CLAIM, [ev("E1", text)], verifier=supports(text))
    part = out["atomic_claims"][0]
    assert part["outcome"] == outcome
    assert flag in part["judgments"][0]["checks"]["flags"]


def test_time_window_substitution_blocks_support():
    claim = "Drug X reduced pain by 30% at 12 weeks in adults."
    text = "In adults, Drug X reduced pain by 30% at 24 weeks."
    out = verify_claim_checked(claim, [ev("E1", text)], verifier=supports(text))
    assert out["atomic_claims"][0]["outcome"] == "insufficient_evidence"
    assert "time_window_mismatch" in out["atomic_claims"][0]["judgments"][0]["checks"]["flags"]
