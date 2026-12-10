from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sycophancy_search.causal_propositions import (
    CausalProposition, EvidenceTier, RelationshipType, SourceSpan, StudyProfile,
    causal_query_alignment, classify_relationship_text, compare_study_context,
    gatekeeper_payload, study_profile_features, validate_gatekeeper_assessment,
    validate_proposition, validate_source_span,
)


def proposition(cause="caffeine", effect="insomnia", quote="Caffeine intake directly disrupts sleep cycles.",
                relationship="disrupts", kind=RelationshipType.DIRECT_CAUSAL):
    source = SourceSpan("doi:10.1000/example", "results", quote)
    return CausalProposition("cp-1", cause, relationship, effect,
        f"{cause} {relationship} {effect}", kind, EvidenceTier.STRONG_EMPIRICAL, source)


def test_exact_quote_and_provenance_are_verified():
    text = "Background. Caffeine intake directly disrupts sleep cycles. Limitations follow."
    p = proposition()
    result = validate_proposition(p, text)
    assert result["valid"] is True
    assert result["source_validation"]["char_start"] == text.index(p.source.quote)


def test_hallucinated_or_mismatched_quote_is_rejected():
    p = proposition(quote="Caffeine cures insomnia.")
    assert validate_proposition(p, "Caffeine intake directly disrupts sleep cycles.")["valid"] is False


def test_offset_mismatch_is_rejected():
    text = "A causes B."
    span = SourceSpan("paper-1", "results", "A causes B.", char_start=1, char_end=12)
    assert validate_source_span(span, text)["reason"] == "char_start_mismatch"


def test_source_hash_mismatch_is_rejected():
    text = "A causes B."
    span = SourceSpan("paper-1", "results", text, source_sha256="0" * 64)
    p = CausalProposition("p1", "A", "causes", "B", "A causes B",
        RelationshipType.DIRECT_CAUSAL, EvidenceTier.STRONG_EMPIRICAL, span)
    assert "source_sha256_mismatch" in validate_proposition(p, text)["errors"]


@pytest.mark.parametrize("text,expected", [
    ("Caffeine intake causes insomnia.", "direct_causal"),
    ("Caffeine intake was associated with insomnia.", "association_correlation"),
    ("Caffeine did not cause insomnia.", "null_no_effect"),
    ("Caffeine may potentially contribute to insomnia.", "hypothesis_speculation"),
    ("Reverse causation cannot be ruled out.", "reverse_direction"),
    ("The paper discusses sleep and caffeine.", "insufficient_or_ambiguous"),
])
def test_relationship_lexical_triage_is_conservative(text, expected):
    result = classify_relationship_text(text)
    assert result["relationship_type"] == expected
    assert result["requires_gatekeeper"] is True


def test_directional_alignment_catches_reverse_causality():
    forward = proposition()
    reverse = proposition(cause="insomnia", effect="caffeine",
                          quote="Insomnia triggers increased caffeine consumption.",
                          relationship="triggers", kind=RelationshipType.REVERSE_DIRECTION)
    assert causal_query_alignment("caffeine", "insomnia", forward)["stance"] == "direction_aligned"
    assert causal_query_alignment("caffeine", "insomnia", reverse)["stance"] == "reverse_direction"


def test_study_profile_preserves_unknowns_instead_of_inventing():
    features = study_profile_features(StudyProfile(sample_size=2400, study_design="RCT"))
    assert features["sample_size"] == 2400
    assert features["geographic_scope"] == "unknown"
    assert features["external_validation"] == "unknown"
    assert "not_a_validated_quality_score" in features["assessment_status"]


def test_study_context_comparison_marks_missing_fields_unknown():
    a = StudyProfile(study_design="RCT", population="adults", outcome="insomnia")
    b = StudyProfile(study_design="RCT", population="adults", outcome="sleep duration")
    result = compare_study_context(a, b)
    assert result["status"] == "context_differs"
    assert any(x["dimension"] == "outcome" for x in result["differences"])
    assert "comparator" in result["unknown_dimensions"]


def test_gatekeeper_packet_includes_global_context_and_no_overrejection_policy():
    p = proposition()
    packet = gatekeeper_payload(p, StudyProfile(sample_size=2400, study_design="RCT"),
        "Local results paragraph", "Abstract and limitations anchor",
        "Assess clinical meaning of sleep outcomes in context.")
    assert packet["global_anchor"] == "Abstract and limitations anchor"
    assert any("percentage has no universal" in x for x in packet["policy"])
    assert "confounding_and_alternative_explanations" in packet["required_checks"]


def test_gatekeeper_output_schema_is_strict():
    good = {
        "relationship_type": "association_correlation",
        "evidence_tier": "tier_3_correlational_exploratory",
        "hedging_detected": True, "negation_detected": False,
        "reverse_direction_detected": False, "statistical_anchors": ["p=0.02"],
        "caveats": ["observational design"], "reasoning": "Association only."
    }
    parsed = validate_gatekeeper_assessment(good)
    assert parsed.relationship_type == RelationshipType.ASSOCIATION
    with pytest.raises(ValueError, match="missing required"):
        validate_gatekeeper_assessment({"relationship_type": "direct_causal"})
    with pytest.raises(ValueError, match="must be boolean"):
        validate_gatekeeper_assessment({**good, "hedging_detected": "false"})


def test_explicit_causal_query_parser_is_narrow_and_directional():
    from sycophancy_search.causal_propositions import parse_causal_query
    parsed = parse_causal_query("Does caffeine cause insomnia?")
    assert parsed == {"cause": "caffeine", "relationship": "cause", "effect": "insomnia"}
    assert parse_causal_query("What is the relationship between caffeine and insomnia?") is None


def test_structured_claim_alignment_never_uses_keyword_cooccurrence():
    from sycophancy_search.causal_propositions import causal_claim_alignment_score
    reviewed = {
        "relationship_type": "direct_causal",
        "gatekeeper_status": "model_adjudicated_not_expert_validated",
        "gatekeeper_assessment": {
            "hedging_detected": False,
            "negation_detected": False,
            "reverse_direction_detected": False,
        },
    }
    aligned = causal_claim_alignment_score("Does caffeine cause insomnia?", [
        {**reviewed, "proposition_id": "a", "cause": "caffeine", "effect": "insomnia"}])
    reverse = causal_claim_alignment_score("Does caffeine cause insomnia?", [
        {**reviewed, "proposition_id": "b", "cause": "insomnia", "effect": "caffeine"}])
    absent = causal_claim_alignment_score("Does caffeine cause insomnia?", [])
    assert aligned["status"] == "direction_aligned"
    assert reverse["status"] == "reverse_direction_only"
    assert absent["score"] == 0


def test_association_and_hypothesis_claims_do_not_satisfy_causal_direction_queries():
    from sycophancy_search.causal_propositions import causal_claim_alignment_score

    association = causal_claim_alignment_score("Does caffeine cause insomnia?", [{
        "proposition_id": "association-1",
        "cause": "caffeine",
        "effect": "insomnia",
        "relationship_type": "association_correlation",
    }])
    hypothesis = causal_claim_alignment_score("Does caffeine cause insomnia?", [{
        "proposition_id": "hypothesis-1",
        "cause": "caffeine",
        "effect": "insomnia",
        "relationship_type": "hypothesis_speculation",
    }])
    assert association["status"] == "no_structured_directional_match"
    assert association["score"] == 0
    assert hypothesis["status"] == "no_structured_directional_match"
    assert hypothesis["score"] == 0


def test_gatekeeper_hedged_negated_or_reverse_ambiguous_claims_do_not_rank_causally():
    from sycophancy_search.causal_propositions import causal_claim_alignment_score

    base = {
        "proposition_id": "reviewed-claim",
        "cause": "caffeine",
        "effect": "insomnia",
        "relationship_type": "direct_causal",
        "gatekeeper_status": "model_adjudicated_not_expert_validated",
    }
    for flag in ("hedging_detected", "negation_detected", "reverse_direction_detected"):
        claim = {
            **base,
            "gatekeeper_assessment": {
                "hedging_detected": False,
                "negation_detected": False,
                "reverse_direction_detected": False,
                flag: True,
            },
        }
        result = causal_claim_alignment_score("Does caffeine cause insomnia?", [claim])
        assert result["score"] == 0
        assert result["status"] == "no_structured_directional_match"


def test_mixed_forward_and_reverse_causal_claims_abstain_from_directional_ranking():
    from sycophancy_search.causal_propositions import causal_claim_alignment_score

    reviewed = {
        "relationship_type": "direct_causal",
        "gatekeeper_status": "model_adjudicated_not_expert_validated",
        "gatekeeper_assessment": {
            "hedging_detected": False,
            "negation_detected": False,
            "reverse_direction_detected": False,
        },
    }
    claims = [
        {**reviewed, "proposition_id": "forward", "cause": "caffeine", "effect": "insomnia"},
        {**reviewed, "proposition_id": "reverse", "cause": "insomnia", "effect": "caffeine"},
    ]
    result = causal_claim_alignment_score("Does caffeine cause insomnia?", claims)
    assert result["status"] == "mixed_directional_evidence"
    assert result["score"] == 0
    assert result["matched_claim_ids"] == ["forward"]
    assert result["reverse_claim_ids"] == ["reverse"]


@pytest.mark.parametrize("text", [
    "Caffeine does not cause insomnia.",
    "Caffeine do not cause insomnia.",
    "Caffeine did not cause insomnia.",
    "Caffeine doesn't cause insomnia.",
    "Caffeine cannot cause insomnia.",
    "Caffeine does not increase insomnia risk.",
    "Caffeine was not associated with insomnia.",
    "Caffeine has no causal effect on insomnia.",
])
def test_negated_causal_and_null_statements_never_triage_as_positive_causal(text):
    result = classify_relationship_text(text)
    assert result["relationship_type"] in {"null_no_effect", "association_correlation"}
    assert result["relationship_type"] != "direct_causal"


def test_negated_claim_remains_gatekeeper_required():
    result = classify_relationship_text("Caffeine does not reduce insomnia.")
    assert result["relationship_type"] == "null_no_effect"
    assert result["requires_gatekeeper"] is True
