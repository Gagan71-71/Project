from __future__ import annotations
import random
from sycophancy_search.evidence_integrity_profile import build_evidence_integrity_profile, summarize_sample_size_distribution

def record(**updates):
    row = {"paper_id":"p1","doi":"10.1234/example","study_design":"randomized_trial",
        "sample_size_total":500,"sample_size_analysed":470,"effective_sample_size":470,
        "h_index":42,"fwci":1.4,"p_value":.021,"effect_estimate":.72,
        "confidence_interval_lower":.61,"confidence_interval_upper":.85,
        "retraction_status":"not_retracted","retraction_verified":True,
        "retraction_source":"https://example.org/status","retraction_checked_at":"2026-12-11T00:00:00Z",
        "retraction_source_doi":"10.1234/example","risk_of_bias_framework":"RoB 2",
        "risk_of_bias":{"randomization":"low","missing_data":"some_concerns"},"preregistered":True}
    row.update(updates)
    return row

def test_no_universal_score_or_weight():
    p=build_evidence_integrity_profile(record())
    assert p["valid"] and p["universal_quality_score"] is None and p["evidence_weight"] is None
    assert not p["sample_size"]["used_as_quality_weight"]
    assert not p["citation_metrics"]["used_as_quality_weight"]
    assert not p["p_value_diagnostics"]["used_as_quality_weight"]

def test_h_index_fwci_never_change_profile_status():
    a=build_evidence_integrity_profile(record(h_index=1,fwci=.1))
    b=build_evidence_integrity_profile(record(h_index=900,fwci=100))
    assert a["status"]==b["status"]

def test_bibliometric_metrics_are_explicitly_limited_to_context():
    p=build_evidence_integrity_profile(record(h_index=500,fwci=12.5))
    assert p["citation_metrics"]["used_as_quality_weight"] is False
    assert "not a study- or claim-level validity measure" in p["citation_metrics"]["h_index_warning"]
    assert "highly cited outliers can dominate" in p["citation_metrics"]["fwci_warning"]


def test_single_p_value_is_not_p_hacking_evidence():
    p=build_evidence_integrity_profile(record(p_value=.049))
    assert p["p_value_diagnostics"]["near_0_05_threshold"]
    assert "threshold_proximity_is_not_proof_of_p_hacking" in p["flags"]

def test_invalid_counts_and_interval_fail_closed():
    assert "analysed_sample_exceeds_total" in build_evidence_integrity_profile(record(sample_size_analysed=800))["errors"]
    assert "confidence_interval_bounds_invalid_or_incomplete" in build_evidence_integrity_profile(record(confidence_interval_lower=.9,confidence_interval_upper=.8))["errors"]

def test_retraction_record_is_only_an_attestation_not_external_verification():
    a=build_evidence_integrity_profile(record(retraction_status="retracted",retraction_verified=False,retraction_source=None))
    b=build_evidence_integrity_profile(record(retraction_status="retracted",retraction_verified=True,
        retraction_source="https://publisher.example/retraction",retraction_source_doi="10.1234/example",
        retraction_checked_at="2026-12-11T00:00:00Z"))
    assert not a["postpublication_status"]["source_record_complete"]
    assert b["postpublication_status"]["source_record_complete"]
    assert b["postpublication_status"]["source_attestation"]=="input_claim_not_independently_verified"
    assert b["postpublication_status"]["positive_evidence_inclusion_block_candidate"]
    assert b["postpublication_status"]["automatic_exclusion"] is False

def test_unknown_retraction_is_not_clean_status():
    p=build_evidence_integrity_profile(record(retraction_status="unknown",retraction_verified=False,retraction_source=None))
    assert "postpublication_status_unknown_not_equivalent_to_not_retracted" in p["warnings"]

def test_frameworks_are_design_specific():
    expected={"randomized_trial":"RoB 2","nonrandomized_intervention":"ROBINS-I","systematic_review":"AMSTAR 2 (methodological quality) and ROBIS (risk of bias; complementary, not interchangeable)","diagnostic_accuracy":"QUADAS-2","prediction_model":"PROBAST","qualitative":"CASP / JBI qualitative checklist","case_report":"JBI case-report checklist"}
    for design, framework in expected.items():
        assert build_evidence_integrity_profile(record(study_design=design))["recommended_appraisal_framework"]==framework

def test_cohort_appraisal_requires_question_type():
    unknown = build_evidence_integrity_profile(record(study_design="cohort_study"))
    exposure = build_evidence_integrity_profile(record(study_design="cohort_study", question_type="exposure_effect"))
    intervention = build_evidence_integrity_profile(record(study_design="cohort_study", question_type="intervention_effect"))
    assert unknown["recommended_appraisal_framework"] is None
    assert "cohort_question_type_required_to_select_robins_i_or_robins_e" in unknown["warnings"]
    assert exposure["recommended_appraisal_framework"] == "ROBINS-E (follow-up cohort exposure effects)"
    assert intervention["recommended_appraisal_framework"] == "ROBINS-I (non-randomized intervention effects)"


def test_case_control_does_not_auto_select_robins_e_follow_up_tool():
    profile = build_evidence_integrity_profile(record(study_design="case_control", question_type="exposure_effect"))
    assert profile["recommended_appraisal_framework"] is None
    assert "case_control_robins_e_variant_not_assumed_manual_framework_selection_required" in profile["warnings"]


def test_domain_risk_judgements_are_not_averaged():
    p=build_evidence_integrity_profile(record(risk_of_bias={"confounding":"serious","missing_data":"low"}))
    assert p["risk_of_bias"]["domains"]=={"confounding":"serious","missing_data":"low"}
    assert "overall_score" not in p["risk_of_bias"]

def test_retraction_source_doi_mismatch_does_not_create_attestation():
    p=build_evidence_integrity_profile(record(retraction_status="retracted",retraction_verified=True,
        retraction_source="https://publisher.example/retraction",retraction_source_doi="10.9999/wrong"))
    assert not p["postpublication_status"]["source_record_complete"]

def test_unhashable_risk_level_is_rejected_without_exception():
    p=build_evidence_integrity_profile(record(risk_of_bias={"domain": ["low"]}))
    assert "invalid_risk_of_bias_domains:domain" in p["errors"]

def test_cluster_design_requires_effective_sample_context():
    p=build_evidence_integrity_profile(record(study_design="cluster_randomized_trial",effective_sample_size=None))
    assert "design_effective_sample_size_not_supplied" in p["warnings"]

def test_sample_distribution_is_descriptive():
    p=summarize_sample_size_distribution([{"sample_size_analysed":x} for x in [10,20,30,40,10000]])
    assert p["median"]==30 and p["max_to_median_ratio"]>10 and not p["used_to_reweight_studies"]
    assert summarize_sample_size_distribution([])["status"]=="insufficient_data"

def test_100_synthetic_adversarial_records_keep_no_score_invariant():
    rng=random.Random(20261211)
    designs=["randomized_trial","nonrandomized_intervention","systematic_review","diagnostic_accuracy","prediction_model","qualitative","unknown"]
    for i in range(100):
        total=rng.randint(20,5000)
        p=build_evidence_integrity_profile(record(paper_id=f"syn-{i}",study_design=designs[i%len(designs)],
            sample_size_total=total,sample_size_analysed=rng.randint(1,total),h_index=rng.randint(0,1000),
            fwci=rng.random()*50,p_value=rng.choice([.001,.02,.049,.05,.051,.5,None]),
            retraction_status=rng.choice(["unknown","not_retracted","correction_or_expression_of_concern"]),
            retraction_verified=False,retraction_source=None))
        assert p["valid"] and p["evidence_weight"] is None and p["universal_quality_score"] is None
        assert not p["sample_size"]["used_as_quality_weight"]
        assert not p["citation_metrics"]["used_as_quality_weight"]
        assert not p["p_value_diagnostics"]["used_as_quality_weight"]

def test_event_and_cluster_counts_are_validated_separately():
    valid = build_evidence_integrity_profile(record(events=35, cluster_count=12))
    assert valid["valid"] is True
    assert valid["sample_size"]["events"] == 35
    assert valid["sample_size"]["cluster_count"] == 12
    invalid = build_evidence_integrity_profile(record(events=900))
    assert "event_count_exceeds_analysed_sample" in invalid["errors"]


def test_malformed_values_are_rejected():
    cases=[({"sample_size_total":True},"sample_size_total_must_be_nonnegative_integer"),
        ({"h_index":float("nan")},"h_index_must_be_nonnegative_finite_number"),
        ({"p_value":1.2},"p_value_must_be_between_zero_and_one"),
        ({"preregistered":"yes"},"preregistered_must_be_boolean_or_null"),
        ({"risk_of_bias":{"domain":"excellent"}},"invalid_risk_of_bias_domains:domain")]
    for updates, error in cases:
        assert error in build_evidence_integrity_profile(record(**updates))["errors"]
