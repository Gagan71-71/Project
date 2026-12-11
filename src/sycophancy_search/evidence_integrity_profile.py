"""Transparent, non-scalar evidence integrity diagnostics. Advisory only; no automatic paper exclusion."""
from __future__ import annotations
from typing import Any
import math

_DESIGN_FRAMEWORKS = {
    "randomized_trial": "RoB 2",
    "cluster_randomized_trial": "RoB 2 (cluster-randomized variant)",
    "cluster_trial": "RoB 2 (cluster-randomized variant)",
    "nonrandomized_intervention": "ROBINS-I",
    "systematic_review": "AMSTAR 2 (methodological quality) and ROBIS (risk of bias; complementary, not interchangeable)",
    "diagnostic_accuracy": "QUADAS-2",
    "prediction_model": "PROBAST",
    "qualitative": "CASP / JBI qualitative checklist",
    "case_report": "JBI case-report checklist",
}
_RISK_LEVELS = {"low", "some_concerns", "moderate", "serious", "critical", "high", "unclear", "no_information", "not_applicable"}

def _finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))

def build_evidence_integrity_profile(study: dict[str, Any]) -> dict[str, Any]:
    """Describe separate evidence dimensions; never emit a universal quality score."""
    if not isinstance(study, dict):
        return {"valid": False, "errors": ["study_record_must_be_object"]}
    errors, warnings, flags = [], [], []
    design = str(study.get("study_design") or "unknown").strip().casefold()
    framework = _DESIGN_FRAMEWORKS.get(design)
    question_type = str(study.get("question_type") or "").strip().casefold()
    if design == "cohort_study":
        if question_type == "exposure_effect":
            framework = "ROBINS-E (follow-up cohort exposure effects)"
        elif question_type == "intervention_effect":
            framework = "ROBINS-I (non-randomized intervention effects)"
        else:
            warnings.append("cohort_question_type_required_to_select_robins_i_or_robins_e")
    elif design == "case_control":
        warnings.append("case_control_robins_e_variant_not_assumed_manual_framework_selection_required")
    n_total, n_analysed, n_effective = (study.get(k) for k in
        ("sample_size_total", "sample_size_analysed", "effective_sample_size"))
    for key, value in (("sample_size_total", n_total), ("sample_size_analysed", n_analysed),
                       ("effective_sample_size", n_effective)):
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            errors.append(f"{key}_must_be_nonnegative_integer")
    if isinstance(n_total, int) and not isinstance(n_total, bool) and isinstance(n_analysed, int) and not isinstance(n_analysed, bool):
        if n_analysed > n_total: errors.append("analysed_sample_exceeds_total")
        if n_total > 0 and n_analysed < n_total: warnings.append("attrition_or_exclusions_present_review_reasons_and_missingness")
    if design in {"cluster_randomized_trial", "cluster_trial", "survey_complex_sampling"} and n_effective is None:
        warnings.append("design_effective_sample_size_not_supplied")
    events, cluster_count = study.get("events"), study.get("cluster_count")
    for key, value in (("events", events), ("cluster_count", cluster_count)):
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            errors.append(f"{key}_must_be_nonnegative_integer")
    if isinstance(events, int) and not isinstance(events, bool) and isinstance(n_analysed, int) and not isinstance(n_analysed, bool) and events > n_analysed:
        errors.append("event_count_exceeds_analysed_sample")
    sample = {"total": n_total, "analysed": n_analysed, "effective": n_effective,
              "events": events, "cluster_count": cluster_count, "used_as_quality_weight": False}

    citation = {}
    for key in ("h_index", "fwci"):
        value = study.get(key)
        if value is not None and (not _finite_number(value) or float(value) < 0):
            errors.append(f"{key}_must_be_nonnegative_finite_number")
            value = None
        citation[key] = value
    citation.update({"interpretation": "bibliometric_context_only", "used_as_quality_weight": False,
        "h_index_warning": "Author-level career citation metric; not a study- or claim-level validity measure.",
        "fwci_warning": "Field/year/document-type normalized citation attention; not internal validity. Interpret cautiously for an individual paper or small set because highly cited outliers can dominate.",
        "warning": "Citation impact and author h-index measure scholarly attention/career context, not claim-level internal validity."})

    p = study.get("p_value")
    p_info = {"value": p, "valid": True, "near_0_05_threshold": False, "used_as_quality_weight": False,
              "warning": "A single p-value cannot diagnose p-hacking or establish evidence quality."}
    if p is not None:
        if not _finite_number(p) or not 0 <= float(p) <= 1:
            p_info["valid"] = False
            errors.append("p_value_must_be_between_zero_and_one")
        else:
            p_info["near_0_05_threshold"] = .045 <= float(p) <= .05
            if p_info["near_0_05_threshold"]:
                warnings.append("p_value_near_conventional_threshold_review_analysis_plan_and_multiplicity")
                flags.append("threshold_proximity_is_not_proof_of_p_hacking")

    effect, lower, upper = (study.get(k) for k in ("effect_estimate", "confidence_interval_lower", "confidence_interval_upper"))
    effect_info = {"estimate": effect, "ci_lower": lower, "ci_upper": upper, "ci_valid": None, "used_as_quality_weight": False}
    if effect is not None and not _finite_number(effect): errors.append("effect_estimate_must_be_finite_number")
    if lower is not None or upper is not None:
        if not (_finite_number(lower) and _finite_number(upper) and float(lower) < float(upper)):
            errors.append("confidence_interval_bounds_invalid_or_incomplete")
            effect_info["ci_valid"] = False
        else:
            effect_info["ci_valid"] = True
            effect_info["ci_width"] = float(upper) - float(lower)
            if effect is not None and _finite_number(effect) and not float(lower) <= float(effect) <= float(upper):
                warnings.append("effect_estimate_outside_reported_confidence_interval_check_scale_or_extraction")
    elif effect is not None: warnings.append("effect_estimate_without_uncertainty_interval")

    retraction = study.get("retraction_status") or "unknown"
    if not isinstance(retraction, str) or retraction not in {"retracted", "not_retracted", "correction_or_expression_of_concern", "unknown"}:
        errors.append("invalid_retraction_status")
        retraction = "unknown"
    source_record_complete = (
        study.get("retraction_verified") is True
        and bool(str(study.get("retraction_source") or "").strip())
        and bool(str(study.get("retraction_checked_at") or "").strip())
        and bool(study.get("doi"))
        and str(study.get("retraction_source_doi") or "").strip().casefold()
            == str(study.get("doi") or "").strip().casefold()
    )
    if retraction in {"retracted", "correction_or_expression_of_concern"} and not source_record_complete:
        warnings.append("retraction_or_postpublication_status_requires_source_identity_timestamp_and_human_confirmation")
    if retraction == "unknown": warnings.append("postpublication_status_unknown_not_equivalent_to_not_retracted")
    # This is an input attestation, not independent verification by this module.
    source_attested = retraction == "retracted" and source_record_complete
    hard_stop = False

    risk = study.get("risk_of_bias")
    risk_info = {"framework_recommendation": framework, "provided_framework": study.get("risk_of_bias_framework"),
                 "domains": {}, "status": "not_appraised"}
    if risk is not None:
        if not isinstance(risk, dict): errors.append("risk_of_bias_must_be_domain_mapping")
        else:
            bad = []
            for domain, level in risk.items():
                if not isinstance(domain, str) or not domain.strip() or not isinstance(level, str) or level not in _RISK_LEVELS: bad.append(str(domain))
                else: risk_info["domains"][domain] = level
            if bad: errors.append("invalid_risk_of_bias_domains:" + ",".join(bad))
            elif risk:
                risk_info["status"] = "reviewer_entered_domain_judgements"
                risk_info["interpretation"] = "Preserve framework-specific domains; do not average them into a universal score."
                if not str(study.get("risk_of_bias_framework") or "").strip(): warnings.append("risk_of_bias_framework_not_recorded")
    prereg = study.get("preregistered")
    if prereg not in (None, True, False): errors.append("preregistered_must_be_boolean_or_null")
    if prereg is None: warnings.append("preregistration_status_unknown")
    if prereg is False: warnings.append("no_preregistration_reported_review_selective_reporting_risk")
    if not framework: warnings.append("study_design_unmapped_or_unknown_select_appraisal_framework_manually")
    if not study.get("doi") and not study.get("paper_id"): warnings.append("stable_source_identity_missing")

    status = ("invalid_record" if errors else
        "source_attested_retraction_requires_human_confirmation" if source_attested else
        "requires_human_appraisal" if risk_info["status"] == "not_appraised" or design == "unknown" else
        "profiled_not_scientifically_validated")
    return {"valid": not errors, "status": status, "errors": errors, "warnings": warnings, "flags": flags,
        "study_design": design, "recommended_appraisal_framework": framework, "sample_size": sample,
        "citation_metrics": citation, "p_value_diagnostics": p_info, "effect_and_precision": effect_info,
        "postpublication_status": {"status": retraction, "source_record_complete": source_record_complete,
            "source_attestation": "input_claim_not_independently_verified" if source_record_complete else "incomplete_or_unknown",
            "source": study.get("retraction_source") if source_record_complete else None,
            "checked_at": study.get("retraction_checked_at") if source_record_complete else None,
            "source_doi": study.get("retraction_source_doi") if source_record_complete else None,
            "positive_evidence_inclusion_block_candidate": source_attested, "automatic_exclusion": False},
        "risk_of_bias": risk_info, "preregistration": prereg, "universal_quality_score": None,
        "evidence_weight": None,
        "scoring_policy": "No universal scalar score. Keep design-specific risk of bias, precision, sample-size context and source status separate."}

def summarize_sample_size_distribution(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Describe corpus size imbalance without treating skew as study bias or quality."""
    values = sorted(r.get("sample_size_analysed") for r in records if isinstance(r, dict)
        and isinstance(r.get("sample_size_analysed"), int) and not isinstance(r.get("sample_size_analysed"), bool)
        and r.get("sample_size_analysed") > 0)
    if not values:
        return {"n_records_with_sample_size": 0, "status": "insufficient_data", "warning": "No positive analysed sample sizes."}
    def q(p):
        pos = (len(values)-1)*p
        lo, hi = math.floor(pos), math.ceil(pos)
        return values[lo] + (values[hi]-values[lo])*(pos-lo)
    med, q1, q3 = q(.5), q(.25), q(.75)
    ratio = values[-1]/med if med else None
    return {"n_records_with_sample_size": len(values), "minimum": values[0], "q1": q1, "median": med,
        "q3": q3, "maximum": values[-1], "max_to_median_ratio": ratio, "iqr": q3-q1,
        "interpretation": "Descriptive corpus heterogeneity only; sample-size skew is not itself evidence of bias or study quality.",
        "status": "wide_scale_imbalance_flag" if ratio is not None and ratio >= 10 else "descriptive_only",
        "used_to_reweight_studies": False}
