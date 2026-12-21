import pytest

from sycophancy_search.scientific_adjudication import (
    EvidenceUnit,
    ResearchQuestionSpec,
    classify_causal_strength,
    compare_scope,
    coverage_status,
    evidence_unit_to_dict,
    validate_relation_result,
)


def unit(**overrides):
    row = {
        "evidence_id": "ev-1",
        "paper_id": "doi:10.1000/example",
        "text": "The randomized trial found that intervention A reduced outcome B.",
        "quote": "intervention A reduced outcome B",
        "page": 4,
        "section": "Results",
        "access_level": "full_text",
    }
    row.update(overrides)
    return EvidenceUnit.from_mapping(row)


def test_research_question_spec_requires_question_and_valid_intent():
    spec = ResearchQuestionSpec("q1", "Does A cause B?", intent="causal")
    assert spec.intent == "causal"
    with pytest.raises(ValueError, match="intent"):
        ResearchQuestionSpec("q2", "Does A cause B?", intent="unsupported")


def test_evidence_unit_validates_exact_quote_and_derives_source_hash():
    item = unit()
    assert len(item.source_sha256) == 64
    assert item.quote in item.text
    assert evidence_unit_to_dict(item)["evidence_id"] == "ev-1"


def test_evidence_unit_rejects_hallucinated_quote():
    with pytest.raises(ValueError, match="does not occur"):
        unit(quote="A cures B completely")


@pytest.mark.parametrize("bad_id", ["", "   "])
def test_evidence_unit_requires_identity(bad_id):
    with pytest.raises(ValueError, match="evidence_id"):
        unit(evidence_id=bad_id)


def test_evidence_unit_rejects_bad_page_and_hash():
    with pytest.raises(ValueError, match="positive integer"):
        unit(page=True)
    with pytest.raises(ValueError, match="64-character"):
        unit(source_sha256="not-a-hash")


def test_relation_result_requires_exact_source_attribution():
    item = unit()
    result = validate_relation_result({
        "relation": "supports", "evidence_ids": ["ev-1"],
        "confidence": 0.91, "rationale": "The quote directly states the outcome.",
    }, item)
    assert result["status"] == "validated_attribution_not_scientific_truth"
    assert result["paper_id"] == item.paper_id


def test_relation_result_rejects_unknown_id_or_model_altered_quote():
    item = unit()
    base = {"relation": "supports", "evidence_ids": ["ev-1"],
            "confidence": 0.9, "rationale": "Direct statement."}
    with pytest.raises(ValueError, match="exactly the supplied"):
        validate_relation_result({**base, "evidence_ids": ["invented"]}, item)
    with pytest.raises(ValueError, match="differs"):
        validate_relation_result({**base, "quote": "different quote"}, item)


@pytest.mark.parametrize("confidence", [True, -0.1, 1.1, "0.9"])
def test_relation_result_rejects_invalid_confidence(confidence):
    with pytest.raises(ValueError, match="confidence"):
        validate_relation_result({
            "relation": "supports", "evidence_ids": ["ev-1"],
            "confidence": confidence, "rationale": "reason",
        }, unit())


def test_association_never_becomes_causal():
    result = classify_causal_strength("association_correlation", study_design="cohort")
    assert result["causal_strength"] == "association"
    assert result["causal_eligible_for_directional_synthesis"] is False


def test_direct_causal_label_without_interventional_design_is_vetoed():
    result = classify_causal_strength("direct_causal", study_design="cross-sectional")
    assert result["causal_strength"] == "unclear"
    assert "interventional_label_without_design_support" in result["reasons"]


def test_hedged_or_negated_causal_claim_is_not_directionally_eligible():
    result = classify_causal_strength(
        "direct_causal", study_design="randomized controlled trial", hedging=True
    )
    assert result["causal_strength"] == "unclear"
    assert result["causal_eligible_for_directional_synthesis"] is False


def test_randomized_intervention_can_be_causally_eligible_pending_review():
    result = classify_causal_strength(
        "direct_causal", study_design="randomized controlled trial"
    )
    assert result["causal_strength"] == "direct_interventional"
    assert result["causal_eligible_for_directional_synthesis"] is True


def test_scope_mismatch_on_outcome_blocks_direct_contradiction():
    result = compare_scope(
        {"population": "adults", "outcome": "mortality"},
        {"population": "adults", "outcome": "hospitalization"},
    )
    assert result["classification"] == "not_comparable"
    assert result["direct_contradiction_permitted"] is False


def test_unknown_scope_is_not_assumed_aligned():
    result = compare_scope(
        {"population": "adults", "outcome": "mortality"},
        {"population": "unknown", "outcome": "mortality"},
    )
    assert result["classification"] == "insufficient_context"
    assert result["direct_contradiction_permitted"] is False


def test_complete_scope_is_only_a_candidate_for_contradiction():
    scope = {key: "same" for key in (
        "population", "exposure", "comparator", "outcome", "timeframe",
        "study_design", "measurement", "estimand",
    )}
    result = compare_scope(scope, scope)
    assert result["classification"] == "scope_aligned_candidate"
    assert result["direct_contradiction_permitted"] is True
    assert "necessary but not sufficient" in result["warning"]


@pytest.mark.parametrize(
    ("searched", "found", "assessed", "expected"),
    [
        (False, False, False, "not_searched"),
        (True, False, False, "not_found"),
        (True, True, False, "not_assessed"),
        (True, True, True, "assessed_found"),
    ],
)
def test_coverage_states_preserve_search_and_assessment_status(
    searched, found, assessed, expected
):
    assert coverage_status(
        searched=searched, candidates_found=found, assessed=assessed
    ) == expected
