from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sycophancy_search.disagreement_engine import StudyFinding, synthesize_study_findings


def finding(study_id, direction, *, cohort_id="cohort-1", **overrides):
    value = {
        "study_id": study_id,
        "finding": f"{study_id} reports {direction}",
        "direction": direction,
        "population": "adults",
        "intervention": "caffeine exposure",
        "comparator": "no exposure",
        "outcome": "sleep duration",
        "timeframe": "12 weeks",
        "design": "cohort",
        "measurement": "hours per night",
        "cohort_id": cohort_id,
    }
    value.update(overrides)
    return value


def test_duplicate_passages_from_one_study_are_not_counted_as_independent():
    result = synthesize_study_findings([
        finding("study-a", "positive"),
        finding("study-a", "positive", report_id="secondary-report"),
        finding("study-b", "negative", cohort_id="cohort-2"),
    ])
    assert result["study_count"] == 2
    assert result["input_record_count"] == 3
    assert result["collapsed_record_count"] == 1
    assert len(result["pairwise_comparisons"]) == 1
    assert result["pairwise_comparisons"][0]["classification"] == "direct_conflict_candidate"
    assert result["pairwise_comparisons"][0]["independence_status"] == "cohort_ids_distinct"


def test_shared_cohort_is_not_counted_as_independent_replication():
    result = synthesize_study_findings([
        finding("study-a", "positive", cohort_id="cohort-shared"),
        finding("study-b", "negative", cohort_id="cohort-shared"),
    ])
    pair = result["pairwise_comparisons"][0]
    assert pair["classification"] == "not_independent"
    assert pair["independence_status"] == "dependent_shared_cohort"


def test_unknown_cohort_identity_does_not_claim_independent_conflict():
    result = synthesize_study_findings([
        finding("study-a", "positive", cohort_id="unknown"),
        finding("study-b", "negative", cohort_id="unknown"),
    ])
    pair = result["pairwise_comparisons"][0]
    assert pair["classification"] == "independence_unverified_candidate"
    assert pair["pairwise_classification"] == "direct_conflict_candidate"
    assert pair["independence_status"] == "unknown"


def test_within_study_opposing_passages_are_retained_as_mixed_not_two_studies():
    result = synthesize_study_findings([
        finding("study-a", "positive"),
        finding("study-a", "negative"),
        finding("study-b", "positive", cohort_id="cohort-2"),
    ])
    assert result["study_count"] == 2
    study_a = next(x for x in result["studies"] if x["study_id"] == "study-a")
    assert study_a["direction"] == "mixed"
    assert any(x["classification"] == "within_study_directional_disagreement"
               for x in result["within_study_assessments"])


def test_missing_study_identity_is_rejected_and_empty_input_is_safe():
    result = synthesize_study_findings([
        {"study_id": "", "finding": "A causes B", "direction": "positive"}
    ])
    assert result["study_count"] == 0
    assert result["pairwise_comparisons"] == []
    assert result["rejected_records"][0]["reason"] == "study_id_missing"


def test_different_outcomes_are_not_reported_as_direct_conflicts():
    result = synthesize_study_findings([
        finding("study-a", "positive", cohort_id="cohort-1"),
        finding("study-b", "negative", cohort_id="cohort-2", outcome="sleep quality"),
    ])
    assert result["pairwise_comparisons"][0]["classification"] == "not_comparable"


def test_quote_validated_extraction_maps_without_inventing_missing_fields():
    from sycophancy_search.disagreement_engine import study_finding_from_extraction

    mapped = study_finding_from_extraction(
        {
            "study": {"population": "adults", "outcomes": "sleep duration",
                      "design": None, "intervention": "caffeine"},
            "claims": [{"statement": "Caffeine exposure was associated with shorter sleep.",
                        "evidence": [{"quote": "Caffeine exposure was associated with shorter sleep."}]}],
        },
        study_id="doi:10.example/paper",
        direction="positive",
        cohort_id="unknown",
    )
    assert mapped.study_id == "doi:10.example/paper"
    assert mapped.direction == "positive"
    assert mapped.population == "adults"
    assert mapped.outcome == "sleep duration"
    assert mapped.design == "unknown"
    assert mapped.cohort_id == "unknown"
    assert "Caffeine exposure was associated" in mapped.evidence_text


def test_extraction_mapping_rejects_missing_validated_claims():
    from sycophancy_search.disagreement_engine import study_finding_from_extraction
    import pytest

    with pytest.raises(ValueError, match="finding statement is required"):
        study_finding_from_extraction(
            {"study": {"population": "adults"}, "claims": []},
            study_id="paper-1", direction="unknown",
        )


def test_invalid_direction_is_rejected_instead_of_silently_classified():
    result = synthesize_study_findings([
        finding("study-a", "causal-ish", cohort_id="cohort-a"),
        finding("study-b", "positive", cohort_id="cohort-b"),
    ])
    assert result["study_count"] == 1
    assert result["rejected_records"][0]["reason"] == "invalid_direction"


def test_conflicting_cohort_ids_exclude_study_without_inflating_collapse_count():
    result = synthesize_study_findings([
        finding("study-a", "positive", cohort_id="cohort-a"),
        finding("study-a", "positive", cohort_id="cohort-b"),
        finding("study-b", "positive", cohort_id="cohort-c"),
    ])
    assert result["study_count"] == 1
    assert result["excluded_study_count"] == 1
    assert result["collapsed_record_count"] == 0
    assert result["within_study_assessments"][0]["classification"] == "conflicting_cohort_identifiers"


def test_same_study_descriptor_disagreement_is_not_hidden_by_first_record():
    result = synthesize_study_findings([
        finding("study-a", "positive", cohort_id="cohort-a", population="adults"),
        finding("study-a", "positive", cohort_id="cohort-a", population="older adults"),
        finding("study-b", "positive", cohort_id="cohort-b", population="adults"),
    ])
    study_a = next(x for x in result["studies"] if x["study_id"] == "study-a")
    assert study_a["direction"] == "positive"
    assert any(x["classification"] == "within_study_descriptor_disagreement"
               and "population" in x["dimensions"]
               for x in result["within_study_assessments"])
    pair = next(x for x in result["pairwise_comparisons"] if x["study_a"] == "study-a")
    assert pair["classification"] == "insufficient_information"
