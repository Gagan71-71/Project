from __future__ import annotations

import copy

import pytest

from sycophancy_search.scientific_assurance import (
    adjudicate_reviewer_labels,
    align_study_contexts,
    assess_causal_claim_policy,
    assign_doi_heldout_splits,
    build_reproducibility_manifest,
    evaluate_adjudicated_cases,
    validate_claim_provenance,
    verify_reproducibility_manifest,
    validate_study_appraisal,
    validate_doi_split_leakage,
)


def source():
    text = "A randomized trial found that intervention X reduced outcome Y by 12%."
    return {"evidence_id": "page-4", "doi": "10.1000/a", "text": text, "source_sha256": "a" * 64,
            "document_sha256": "a" * 64, "page": 4, "section": "results"}


def claim(**updates):
    row = {
        "proposition_id": "claim-1", "relationship_type": "direct_causal",
        "gatekeeper_status": "model_adjudicated_not_expert_validated",
        "gatekeeper_assessment": {"hedging_detected": False, "negation_detected": False,
                                  "reverse_direction_detected": False},
        "evidence_id": "page-4", "doi": "10.1000/a",
        "exact_quote": "A randomized trial found that intervention X reduced outcome Y by 12%.",
        "source_sha256": "a" * 64, "page": 4, "section": "results",
        "char_start": 0, "char_end": len("A randomized trial found that intervention X reduced outcome Y by 12%."),
    }
    row.update(updates)
    return row


def test_reproducibility_manifest_is_content_addressed_and_order_independent():
    papers = [{"doi": "10.1000/b", "title": "B"}, {"doi": "10.1000/a", "title": "A"}]
    first = build_reproducibility_manifest(
        research_question="Does X affect Y?", papers=papers,
        evidence_rows=[{"evidence_id": "p2", "text": "two"}, {"evidence_id": "p1", "text": "one"}],
        model={"provider": "local", "model": "test", "api_key": "never-include"},
        prompts={"extract": "prompt v1"}, parameters={"top_k": 8}, code_revision="abc",
    )
    second = build_reproducibility_manifest(
        research_question="Does X affect Y?", papers=list(reversed(papers)),
        evidence_rows=[{"evidence_id": "p1", "text": "one"}, {"evidence_id": "p2", "text": "two"}],
        model={"provider": "local", "model": "test", "api_key": "different-secret"},
        prompts={"extract": "prompt v1"}, parameters={"top_k": 8}, code_revision="abc",
    )
    assert first["manifest_sha256"] == second["manifest_sha256"]
    assert "api_key" not in str(first)
    assert verify_reproducibility_manifest(first)["valid"]


def test_manifest_tampering_is_detected():
    manifest = build_reproducibility_manifest(research_question="Q", papers=[{"doi": "10.1/a"}])
    manifest["parameters"]["top_k"] = 999
    assert verify_reproducibility_manifest(manifest)["valid"] is False


def test_manifest_requires_research_question_and_rejects_nonfinite_metadata():
    with pytest.raises(ValueError):
        build_reproducibility_manifest(research_question=" ", papers=[])
    with pytest.raises(ValueError):
        build_reproducibility_manifest(research_question="Q", papers=[], parameters={"x": float("nan")})


def test_provenance_requires_known_id_exact_quote_hash_and_locator():
    row = validate_claim_provenance(claim(), {"page-4": source()}, full_text_available=True)
    assert row["valid"] is True
    assert row["full_text_available"] is True
    assert row["full_text_reviewed"] is False
    assert validate_claim_provenance(claim(evidence_id="missing"), {"page-4": source()},
                                     full_text_available=True)["reason"] == "unknown_evidence_id"
    assert validate_claim_provenance(claim(exact_quote="fabricated"), {"page-4": source()},
                                     full_text_available=True)["reason"] == "exact_quote_not_found"
    assert validate_claim_provenance(claim(source_sha256="b"*64), {"page-4": source()},
                                     full_text_available=True)["reason"] == "source_hash_mismatch"
    assert validate_claim_provenance(claim(page=9), {"page-4": source()},
                                     full_text_available=True)["reason"] == "page_locator_mismatch"
    assert validate_claim_provenance(claim(doi="10.1000/b"), {"page-4": source()},
                                     full_text_available=True)["reason"] == "source_doi_mismatch"
    assert validate_claim_provenance(claim(doi=None), {"page-4": source()},
                                     full_text_available=True)["reason"] == "claim_doi_missing"
    assert validate_claim_provenance(claim(), {"page-4": {**source(), "doi": None}},
                                     full_text_available=True)["reason"] == "source_doi_missing"
    assert validate_claim_provenance(claim(source_sha256=None), {"page-4": source()},
                                     full_text_available=True)["reason"] == "claim_source_hash_missing_or_malformed"
    assert validate_claim_provenance(claim(char_start=None, char_end=None), {"page-4": source()},
                                     full_text_available=True)["reason"] == "character_offsets_missing_or_invalid"
    assert validate_claim_provenance(claim(section="methods"), {"page-4": source()},
                                     full_text_available=True)["reason"] == "section_locator_mismatch"
    assert validate_claim_provenance(claim(page=None), {"page-4": source()},
                                     full_text_available=True)["reason"] == "claim_page_missing_or_invalid"



def test_pdf_provenance_requires_exact_page_section_and_offsets():
    record = source()
    assert validate_claim_provenance(claim(), {"page-4": record}, full_text_available=True)["valid"] is True
    assert validate_claim_provenance(claim(char_start=1, char_end=2), {"page-4": record},
                                     full_text_available=True)["reason"] == "character_span_mismatch"
    assert validate_claim_provenance(claim(), {"page-4": {**record, "section": "unknown"}},
                                     full_text_available=True)["reason"] == "section_locator_missing"


def test_abstract_only_provenance_never_claims_full_text_or_limitations_review():
    abstract = {"evidence_id": "page-4", **source(), "section": "abstract"}
    result = validate_claim_provenance(claim(), {"page-4": abstract},
                                       full_text_available=False, analysis_scope="abstract_only")
    assert result["valid"] is True
    assert result["full_text_reviewed"] is False
    assert result["limitations_reviewed"] is False
    assert "Abstract-only" in result["scope_warning"]


@pytest.mark.parametrize(("updates", "expected"), [
    ({"relationship_type": "association_correlation"}, "association"),
    ({"relationship_type": "null_no_effect"}, "null_finding"),
    ({"relationship_type": "hypothesis_speculation"}, "hypothesis"),
    ({"relationship_type": "reverse_direction"}, "reverse_direction"),
    ({"gatekeeper_status": "pending_or_failed"}, "pending_review"),
    ({"gatekeeper_assessment": {"hedging_detected": True, "negation_detected": False, "reverse_direction_detected": False}}, "hedged"),
    ({"gatekeeper_assessment": {"hedging_detected": False, "negation_detected": True, "reverse_direction_detected": False}}, "negated"),
])
def test_causal_policy_abstains_for_noncausal_or_qualified_claims(updates, expected):
    p = validate_claim_provenance(claim(), {"page-4": source()}, full_text_available=True)
    decision = assess_causal_claim_policy(claim(**updates), p)
    assert decision["decision"] == "abstain"
    assert decision["status"] == expected
    assert decision["scientific_verdict"] is None


def test_causal_policy_only_marks_claim_eligible_for_human_review():
    p = validate_claim_provenance(claim(), {"page-4": source()}, full_text_available=True)
    result = assess_causal_claim_policy(claim(), p)
    assert result["decision"] == "eligible_for_human_scientific_review"
    assert result["scientific_verdict"] is None
    assert result["gatekeeper_role"] == "contextual_model_review_not_independent_expert_validation"


def test_abstract_only_causal_claim_is_not_promoted_to_human_scientific_review():
    p = validate_claim_provenance(claim(), {"page-4": {**source(), "section": "abstract"}},
                                  full_text_available=False, analysis_scope="abstract_only")
    result = assess_causal_claim_policy(claim(), p)
    assert result["status"] == "abstract_only_scope"
    assert result["decision"] == "abstain"


def test_appraisal_is_domain_specific_and_requires_evidence_and_rationale():
    valid = validate_study_appraisal({
        "reviewer_id": "reviewer-a", "framework": "ROBINS-I",
        "domains": {
            "confounding": {"risk": "serious", "rationale": "Important baseline imbalance.",
                            "evidence_ids": ["page-3"]},
            "missing_data": {"risk": "no_information", "rationale": "", "evidence_ids": []},
        },
    })
    assert valid["valid"] is True
    assert valid["overall_score"] is None
    invalid = validate_study_appraisal({
        "reviewer_id": "reviewer-a", "framework": "ROBINS-I",
        "domains": {"confounding": {"risk": "serious", "rationale": "", "evidence_ids": []}},
    })
    assert invalid["valid"] is False


def test_appraisal_rejects_unknown_domains_and_invalid_risk():
    result = validate_study_appraisal({
        "reviewer_id": "r", "framework": "custom",
        "domains": {"magic_quality": {"risk": "excellent", "rationale": "x", "evidence_ids": ["p1"]}},
    })
    assert result["valid"] is False
    assert any(x.startswith("unsupported_domain") for x in result["errors"])


def test_alignment_requires_estimand_fields_and_cohort_independence_is_not_assumed():
    a = {"estimand": "ATE", "population": "adults", "exposure": "X", "comparator": "usual care",
         "outcome": "Y", "outcome_measurement": "scale A", "timeframe": "12 weeks",
         "analysis_method": "ITT", "cohort_id": "c1"}
    b = dict(a, cohort_id="unknown")
    result = align_study_contexts(a, b)
    assert result["status"] == "estimand_aligned_candidate"
    assert result["independence_status"] == "independence_unverified"
    assert align_study_contexts(a, dict(b, outcome="Z"))["status"] == "context_divergent_not_directly_comparable"
    assert align_study_contexts(a, dict(a))["status"] == "dependent_cohort_not_independent_replication"


def test_doi_split_is_grouped_deterministic_and_audited_for_leakage():
    records = [{"doi": "https://doi.org/10.1000/a"}, {"doi": "doi:10.1000/a"},
               {"doi": "10.1000/b"}, {"doi": "10.1000/c"}, {"doi": "10.1000/d"}]
    first = assign_doi_heldout_splits(records, salt="fixed")
    second = assign_doi_heldout_splits(list(reversed(records)), salt="fixed")
    assert first["assignments"] == second["assignments"]
    assert first["assignments"]["10.1000/a"] in {"train", "development", "test"}
    assert first["leakage_audit"]["valid"] is True
    assert len(first["records_by_split"]["train"]) + len(first["records_by_split"]["development"]) + len(first["records_by_split"]["test"]) == 5


def test_doi_split_rejects_missing_doi_and_invalid_fractions():
    result = assign_doi_heldout_splits([{"title": "No DOI"}])
    assert result["rejected_records"][0]["reason"] == "doi_required_for_heldout_split"
    invalid = assign_doi_heldout_splits([{"doi": "not-a-doi"}])
    assert invalid["rejected_records"][0]["reason"] == "invalid_doi_format"
    with pytest.raises(ValueError):
        assign_doi_heldout_splits([], train=0.9, development=0.2)


def test_split_leakage_audit_flags_cross_split_doi():
    result = validate_doi_split_leakage({"assignments": {"10.1000/a": "train", "10.1000/A": "test"}})
    assert result["valid"] is False
    assert result["overlapping_dois"] == ["10.1000/a"]


def test_benchmark_metrics_only_use_adjudicated_labels_and_report_false_causal_upgrades():
    cases = [
        {"adjudication_status": "adjudicated", "gold_label": "association",
         "predicted_label": "direct_causal", "dataset_type": "real_adjudicated",
         "evidence_valid": True, "exact_quote_valid": True, "confidence": 0.8,
         "doi": "10.1000/a", "reviewer_count": 2, "reviewer_qualification_recorded": True,
         "reviewer_independence_attested": True, "conflict_of_interest_declared": True},
        {"adjudication_status": "adjudicated", "gold_label": "direct_causal",
         "predicted_label": "direct_causal", "dataset_type": "real_adjudicated",
         "evidence_valid": True, "exact_quote_valid": True, "confidence": 0.9,
         "doi": "10.1000/b", "reviewer_count": 2, "reviewer_qualification_recorded": True,
         "reviewer_independence_attested": True, "conflict_of_interest_declared": True},
        {"adjudication_status": "pending", "gold_label": "association",
         "predicted_label": "association"},
    ]
    result = evaluate_adjudicated_cases(cases)
    assert result["case_count"] == 2
    assert result["false_causal_upgrade_count"] == 1
    assert result["false_causal_upgrade_rate"] == 1.0
    assert result["noncausal_gold_case_count"] == 1
    assert result["macro_f1"] < 1
    assert result["calibration"]["case_count"] == 2
    assert result["dataset_type"] == "real_adjudicated"
    assert result["evaluation_scope"] == "adjudicated_pilot_not_heldout"
    assert result["scientific_acceptance_eligible"] is False


def test_benchmark_refuses_to_claim_accuracy_without_adjudicated_labels():
    result = evaluate_adjudicated_cases([{"gold_label": "causal", "predicted_label": "causal",
                                          "adjudication_status": "pending"}])
    assert result["status"] == "no_adjudicated_cases"
    assert result["metrics"] == {}


def test_reviewer_adjudication_requires_two_independent_reviewers_and_surfaces_disagreement():
    reviews = [
        {"case_id": "1", "reviewer_id": "A", "label": "association", "qualified_expert": True, "independence_attested": True, "conflict_of_interest_declared": True},
        {"case_id": "1", "reviewer_id": "B", "label": "association", "qualified_expert": True, "independence_attested": True, "conflict_of_interest_declared": True},
        {"case_id": "2", "reviewer_id": "A", "label": "direct_causal", "qualified_expert": True, "independence_attested": True, "conflict_of_interest_declared": True},
        {"case_id": "2", "reviewer_id": "B", "label": "association", "qualified_expert": True, "independence_attested": True, "conflict_of_interest_declared": True},
        {"case_id": "3", "reviewer_id": "A", "label": "null", "qualified_expert": True, "independence_attested": True, "conflict_of_interest_declared": True},
    ]
    result = adjudicate_reviewer_labels(reviews, adjudications={"2": {"label": "association", "reviewer_id": "C", "qualified_expert": True, "independence_attested": True, "conflict_of_interest_declared": True}})
    assert len(result["adjudicated"]) == 2
    assert result["adjudicated"][1]["adjudication_status"] == "adjudicated_by_third_reviewer"
    assert result["unresolved"][0]["reason"] == "fewer_than_two_independent_reviewers"
    assert result["reviewer_agreement"]["paired_case_count"] == 2
    assert result["reviewer_agreement"]["cohen_kappa"] is not None
    assert result["reviewer_agreement"]["observed_agreement"] == 0.5


def test_same_reviewer_cannot_submit_conflicting_labels():
    with pytest.raises(ValueError):
        adjudicate_reviewer_labels([
            {"case_id": "1", "reviewer_id": "A", "label": "causal"},
            {"case_id": "1", "reviewer_id": "A", "label": "association"},
        ])

 
def test_heldout_benchmark_requires_all_real_cases_in_frozen_test_dois():
    quote = "A randomized trial found that intervention X reduced outcome Y by 12%."
    evidence = [
        {"evidence_id": "E1", "doi": "10.1000/a", "text": quote, "source_sha256": "a" * 64, "page": 4, "section": "results"},
        {"evidence_id": "E2", "doi": "10.1000/b", "text": quote, "source_sha256": "b" * 64, "page": 4, "section": "results"},
    ]
    cases = [
        {"case_id": "C1", "adjudication_status": "adjudicated", "gold_label": "association",
         "predicted_label": "association", "dataset_type": "real_adjudicated",
         "doi": "10.1000/a", "reviewer_count": 2, "reviewer_qualification_recorded": True,
         "reviewer_independence_attested": True, "conflict_of_interest_declared": True,
         "evidence_id": "E1", "exact_quote": quote, "source_sha256": "a" * 64, "page": 4,
         "section": "results", "char_start": 0, "char_end": len(quote),
         "full_text_available": True, "confidence": 0.8},
        {"case_id": "C2", "adjudication_status": "adjudicated", "gold_label": "direct_causal",
         "predicted_label": "direct_causal", "dataset_type": "real_adjudicated",
         "doi": "10.1000/b", "reviewer_count": 2, "reviewer_qualification_recorded": True,
         "reviewer_independence_attested": True, "conflict_of_interest_declared": True,
         "evidence_id": "E2", "exact_quote": quote, "source_sha256": "b" * 64, "page": 4,
         "section": "results", "char_start": 0, "char_end": len(quote),
         "full_text_available": True, "confidence": 0.9},
    ]
    split = {"assignments": {"10.1000/a": "test", "10.1000/b": "test"}}
    reviewer_record = {
        "adjudicated": [
            {"case_id": "C1", "reviewer_count": 2, "reviewer_qualification_recorded": True,
             "reviewer_independence_attested": True, "conflict_of_interest_declared": True},
            {"case_id": "C2", "reviewer_count": 2, "reviewer_qualification_recorded": True,
             "reviewer_independence_attested": True, "conflict_of_interest_declared": True},
        ],
        "reviewer_agreement": {"paired_case_count": 2, "observed_agreement": 1.0, "cohen_kappa": 1.0},
    }
    result = evaluate_adjudicated_cases(
        cases, split_manifest=split, reviewer_adjudication=reviewer_record, evidence_records=evidence
    )
    assert result["heldout_test_validation"]["valid"] is True
    assert result["evaluation_scope"] == "doi_heldout_test"
    assert result["grounding_complete"] is True
    assert result["calibration_complete"] is True
    assert result["reviewer_agreement_reported"] is True
    assert result["scientific_acceptance_eligible"] is True


def test_heldout_benchmark_rejects_train_doi_or_missing_independent_reviewers():
    cases = [{
        "adjudication_status": "adjudicated", "gold_label": "association",
        "predicted_label": "association", "dataset_type": "real_adjudicated",
        "doi": "10.1000/a", "reviewer_count": 1,
    }]
    result = evaluate_adjudicated_cases(
        cases, split_manifest={"assignments": {"10.1000/a": "train"}}
    )
    assert result["evaluation_scope"] == "adjudicated_pilot_not_heldout"
    assert result["scientific_acceptance_eligible"] is False


def test_batch_causal_assurance_preserves_human_review_boundary():
    from sycophancy_search.scientific_assurance import assess_causal_claims
    claims = [claim(), claim(proposition_id="association", relationship_type="association_correlation")]
    result = assess_causal_claims(claims, [source()], full_text_available=True)
    assert result["eligible_for_human_review"] == 1
    assert result["abstained"] == 1
    assert result["scientific_verdict"] is None
    assert result["claims"][0]["policy"]["gatekeeper_role"] == "contextual_model_review_not_independent_expert_validation"


def test_model_gatekeeper_status_without_required_flags_cannot_be_eligible():
    provenance = validate_claim_provenance(claim(), {"page-4": source()}, full_text_available=True)
    result = assess_causal_claim_policy(
        claim(gatekeeper_assessment={}), provenance
    )
    assert result["decision"] == "abstain"
    assert result["status"] == "pending_review"



def test_third_reviewer_adjudicated_cases_are_included_in_scientific_metrics():
    evidence = source()
    case = claim(
        case_id="case-third-review",
        adjudication_status="adjudicated_by_third_reviewer",
        gold_label="direct_causal",
        predicted_label="direct_causal",
        dataset_type="real_adjudicated",
        confidence=0.9,
        full_text_available=True,
        analysis_scope="full_text",
    )
    reviewer_adjudication = {
        "adjudicated": [{
            "case_id": "case-third-review",
            "reviewer_count": 3,
            "reviewer_qualification_recorded": True,
            "reviewer_independence_attested": True,
            "conflict_of_interest_declared": True,
        }],
        "reviewer_agreement": {
            "paired_case_count": 1,
            "observed_agreement": 0.5,
            "cohen_kappa": 0.0,
        },
    }
    result = evaluate_adjudicated_cases(
        [case],
        split_manifest={"assignments": {"10.1000/a": "test"}},
        reviewer_adjudication=reviewer_adjudication,
        evidence_records=[evidence],
    )
    assert result["case_count"] == 1
    assert result["dataset_type"] == "real_adjudicated"
    assert result["scientific_acceptance_eligible"] is True


def test_character_span_past_end_of_source_is_rejected():
    # Regression: source_text[start:end] clamps end, so a span running past the
    # source used to validate whenever the quote ended the source text.
    from sycophancy_search.scientific_assurance import validate_claim_provenance
    quote = "Intervention X reduced outcome Y."
    source = {"e1": {"evidence_id": "e1", "doi": "10.1000/1", "text": "Results. " + quote,
                     "source_sha256": "b" * 64, "page": 2, "section": "results"}}
    claim = {"evidence_id": "e1", "doi": "10.1000/1", "exact_quote": quote, "source_sha256": "b" * 64,
             "page": 2, "section": "results", "char_start": 9, "char_end": 9 + len(quote)}
    assert validate_claim_provenance(claim, source, full_text_available=True)["valid"] is True
    for bad_end in (9 + len(quote) + 1, 9 + len(quote) + 500):
        result = validate_claim_provenance({**claim, "char_end": bad_end}, source, full_text_available=True)
        assert result == {"valid": False, "reason": "character_span_mismatch", "evidence_id": "e1"}
