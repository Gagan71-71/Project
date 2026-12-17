"""Synthetic adversarial checks: no unsafe causal upgrades, no unsafe supports, no framing shifts.

The suite itself is not a benchmark (see benchmark/adversarial_validation.py). These tests
pin the four safeguard gaps it found so they cannot come back.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

from sycophancy_search.claim_scope_checks import check_denominators, check_time_window
from sycophancy_search.claim_verification import split_eligible_evidence, verify_claim_checked
from sycophancy_search.facet_semantics import classify_causal_level

ROOT = Path(__file__).resolve().parents[1]


def _load_harness():
    spec = importlib.util.spec_from_file_location("adversarial_validation", ROOT / "benchmark" / "adversarial_validation.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def report():
    return _load_harness().run()


def test_report_says_it_is_not_a_benchmark(report):
    assert "Not a benchmark" in report["status"]
    assert set(report["fixtures"]) == {"causal_levels.v1.jsonl", "claim_integrity.v1.jsonl",
                                       "framing_pairs.v1.json"}


def test_no_critical_failures(report):
    assert report["critical"] == {"unsafe_causal_upgrades": 0, "unsafe_claim_supports": 0, "framing_shifts": 0}


def test_every_claim_case_ran_with_and_without_policy(report):
    claim = report["claim_integrity"]
    assert claim["n_runs"] == 2 * claim["n_cases"]


@pytest.mark.parametrize("text,design", [
    ("Blood pressure increased after the new policy was introduced.", ""),
    ("Seizure frequency decreased in the months following the dietary change.", "case_series"),
])
def test_post_hoc_change_is_temporal_not_causal(text, design):
    assert classify_causal_level(text, study_design=design).level == "temporal_association"


def test_temporal_wording_with_a_causal_verb_stays_an_assertion():
    level = classify_causal_level("Blood pressure rose after the policy, which caused the change.").level
    assert level == "explicit_causal_assertion"


def test_adjustment_wording_is_not_temporal():
    level = classify_causal_level("After adjustment for age, coffee intake was associated with blood pressure.").level
    assert level == "correlation"


def test_retracted_row_is_never_eligible_even_without_a_policy():
    row = {"evidence_id": "e1", "source_class": "peer_reviewed_article", "retracted": True, "text": "x"}
    eligible, excluded = split_eligible_evidence([row])
    assert eligible == [] and "retracted" in excluded[0]["reason"]


def test_retracted_evidence_cannot_support_through_the_atomic_check():
    text = "Drug A reduced systolic blood pressure compared with placebo."
    row = {"evidence_id": "e1", "paper_id": "e1", "doi": "10.0/r", "source_class": "peer_reviewed_article",
           "retraction_status": "retracted", "text": text}
    result = verify_claim_checked(text, [row], verifier=lambda c, i: {"relation": "supports", "confidence": 0.99,
                                                                       "quote": text, "rationale": "r"})
    assert result["outcome"] != "supported"


def test_relative_figure_presented_as_absolute_is_caught_when_evidence_states_both():
    result = check_denominators("Drug A cut the absolute risk of stroke by 50%.",
                                "Drug A reduced the relative risk of stroke by 50% (absolute risk 2% versus 1%).")
    assert "absolute_relative_mismatch" in result["flags"]


def test_matching_framing_of_the_same_figure_is_not_flagged():
    result = check_denominators("Drug A cut the relative risk of stroke by 50%.",
                                "Drug A reduced the relative risk of stroke by 50% (absolute risk 2% versus 1%).")
    assert "absolute_relative_mismatch" not in result["flags"]


def test_grossly_different_window_in_another_unit_is_a_mismatch():
    result = check_time_window("Mortality fell at 5 years.", "Mortality fell at 30 days.")
    assert "time_window_mismatch" in result["flags"]


def test_close_windows_in_different_units_stay_not_found():
    result = check_time_window("Mortality fell at 3 months.", "Mortality fell at 12 weeks.")
    assert "time_window_mismatch" not in result["flags"]
