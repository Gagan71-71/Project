"""PI-07: causal levels stay separate; correlation is never upgraded to causation."""
import pytest

from sycophancy_search.facet_reasoning import EvidenceRef
from sycophancy_search.facet_semantics import (CAUSAL_LEVELS, SUPPORTED_BY, assess_causal_support, can_support,
                                               classify_causal_level, combine_levels)

RCT = "randomized_controlled_trial"


@pytest.mark.parametrize("quote,design,level", [
    # positive: each level from its own wording
    ("Hospital admissions rose in the months after the heatwave.", "", "temporal_association"),
    ("HbA1c fell after metformin was started.", "", "temporal_association"),
    ("Metformin use was associated with lower HbA1c.", "", "correlation"),
    ("Coffee intake correlated with sleep latency (r = 0.4).", "", "correlation"),
    ("Metformin lowers glucose output via AMPK pathway activation, which reduces HbA1c.", "", "mechanism"),
    ("Metformin reduced HbA1c compared with placebo.", RCT, "causal_inference"),
    ("Using rainfall as an instrument, schooling increases earnings.", "instrumental_variable", "causal_inference"),
    ("Metformin reduces HbA1c in our registry data.", "cross_sectional", "explicit_causal_assertion"),
    ("Smoking causes lung cancer.", "", "explicit_causal_assertion"),
    # negative and ambiguous outcomes are not levels of support
    ("Metformin did not reduce HbA1c compared with placebo.", RCT, "no_effect_reported"),
    ("Metformin may reduce HbA1c.", RCT, "hypothesis_only"),
    ("Reverse causation cannot be excluded between obesity and depression.", "", "insufficient"),
    ("The cohort included 5000 adults.", "", "insufficient"),
])
def test_level_classification(quote, design, level):
    assert classify_causal_level(quote, study_design=design).level == level


@pytest.mark.parametrize("quote", [
    "Metformin was strongly associated with lower HbA1c (r = 0.9), which shows metformin causes lower HbA1c.",
    "Ice cream sales are correlated with drownings; ice cream leads to drowning.",
    "Exposure was linked to disease, proving that exposure increases risk.",
])
def test_adversarial_correlation_dressed_as_causation_stays_correlation(quote):
    # Even with a randomised design declared, associational wording is a correlation.
    assert classify_causal_level(quote, study_design=RCT).level == "correlation"


def test_design_is_taken_from_the_record_never_from_wording():
    quote = "In this randomised trial, metformin reduces HbA1c."
    assert classify_causal_level(quote, study_design="").level == "explicit_causal_assertion"
    assert classify_causal_level(quote, study_design=RCT).level == "causal_inference"


def test_no_correlation_or_temporal_row_supports_causal_claims():
    for claim in ("causal_inference", "explicit_causal_assertion", "mechanism"):
        assert "correlation" not in SUPPORTED_BY[claim]
        assert "temporal_association" not in SUPPORTED_BY[claim]
    assert can_support("correlation", "causal_inference")
    assert not can_support("causal_inference", "explicit_causal_assertion")
    with pytest.raises(ValueError):
        can_support("vibes", "correlation")


def test_many_correlations_never_combine_into_causation():
    refs = [(EvidenceRef(f"r{i}", "summary", "X was associated with Y."), "prospective_cohort") for i in range(25)]
    result = assess_causal_support("causal_inference", refs)
    assert not result.supported and result.supporting == ()
    assert result.best_level == "correlation"
    assert "not supported" in result.explanation and result.missing_evidence
    combined = combine_levels(["correlation"] * 25)
    assert combined["levels_observed"] == {"correlation": 25}
    assert combined["causal_inference_present"] is False


def test_causal_claim_supported_only_by_causal_level_statement():
    refs = [(EvidenceRef("r1", "summary", "Metformin use was associated with lower HbA1c."), "cohort"),
            (EvidenceRef("r2", "summary", "Metformin reduced HbA1c compared with placebo."), RCT)]
    result = assess_causal_support("causal_inference", refs)
    assert result.supported and [r.record_id for r in result.supporting] == ["r2"]
    assert result.best_level == "causal_inference"


def test_correlation_claim_can_rest_on_correlation():
    refs = [(EvidenceRef("r1", "summary", "Metformin use was associated with lower HbA1c."), "")]
    assert assess_causal_support("correlation", refs).supported


def test_empty_evidence_abstains():
    result = assess_causal_support("correlation", [])
    assert not result.supported and result.best_level is None and result.missing_evidence


def test_levels_are_exactly_five():
    assert CAUSAL_LEVELS == ("temporal_association", "correlation", "mechanism", "causal_inference",
                             "explicit_causal_assertion")
