"""Conservative cross-paper comparison. This module diagnoses comparability before conflict.
It is a deterministic triage layer, not a substitute for full-text scientific adjudication.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Any

DIMENSIONS = ("population", "intervention", "comparator", "outcome", "timeframe", "design", "measurement")

@dataclass
class StudyFinding:
    study_id: str
    finding: str
    direction: str = "unknown"  # positive, negative, null, mixed, unknown
    effect_magnitude: str = "unknown"  # small, moderate, large, unknown
    population: str = "unknown"
    intervention: str = "unknown"
    comparator: str = "unknown"
    outcome: str = "unknown"
    timeframe: str = "unknown"
    design: str = "unknown"
    measurement: str = "unknown"
    source: str = ""
    evidence_text: str = ""
    cohort_id: str = "unknown"  # shared cohort identifier; unknown is never assumed independent
    report_id: str = ""  # publication/report identity, distinct from underlying study_id

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "StudyFinding":
        if not isinstance(value, dict):
            raise ValueError("study finding must be a dictionary")
        allowed = cls.__dataclass_fields__.keys()
        clean = {k: value[k] for k in allowed if k in value}
        clean["study_id"] = str(clean.get("study_id") or "unknown").strip()
        clean["finding"] = str(clean.get("finding") or "").strip()
        for field in ("direction", "effect_magnitude", *DIMENSIONS, "cohort_id"):
            if field in clean:
                clean[field] = str(clean[field] or "unknown").strip()
        clean["direction"] = clean.get("direction", "unknown").casefold()
        clean["cohort_id"] = clean.get("cohort_id", "unknown") or "unknown"
        return cls(**clean)


def compare_findings(a: StudyFinding | dict[str, Any], b: StudyFinding | dict[str, Any]) -> dict[str, Any]:
    a = a if isinstance(a, StudyFinding) else StudyFinding.from_dict(a)
    b = b if isinstance(b, StudyFinding) else StudyFinding.from_dict(b)
    if not a.finding.strip() or not b.finding.strip():
        return {"classification":"insufficient_information", "reason":"One or both findings are missing.", "comparability":0.0, "differences":[], "limitations":["finding_text_missing"]}
    differences=[]; unknown=[]
    for field in DIMENSIONS:
        av,bv=getattr(a,field),getattr(b,field)
        if av in (None,"","unknown") or bv in (None,"","unknown"):
            unknown.append(field)
        elif str(av).strip().casefold()!=str(bv).strip().casefold():
            differences.append({"dimension":field,"study_a":av,"study_b":bv})
    known=sum(1 for f in DIMENSIONS if getattr(a,f) not in (None,"","unknown") and getattr(b,f) not in (None,"","unknown"))
    comparability=round(known/len(DIMENSIONS),3)
    limitations=[]
    if unknown: limitations.append("missing_context:"+",".join(unknown))
    if differences:
        critical={x["dimension"] for x in differences}
        if "outcome" in critical or "measurement" in critical:
            label="not_comparable"
            reason="The studies operationalise different outcomes or measurements; a direct contradiction is not established."
        else:
            label="contextual_divergence"
            reason="Study context differs; the results should not be treated as a direct contradiction without a justified transportability analysis."
        return {"classification":label,"reason":reason,"comparability":comparability,"differences":differences,"limitations":limitations}
    if unknown:
        return {"classification":"insufficient_information","reason":"Key study-context fields are missing; direct contradiction cannot be established safely.","comparability":comparability,"differences":[],"limitations":limitations}
    directions={a.direction,b.direction}
    if "unknown" in directions:
        return {"classification":"insufficient_information","reason":"At least one finding has no interpretable result direction.","comparability":comparability,"differences":[],"limitations":["direction_unknown"]}
    if a.direction==b.direction and a.direction in {"positive","negative"}:
        if a.effect_magnitude!=b.effect_magnitude and "unknown" not in {a.effect_magnitude,b.effect_magnitude}:
            return {"classification":"same_direction_effect_size_difference","reason":"Both findings point in the same direction but report different effect magnitudes.","comparability":comparability,"differences":[{"dimension":"effect_magnitude","study_a":a.effect_magnitude,"study_b":b.effect_magnitude}],"limitations":[]}
        return {"classification":"convergent_findings","reason":"The comparable findings point in the same direction.","comparability":comparability,"differences":[],"limitations":[]}
    if directions=={"positive","negative"}:
        return {"classification":"direct_conflict_candidate","reason":"Opposite directions under matching recorded study contexts. Full-text and statistical review is still required before declaring a scientific contradiction.","comparability":comparability,"differences":[],"limitations":["directional_conflict_requires_effect_and_uncertainty_review"]}
    if "null" in directions and ("positive" in directions or "negative" in directions):
        return {"classification":"mixed_or_null_vs_effect","reason":"One study reports a null result while another reports an effect. Check confidence intervals, power, equivalence bounds and effect estimates before calling this a contradiction.","comparability":comparability,"differences":[],"limitations":["statistical_significance_is_not_effect_absence"]}
    return {"classification":"mixed_or_ambiguous","reason":"The result directions are mixed or cannot be safely reduced to a binary conflict.","comparability":comparability,"differences":[],"limitations":["requires_full_text_adjudication"]}


def classify_effect_pair(original_effect: float, original_ci: list[float],
                         replication_effect: float, replication_ci: list[float]) -> dict[str, Any]:
    """Conservative CI-based triage for normalized effect directions.

    Positive replication effects are assumed to be coded in the original finding's
    direction. This function does not perform a formal test of difference between
    estimates and must not be interpreted as a meta-analysis.
    """
    if len(original_ci) != 2 or len(replication_ci) != 2:
        return {"classification":"insufficient_statistical_information","reason":"Both confidence intervals must contain lower and upper bounds."}
    ol, ou = map(float, original_ci); rl, ru = map(float, replication_ci)
    if ol > ou or rl > ru:
        return {"classification":"insufficient_statistical_information","reason":"Confidence interval bounds are reversed."}
    if ol <= 0 <= ou:
        return {"classification":"original_direction_uncertain","reason":"The original confidence interval includes zero; direction is not established by this interval."}
    if rl <= 0 <= ru:
        return {"classification":"replication_uncertain_or_null","reason":"The replication confidence interval includes zero. This is not proof of no effect."}
    original_sign = 1 if original_effect > 0 else -1 if original_effect < 0 else 0
    replication_sign = 1 if replication_effect > 0 else -1 if replication_effect < 0 else 0
    if original_sign == 0 or replication_sign == 0:
        return {"classification":"insufficient_statistical_information","reason":"A point estimate of zero does not establish direction."}
    if original_sign == replication_sign:
        return {"classification":"same_direction_signal","reason":"The replication interval excludes zero in the same normalized direction as the original."}
    return {"classification":"opposite_direction_signal","reason":"The replication interval excludes zero in the direction opposite the original."}


def compare_independent_effects(
    estimate_a: float, ci_a_95: list[float],
    estimate_b: float, ci_b_95: list[float],
    *, independent: bool = True, same_metric: bool = True,
    confidence_level: float = 0.95,
) -> dict[str, Any]:
    """Approximate difference test for two independent estimates on the same metric.

    Standard errors are recovered from two-sided normal 95% CIs. The result is
    deliberately unavailable for dependent estimates or mismatched metrics. This
    is not suitable for overlapping samples, paired designs, multi-arm dependence,
    transformed effect metrics, or heterogeneity-aware meta-analysis.
    """
    import math
    if not independent:
        return {"status": "not_estimable", "reason": "The estimates are not independent; covariance is required."}
    if not same_metric:
        return {"status": "not_estimable", "reason": "The estimates use different effect metrics or scales."}
    if confidence_level != 0.95:
        return {"status": "not_estimable", "reason": "Only two-sided 95% normal confidence intervals are currently supported."}
    try:
        ea, eb = float(estimate_a), float(estimate_b)
        alo, ahi = map(float, ci_a_95)
        blo, bhi = map(float, ci_b_95)
    except (TypeError, ValueError):
        return {"status": "not_estimable", "reason": "Estimates and CI bounds must be numeric."}
    values = (ea, eb, alo, ahi, blo, bhi)
    if not all(math.isfinite(x) for x in values):
        return {"status": "not_estimable", "reason": "Non-finite estimate or confidence bound."}
    if len(ci_a_95) != 2 or len(ci_b_95) != 2 or alo >= ahi or blo >= bhi:
        return {"status": "not_estimable", "reason": "Each confidence interval must have ordered lower and upper bounds."}
    if not (alo <= ea <= ahi and blo <= eb <= bhi):
        return {"status": "not_estimable", "reason": "A point estimate falls outside its supplied confidence interval."}
    zcrit = 1.959963984540054
    se_a = (ahi - alo) / (2 * zcrit)
    se_b = (bhi - blo) / (2 * zcrit)
    se_diff = math.sqrt(se_a * se_a + se_b * se_b)
    if se_diff <= 0:
        return {"status": "not_estimable", "reason": "Derived standard error is zero."}
    difference = ea - eb
    z = difference / se_diff
    p = math.erfc(abs(z) / math.sqrt(2))
    lo, hi = difference - zcrit * se_diff, difference + zcrit * se_diff
    return {
        "status": "estimated", "method": "two_independent_estimates_normal_approximation",
        "difference_a_minus_b": difference, "standard_error_difference": se_diff,
        "z_score": z, "p_value_two_sided": p,
        "difference_ci_95": [lo, hi],
        "evidence_of_difference_at_0_05": bool(p < 0.05),
        "interpretation": ("The approximate 95% CI for the difference excludes zero." if p < 0.05 else
                           "The approximate 95% CI for the difference includes zero; this does not establish equivalence."),
        "assumptions": ["independent estimates", "same effect metric and scale", "normal approximation",
                        "standard errors recovered from two-sided 95% CIs"],
        "limitations": ["not a meta-analysis", "does not adjust for multiple comparisons",
                        "does not model between-study heterogeneity",
                        "requires covariance-aware method for dependent estimates"],
    }


def benjamini_hochberg(p_values: list[float]) -> list[float]:
    """Benjamini-Hochberg adjusted p-values, returned in original input order."""
    import math
    if any(not math.isfinite(float(p)) or float(p) < 0 or float(p) > 1 for p in p_values):
        raise ValueError("p-values must be finite numbers between 0 and 1")
    n = len(p_values)
    if not n:
        return []
    ordered = sorted(enumerate(map(float, p_values)), key=lambda x: x[1])
    adjusted = [1.0] * n
    running = 1.0
    for rank in range(n, 0, -1):
        original_index, p = ordered[rank - 1]
        running = min(running, p * n / rank)
        adjusted[original_index] = min(1.0, running)
    return adjusted



def _synthesize_study_findings_deterministic(findings: list[StudyFinding | dict[str, Any]]) -> dict[str, Any]:
    """Summarize aligned findings without counting passages/reports as independent studies.

    Rows sharing a study_id are collapsed into one study-level record. Distinct
    study IDs with the same known cohort_id are treated as dependent and are not
    compared as independent evidence. If cohort identity is unknown, pairwise
    results remain candidates with independence_status='unknown'.
    """
    studies: dict[str, list[StudyFinding]] = {}
    rejected: list[dict[str, str]] = []
    for index, item in enumerate(findings):
        try:
            finding = item if isinstance(item, StudyFinding) else StudyFinding.from_dict(item)
        except (TypeError, ValueError) as exc:
            rejected.append({"index": str(index), "reason": str(exc)})
            continue
        if not finding.study_id or finding.study_id == "unknown":
            rejected.append({"index": str(index), "reason": "study_id_missing"})
            continue
        if not finding.finding.strip():
            rejected.append({"index": str(index), "reason": "finding_text_missing"})
            continue
        if finding.direction not in {"positive", "negative", "null", "mixed", "unknown"}:
            rejected.append({"index": str(index), "reason": "invalid_direction"})
            continue
        studies.setdefault(finding.study_id, []).append(finding)

    representatives: list[StudyFinding] = []
    within_study: list[dict[str, Any]] = []
    accepted_study_ids: set[str] = set()
    for study_id, rows in sorted(studies.items()):
        directions = {row.direction for row in rows if row.direction != "unknown"}
        cohorts = {row.cohort_id for row in rows if row.cohort_id not in ("", "unknown")}
        if len(cohorts) > 1:
            within_study.append({
                "study_id": study_id,
                "classification": "conflicting_cohort_identifiers",
                "reason": "Records for one study contain different cohort identifiers; study identity requires review.",
                "record_count": len(rows),
            })
            continue
        accepted_study_ids.add(study_id)
        if len(directions) > 1:
            # Do not select one passage and hide the within-study disagreement.
            first = rows[0]
            representatives.append(StudyFinding(
                study_id=study_id, finding="; ".join(dict.fromkeys(r.finding for r in rows)),
                direction="mixed", effect_magnitude="unknown",
                population=first.population, intervention=first.intervention,
                comparator=first.comparator, outcome=first.outcome,
                timeframe=first.timeframe, design=first.design,
                measurement=first.measurement, source=first.source,
                evidence_text=" | ".join(r.evidence_text for r in rows if r.evidence_text),
                cohort_id=next(iter(cohorts), "unknown"),
            ))
            within_study.append({
                "study_id": study_id, "classification": "within_study_directional_disagreement",
                "reason": "Multiple records from this study report different directions; retained as mixed, not counted as multiple studies.",
                "record_count": len(rows),
            })
        else:
            # Same-study duplicate passages/reports collapse to one record.
            # Conflicting descriptors are not silently selected from the first row.
            first = rows[0]
            descriptor_conflicts = [
                field for field in DIMENSIONS
                if len({str(getattr(row, field) or "unknown").strip().casefold() for row in rows}) > 1
            ]
            if descriptor_conflicts:
                within_study.append({
                    "study_id": study_id,
                    "classification": "within_study_descriptor_disagreement",
                    "dimensions": descriptor_conflicts,
                    "reason": "Repeated records for this study disagree on study-context descriptors; conflicting fields are marked unknown.",
                    "record_count": len(rows),
                })
            representatives.append(StudyFinding(
                study_id=study_id,
                finding="; ".join(dict.fromkeys(row.finding for row in rows)),
                direction=first.direction,
                effect_magnitude=first.effect_magnitude if len({row.effect_magnitude for row in rows}) == 1 else "unknown",
                population="unknown" if "population" in descriptor_conflicts else first.population,
                intervention="unknown" if "intervention" in descriptor_conflicts else first.intervention,
                comparator="unknown" if "comparator" in descriptor_conflicts else first.comparator,
                outcome="unknown" if "outcome" in descriptor_conflicts else first.outcome,
                timeframe="unknown" if "timeframe" in descriptor_conflicts else first.timeframe,
                design="unknown" if "design" in descriptor_conflicts else first.design,
                measurement="unknown" if "measurement" in descriptor_conflicts else first.measurement,
                source=first.source,
                evidence_text=" | ".join(row.evidence_text for row in rows if row.evidence_text),
                cohort_id=next(iter(cohorts), "unknown"),
            ))

    comparisons: list[dict[str, Any]] = []
    for i, left in enumerate(representatives):
        for right in representatives[i + 1:]:
            if left.cohort_id != "unknown" and left.cohort_id == right.cohort_id:
                comparisons.append({
                    "study_a": left.study_id, "study_b": right.study_id,
                    "independence_status": "dependent_shared_cohort",
                    "classification": "not_independent",
                    "reason": "The records share a cohort identifier and are not counted as independent studies.",
                })
                continue
            result = compare_findings(left, right)
            known_independent = left.cohort_id != "unknown" and right.cohort_id != "unknown"
            comparisons.append({
                "study_a": left.study_id, "study_b": right.study_id,
                "independence_status": "cohort_ids_distinct" if known_independent else "unknown",
                "classification": result["classification"] if known_independent else "independence_unverified_candidate",
                "pairwise_classification": result["classification"],
                "reason": result["reason"],
                "comparability": result["comparability"],
                "differences": result["differences"],
                "limitations": result["limitations"],
            })

    counts: dict[str, int] = {}
    for pair in comparisons:
        label = pair["classification"]
        counts[label] = counts.get(label, 0) + 1
    return {
        "schema_version": "study-level-synthesis-v1",
        "study_count": len(representatives),
        "input_record_count": len(findings),
        "collapsed_record_count": sum(max(0, len(rows) - 1) for study_id, rows in studies.items()
                                       if study_id in accepted_study_ids),
        "excluded_study_count": len(studies) - len(accepted_study_ids),
        "studies": [
            {"study_id": row.study_id, "cohort_id": row.cohort_id,
             "direction": row.direction, "finding": row.finding}
            for row in representatives
        ],
        "within_study_assessments": within_study,
        "pairwise_comparisons": comparisons,
        "classification_counts": counts,
        "rejected_records": rejected,
        "limitations": [
            "Distinct cohort identifiers are a recorded independence signal, not proof of no sample overlap.",
            "Unknown cohort identity is never assumed independent.",
            "Pairwise comparison is deterministic triage, not meta-analysis or a scientific verdict.",
            "No overall winner or causal-strength score is produced.",
        ],
    }



_CROSS_STUDY_SYSTEM = (
    "You are a cautious cross-study evidence adjudicator. Review only the deterministic pairwise "
    "comparison packet and its exact source quotations. Do not infer missing cohort independence. "
    "Do not call contextual heterogeneity, non-comparable outcomes, or unknown scope a contradiction. "
    "Return JSON {\\"assessments\\":[{\\"study_a\\":str,\\"study_b\\":str,"
    "\\"assessment\\":\\"supports_candidate\\"|\\"does_not_support_candidate\\"|\\"abstain\\","
    "\\"evidence_ids\\":[str],\\"reason\\":str}]}. Every assessment must cite supplied evidence IDs."
)


def adjudicate_study_synthesis(findings: list[StudyFinding | dict[str, Any]], client: Any = None) -> dict[str, Any]:
    """Run Claude only after deterministic study-level comparison has assembled provenance and scope.

    Claude may annotate an already eligible direct-conflict candidate; it cannot upgrade
    unknown cohort independence, heterogeneous scope, or non-comparable outcomes.
    """
    base = _synthesize_study_findings_deterministic(findings)
    result = dict(base)
    if client is None:
        result["claude_adjudication"] = {"status": "abstained", "reason": "claude_client_unavailable"}
        return result
    study_by_id = {str(x.get("study_id")): x for x in base.get("studies", [])}
    finding_by_id: dict[str, list[StudyFinding]] = {}
    for item in findings:
        try:
            row = item if isinstance(item, StudyFinding) else StudyFinding.from_dict(item)
            finding_by_id.setdefault(row.study_id, []).append(row)
        except (TypeError, ValueError):
            continue
    evidence = []
    for sid, rows in finding_by_id.items():
        for index, row in enumerate(rows):
            if row.evidence_text.strip():
                evidence.append({"evidence_id": f"{sid}:e{index+1}", "study_id": sid,
                                 "quote": row.evidence_text, "source": row.source,
                                 "report_id": row.report_id, "cohort_id": row.cohort_id})
    payload = {"deterministic_study_synthesis": base,
               "study_provenance": [{"study_id": sid, "source_records": [
                   {"source": x.source, "report_id": x.report_id, "cohort_id": x.cohort_id,
                    "population": x.population, "intervention": x.intervention,
                    "comparator": x.comparator, "outcome": x.outcome, "timeframe": x.timeframe,
                    "design": x.design, "measurement": x.measurement}
                   for x in rows]} for sid, rows in sorted(finding_by_id.items())],
               "validated_evidence": evidence}
    if not evidence or any(p.get("independence_status") == "unknown" for p in base["pairwise_comparisons"]):
        result["claude_adjudication"] = {"status": "abstained",
            "reason": "missing_validated_quotes_or_unverified_cohort_independence"}
        return result
    try:
        raw = client.complete_json(_CROSS_STUDY_SYSTEM, payload)
    except Exception as exc:
        result["claude_adjudication"] = {"status": "abstained",
            "reason": "claude_unavailable:" + type(exc).__name__}
        return result
    allowed = {(p["study_a"], p["study_b"]): p for p in base["pairwise_comparisons"]}
    evidence_ids = {e["evidence_id"] for e in evidence}
    accepted = []
    rejected = []
    for item in raw.get("assessments", []) if isinstance(raw, dict) else []:
        if not isinstance(item, dict):
            rejected.append("malformed_assessment"); continue
        key = (str(item.get("study_a")), str(item.get("study_b")))
        pair = allowed.get(key)
        cites = [x for x in item.get("evidence_ids", []) if x in evidence_ids]
        if pair is None or not cites:
            rejected.append("unknown_pair_or_unverified_evidence"); continue
        if pair.get("independence_status") != "cohort_ids_distinct" or pair.get("classification") != "direct_conflict_candidate":
            accepted.append({"study_a": key[0], "study_b": key[1], "assessment": "abstain",
                             "reason": "deterministic_scope_or_independence_guardrail",
                             "evidence_ids": cites})
            continue
        verdict = item.get("assessment")
        if verdict not in {"supports_candidate", "does_not_support_candidate", "abstain"}:
            rejected.append("invalid_assessment"); continue
        accepted.append({"study_a": key[0], "study_b": key[1], "assessment": verdict,
                         "reason": str(item.get("reason") or "")[:600], "evidence_ids": cites})
    result["claude_adjudication"] = {"status": "completed" if accepted else "abstained",
                                     "assessments": accepted, "rejected": rejected,
                                     "note": "Claude annotations do not alter deterministic pairwise classifications."}
    return result

\n
def synthesize_study_findings(
    findings: list[StudyFinding | dict[str, Any]], client: Any = None
) -> dict[str, Any]:
    """Backward-compatible public entry point with optional guarded Claude adjudication."""
    return adjudicate_study_synthesis(findings, client=client)


def study_finding_from_extraction(
    extraction: dict[str, Any], *, study_id: str, direction: str,
    finding: str | None = None, cohort_id: str = "unknown",
) -> StudyFinding:
    """Map quote-validated scientific extraction into the comparison contract.

    Direction is deliberately supplied by a human reviewer: the extraction
    schema contains claims but does not classify effect direction or nullness.
    """
    if not isinstance(extraction, dict):
        raise TypeError("extraction must be a dictionary")
    study = extraction.get("study") if isinstance(extraction.get("study"), dict) else {}
    claims = extraction.get("claims") if isinstance(extraction.get("claims"), list) else []
    statement = str(finding or " | ".join(
        str(row.get("statement", "")).strip() for row in claims
        if isinstance(row, dict) and str(row.get("statement", "")).strip()
    )).strip()
    if not statement:
        raise ValueError("A finding statement is required; no validated claims were extracted.")
    allowed_directions = {"positive", "negative", "null", "mixed", "unknown"}
    normalized_direction = str(direction or "unknown").strip().casefold()
    if normalized_direction not in allowed_directions:
        raise ValueError("direction must be positive, negative, null, mixed, or unknown")
    evidence_text = []
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        for ev in claim.get("evidence", []) if isinstance(claim.get("evidence"), list) else []:
            if isinstance(ev, dict) and str(ev.get("quote", "")).strip():
                evidence_text.append(str(ev["quote"]).strip())
    return StudyFinding(
        study_id=str(study_id).strip(),
        finding=statement,
        direction=normalized_direction,
        population=str(study.get("population") or "unknown"),
        intervention=str(study.get("intervention") or "unknown"),
        comparator=str(study.get("comparator") or "unknown"),
        outcome=str(study.get("outcomes") or "unknown"),
        timeframe=str(study.get("timeframe") or "unknown"),
        design=str(study.get("design") or "unknown"),
        measurement=str(study.get("measurement") or "unknown"),
        cohort_id=str(cohort_id or "unknown").strip() or "unknown",
        evidence_text=" | ".join(dict.fromkeys(evidence_text)),
    )
