"""Scientific assurance primitives for reproducible, evidence-grounded research.

This module adds deterministic controls around existing extraction, causal review,
study appraisal and synthesis. It does not infer scientific truth or replace experts.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
import re
from typing import Any, Iterable


SCHEMA_VERSION = "formidable-scientific-assurance-v1"
CAUSAL_LABELS = frozenset({"direct_causal", "empirical_effect", "causal_effect_estimate"})
NON_CAUSAL_LABELS = frozenset({
    "association_correlation", "null_no_effect", "hypothesis_speculation",
    "reverse_direction", "insufficient_or_ambiguous",
})
ABSTENTION_STATUSES = frozenset({
    "association", "null_finding", "hypothesis", "hedged", "negated",
    "reverse_direction", "pending_review", "insufficient_context",
    "invalid_provenance", "abstract_only_scope",
})
APPRAISAL_DOMAINS = (
    "confounding", "selection", "intervention_classification",
    "deviations_from_intended_intervention", "missing_data",
    "outcome_measurement", "selective_reporting", "temporal_ordering",
    "comparator_validity", "population_transportability",
    "preregistration_replication",
)
RISK_LEVELS = frozenset({"low", "some_concerns", "moderate", "serious", "critical", "no_information", "not_applicable"})
ALIGNMENT_FIELDS = (
    "estimand", "population", "exposure", "comparator", "outcome",
    "outcome_measurement", "timeframe", "analysis_method",
)


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha256(value: str | bytes) -> str:
    raw = value if isinstance(value, bytes) else value.encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _safe_metadata(value: Any) -> Any:
    """Remove credential-like keys before manifest serialization."""
    if isinstance(value, dict):
        return {
            str(k): _safe_metadata(v) for k, v in value.items()
            if not re.search(r"(?:api.?key|token|password|secret|authorization|credential)", str(k), re.I)
        }
    if isinstance(value, (list, tuple)):
        return [_safe_metadata(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("manifest metadata cannot contain non-finite numbers")
        return value
    return str(value)


def build_reproducibility_manifest(
    *,
    research_question: str,
    papers: list[dict[str, Any]],
    evidence_rows: list[dict[str, Any]] | None = None,
    source_documents: list[dict[str, Any]] | None = None,
    model: dict[str, Any] | None = None,
    prompts: dict[str, str] | None = None,
    parameters: dict[str, Any] | None = None,
    software_versions: dict[str, Any] | None = None,
    code_revision: str | None = None,
    random_seed: int | None = None,
) -> dict[str, Any]:
    """Build a content-addressed run manifest; generated_at is excluded from its digest."""
    if not isinstance(research_question, str) or not research_question.strip():
        raise ValueError("research_question is required")
    if not isinstance(papers, list):
        raise TypeError("papers must be a list")
    paper_rows = []
    for row in papers:
        if not isinstance(row, dict):
            continue
        doi = str(row.get("doi") or "").strip()
        identity = doi or str(row.get("openalex_id") or row.get("url") or row.get("title") or "").strip()
        paper_rows.append({
            "identity": identity,
            "doi": doi or None,
            "title": str(row.get("title") or ""),
            "abstract_sha256": _sha256(str(row.get("abstract") or "")) if row.get("abstract") else None,
            "record_sha256": _sha256(_canonical_json(_safe_metadata(row))),
        })
    paper_rows.sort(key=lambda x: (x["identity"].casefold(), x["record_sha256"]))
    evidence = []
    for row in evidence_rows or []:
        if not isinstance(row, dict):
            continue
        text = str(row.get("text") or row.get("passage") or "")
        evidence.append({
            "evidence_id": str(row.get("evidence_id") or row.get("chunk_id") or ""),
            "paper_id": str(row.get("paper_id") or row.get("doi") or ""),
            "source_sha256": row.get("source_sha256") or row.get("document_sha256"),
            "passage_sha256": row.get("passage_sha256") or _sha256(text),
            "page": row.get("page"),
            "section": row.get("section"),
        })
    evidence.sort(key=lambda x: (x["paper_id"], x["evidence_id"], x["passage_sha256"] or ""))
    documents = []
    for row in source_documents or []:
        if not isinstance(row, dict):
            continue
        documents.append({
            "identity": str(row.get("doi") or row.get("document_id") or row.get("file_name") or ""),
            "sha256": row.get("sha256") or row.get("file_sha256") or row.get("source_sha256"),
            "access_scope": str(row.get("access_scope") or row.get("content_scope") or "unspecified"),
        })
    documents.sort(key=lambda x: (x["identity"].casefold(), str(x["sha256"] or "")))
    prompt_hashes = {str(k): _sha256(v) for k, v in sorted((prompts or {}).items()) if isinstance(v, str)}
    payload = {
        "schema_version": SCHEMA_VERSION,
        "research_question": research_question.strip(),
        "papers": paper_rows,
        "source_documents": documents,
        "evidence": evidence,
        "model": _safe_metadata(model or {}),
        "prompt_sha256": prompt_hashes,
        "parameters": _safe_metadata(parameters or {}),
        "software_versions": _safe_metadata(software_versions or {}),
        "code_revision": code_revision,
        "random_seed": random_seed,
    }
    digest = _sha256(_canonical_json(payload))
    return {
        **payload,
        "manifest_id": digest[:20],
        "manifest_sha256": digest,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "reproducibility_scope": "content-addressed inputs, model/prompt identifiers, parameters and software metadata",
        "limitations": [
            "A manifest supports replay and audit but does not guarantee identical provider/model outputs.",
            "Provider-side model updates and unavailable source versions can prevent bit-for-bit replay.",
            "Credentials and secret-like metadata keys are intentionally omitted.",
        ],
    }


def verify_reproducibility_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(manifest, dict):
        return {"valid": False, "reason": "manifest_not_object"}
    required = {
        "schema_version", "research_question", "papers", "source_documents", "evidence",
        "model", "prompt_sha256", "parameters", "software_versions", "code_revision",
        "random_seed", "manifest_sha256",
    }
    if not required.issubset(manifest):
        return {"valid": False, "reason": "manifest_fields_missing"}
    payload = {key: manifest[key] for key in (
        "schema_version", "research_question", "papers", "source_documents", "evidence",
        "model", "prompt_sha256", "parameters", "software_versions", "code_revision",
        "random_seed",
    )}
    actual = _sha256(_canonical_json(payload))
    return {"valid": actual == manifest.get("manifest_sha256"),
            "expected_sha256": manifest.get("manifest_sha256"), "actual_sha256": actual,
            "reason": "content_hash_match" if actual == manifest.get("manifest_sha256") else "content_hash_mismatch"}


def validate_claim_provenance(
    claim: dict[str, Any], evidence_by_id: dict[str, dict[str, Any]], *,
    full_text_available: bool, analysis_scope: str = "full_text",
) -> dict[str, Any]:
    """Verify a claim against its exact source record; do not let abstracts imply full-text review."""
    if not isinstance(claim, dict):
        return {"valid": False, "reason": "claim_not_object"}
    evidence_id = str(claim.get("evidence_id") or "")
    source = evidence_by_id.get(evidence_id)
    if not source:
        return {"valid": False, "reason": "unknown_evidence_id", "evidence_id": evidence_id}
    claim_doi = _canonical_doi(claim.get("doi"))
    source_doi = _canonical_doi(source.get("doi"))
    if not claim_doi:
        return {"valid": False, "reason": "claim_doi_missing", "evidence_id": evidence_id}
    if not _valid_doi(claim_doi):
        return {"valid": False, "reason": "claim_doi_invalid", "evidence_id": evidence_id}
    if not source_doi:
        return {"valid": False, "reason": "source_doi_missing", "evidence_id": evidence_id}
    if not _valid_doi(source_doi):
        return {"valid": False, "reason": "source_doi_invalid", "evidence_id": evidence_id}
    if source_doi != claim_doi:
        return {"valid": False, "reason": "source_doi_mismatch", "evidence_id": evidence_id}
    quote = claim.get("exact_quote")
    source_text = str(source.get("text") or source.get("passage") or "")
    if not isinstance(quote, str) or not quote.strip() or quote not in source_text:
        return {"valid": False, "reason": "exact_quote_not_found", "evidence_id": evidence_id}
    expected_hash = source.get("source_sha256") or source.get("document_sha256")
    claim_hash = claim.get("source_sha256")
    if not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
        return {"valid": False, "reason": "source_hash_missing_or_malformed", "evidence_id": evidence_id}
    if not isinstance(claim_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", claim_hash):
        return {"valid": False, "reason": "claim_source_hash_missing_or_malformed", "evidence_id": evidence_id}
    if claim_hash != expected_hash:
        return {"valid": False, "reason": "source_hash_mismatch", "evidence_id": evidence_id}
    scope = str(analysis_scope or "").casefold()
    is_abstract = scope in {"abstract", "abstract_only", "abstract-only"}
    page = source.get("page")
    section = str(source.get("section") or "").strip()
    if not is_abstract:
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            return {"valid": False, "reason": "source_page_missing_or_invalid", "evidence_id": evidence_id}
        if isinstance(claim.get("page"), bool) or not isinstance(claim.get("page"), int):
            return {"valid": False, "reason": "claim_page_missing_or_invalid", "evidence_id": evidence_id}
        if claim.get("page") != page:
            return {"valid": False, "reason": "page_locator_mismatch", "evidence_id": evidence_id}
        claim_section = str(claim.get("section") or "").strip()
        if not section or section.casefold() == "unknown" or not claim_section or claim_section.casefold() == "unknown":
            return {"valid": False, "reason": "section_locator_missing", "evidence_id": evidence_id}
        if claim_section.casefold() != section.casefold():
            return {"valid": False, "reason": "section_locator_mismatch", "evidence_id": evidence_id}
        start, end = claim.get("char_start"), claim.get("char_end")
        if (isinstance(start, bool) or not isinstance(start, int) or start < 0
                or isinstance(end, bool) or not isinstance(end, int) or end <= start):
            return {"valid": False, "reason": "character_offsets_missing_or_invalid", "evidence_id": evidence_id}
        # Python slicing clamps an out-of-range end, so a span ending past the
        # source would still "match" a quote at the end of the text. Require the
        # recorded span to be exactly the quote's length and inside the source.
        if end > len(source_text) or end - start != len(quote):
            return {"valid": False, "reason": "character_span_mismatch", "evidence_id": evidence_id}
        if source_text[start:end] != quote:
            return {"valid": False, "reason": "character_span_mismatch", "evidence_id": evidence_id}
    else:
        start = source_text.find(quote)
        if claim.get("char_start") is not None and claim.get("char_start") != start:
            return {"valid": False, "reason": "character_start_mismatch", "evidence_id": evidence_id}
        if claim.get("char_end") is not None and claim.get("char_end") != start + len(quote):
            return {"valid": False, "reason": "character_end_mismatch", "evidence_id": evidence_id}
        if section and section.casefold() != "abstract":
            return {"valid": False, "reason": "abstract_section_identity_mismatch", "evidence_id": evidence_id}
    if is_abstract:
        return {"valid": True, "reason": "quote_valid_abstract_source", "evidence_id": evidence_id,
                "full_text_available": bool(full_text_available),
                "full_text_reviewed": bool(claim.get("full_text_reviewed_by_reviewer") is True),
                "limitations_reviewed": bool(claim.get("limitations_reviewed_by_reviewer") is True),
                "scope_warning": None if full_text_available else
                    "Abstract-only analysis; methods, results tables and full-text limitations were not reviewed."}
    return {"valid": True, "reason": "quote_valid", "evidence_id": evidence_id,
            "full_text_available": bool(full_text_available),
            "full_text_reviewed": bool(claim.get("full_text_reviewed_by_reviewer") is True),
            "limitations_reviewed": bool(claim.get("limitations_reviewed_by_reviewer") is True)}


def assess_causal_claims(
    claims: list[dict[str, Any]], evidence_records: list[dict[str, Any]], *,
    full_text_available: bool, analysis_scope: str = "full_text",
) -> dict[str, Any]:
    """Apply provenance validation and conservative causal policy to a claim collection."""
    evidence_by_id = {}
    for row in evidence_records or []:
        if not isinstance(row, dict):
            continue
        evidence_id = str(row.get("evidence_id") or row.get("chunk_id") or "")
        if evidence_id:
            evidence_by_id[evidence_id] = row
    results = []
    for index, claim in enumerate(claims or []):
        provenance = validate_claim_provenance(
            claim, evidence_by_id, full_text_available=full_text_available,
            analysis_scope=analysis_scope,
        )
        policy = assess_causal_claim_policy(claim, provenance) if isinstance(claim, dict) else {
            "decision": "abstain", "status": "invalid_provenance",
            "reasons": ["claim_not_object"], "scientific_verdict": None,
        }
        results.append({
            "proposition_id": str(claim.get("proposition_id") or index) if isinstance(claim, dict) else str(index),
            "provenance": provenance,
            "policy": policy,
        })
    counts = Counter(row["policy"]["status"] for row in results)
    return {
        "schema_version": "causal-claim-assurance-v1",
        "claim_count": len(results),
        "eligible_for_human_review": sum(row["policy"]["decision"] == "eligible_for_human_scientific_review" for row in results),
        "abstained": sum(row["policy"]["decision"] == "abstain" for row in results),
        "status_counts": dict(sorted(counts.items())),
        "claims": results,
        "scientific_verdict": None,
        "limitations": [
            "This is deterministic provenance and policy screening, not scientific validation.",
            "Model Gatekeeper review is not independent expert validation.",
            "Abstract-only inputs do not establish that full-text methods, results tables or limitations were reviewed.",
        ],
    }


def assess_causal_claim_policy(claim: dict[str, Any], provenance: dict[str, Any]) -> dict[str, Any]:
    """Deterministic eligibility/abstention policy; never returns a scientific truth verdict."""
    if not provenance.get("valid"):
        return {"decision": "abstain", "status": "invalid_provenance",
                "reasons": [provenance.get("reason", "provenance_not_valid")],
                "scientific_verdict": None}
    relation = str(claim.get("relationship_type") or "insufficient_or_ambiguous").casefold()
    gatekeeper = str(claim.get("gatekeeper_status") or "pending_review")
    review = claim.get("gatekeeper_assessment") if isinstance(claim.get("gatekeeper_assessment"), dict) else {}
    reasons = []
    gatekeeper_fields_valid = all(isinstance(review.get(key), bool) for key in (
        "hedging_detected", "negation_detected", "reverse_direction_detected"
    ))
    if gatekeeper != "model_adjudicated_not_expert_validated" or not gatekeeper_fields_valid:
        reasons.append("contextual_gatekeeper_pending_or_unavailable")
        gatekeeper = "pending_review"
    if review.get("hedging_detected") is True:
        reasons.append("hedged_claim")
    if review.get("negation_detected") is True:
        reasons.append("negated_claim")
    if review.get("reverse_direction_detected") is True or relation == "reverse_direction":
        reasons.append("reverse_direction_or_ambiguity")
    if relation == "association_correlation":
        reasons.append("association_is_not_causal_evidence")
    elif relation == "null_no_effect":
        reasons.append("null_finding_does_not_establish_effect_or_equivalence")
    elif relation == "hypothesis_speculation":
        reasons.append("hypothesis_is_not_an_established_effect")
    elif relation not in CAUSAL_LABELS | NON_CAUSAL_LABELS:
        reasons.append("unknown_relationship_type")
    if not provenance.get("full_text_available"):
        reasons.append("abstract_only_or_full_text_context_missing")
    if gatekeeper != "model_adjudicated_not_expert_validated":
        status = "pending_review"
    elif review.get("hedging_detected") is True:
        status = "hedged"
    elif review.get("negation_detected") is True or relation == "null_no_effect":
        status = "negated" if review.get("negation_detected") else "null_finding"
    elif review.get("reverse_direction_detected") is True or relation == "reverse_direction":
        status = "reverse_direction"
    elif relation == "association_correlation":
        status = "association"
    elif relation == "hypothesis_speculation":
        status = "hypothesis"
    elif not provenance.get("full_text_available"):
        status = "abstract_only_scope" if provenance.get("scope_warning") else "insufficient_context"
    elif relation in CAUSAL_LABELS:
        status = "eligible_for_human_scientific_review"
    else:
        status = "insufficient_context"
    return {
        "decision": "eligible_for_human_scientific_review" if status == "eligible_for_human_scientific_review" else "abstain",
        "status": status, "reasons": reasons,
        "scientific_verdict": None,
        "gatekeeper_role": "contextual_model_review_not_independent_expert_validation",
        "full_text_available": bool(provenance.get("full_text_available")),
        "full_text_reviewed_by_human": bool(provenance.get("full_text_reviewed")),
        "limitations_reviewed_by_human": bool(provenance.get("limitations_reviewed")),
        "limitations_reviewed": bool(provenance.get("limitations_reviewed")),
    }


def validate_study_appraisal(appraisal: dict[str, Any]) -> dict[str, Any]:
    """Validate domain-by-domain human appraisal without compressing domains into a score."""
    if not isinstance(appraisal, dict):
        return {"valid": False, "errors": ["appraisal_not_object"]}
    reviewer = str(appraisal.get("reviewer_id") or "").strip()
    framework = str(appraisal.get("framework") or "").strip()
    domains = appraisal.get("domains")
    if not reviewer or not framework or not isinstance(domains, dict):
        return {"valid": False, "errors": ["reviewer_framework_and_domains_required"]}
    errors, normalized = [], {}
    for domain, row in domains.items():
        if domain not in APPRAISAL_DOMAINS:
            errors.append(f"unsupported_domain:{domain}")
            continue
        if not isinstance(row, dict):
            errors.append(f"domain_not_object:{domain}")
            continue
        risk = str(row.get("risk") or "no_information")
        if risk not in RISK_LEVELS:
            errors.append(f"invalid_risk:{domain}")
            continue
        evidence_ids = row.get("evidence_ids", [])
        rationale = str(row.get("rationale") or "").strip()
        if not isinstance(evidence_ids, list) or not all(isinstance(x, str) and x.strip() for x in evidence_ids):
            errors.append(f"invalid_evidence_ids:{domain}")
            continue
        if risk not in {"no_information", "not_applicable"} and (not rationale or not evidence_ids):
            errors.append(f"risk_judgement_requires_rationale_and_evidence:{domain}")
            continue
        normalized[domain] = {"risk": risk, "rationale": rationale, "evidence_ids": sorted(set(evidence_ids))}
    if not normalized:
        errors.append("no_valid_appraisal_domains")
    return {"valid": not errors, "errors": errors, "reviewer_id": reviewer,
            "framework": framework, "domains": normalized,
            "overall_score": None,
            "interpretation": "Domain-specific reviewer judgements; no universal study-quality score."}


def align_study_contexts(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Align estimand-defining fields before classifying cross-study findings."""
    differences, unknown, matches = [], [], []
    for field in ALIGNMENT_FIELDS:
        av, bv = str(a.get(field) or "unknown").strip(), str(b.get(field) or "unknown").strip()
        if av.casefold() == "unknown" or bv.casefold() == "unknown":
            unknown.append(field)
        elif re.sub(r"\s+", " ", av.casefold()) == re.sub(r"\s+", " ", bv.casefold()):
            matches.append(field)
        else:
            differences.append({"field": field, "study_a": av, "study_b": bv})
    cohort_a, cohort_b = str(a.get("cohort_id") or "unknown"), str(b.get("cohort_id") or "unknown")
    if cohort_a.casefold() == cohort_b.casefold() and cohort_a.casefold() != "unknown":
        independence = "dependent_shared_cohort"
    elif cohort_a.casefold() == "unknown" or cohort_b.casefold() == "unknown":
        independence = "independence_unverified"
    else:
        independence = "cohort_identifiers_distinct_not_proof_of_independence"
    if differences:
        status = "context_divergent_not_directly_comparable"
    elif unknown:
        status = "insufficient_alignment_information"
    else:
        status = "estimand_aligned_candidate"
    if independence == "dependent_shared_cohort":
        status = "dependent_cohort_not_independent_replication"
    return {"status": status, "matching_fields": matches, "unknown_fields": unknown,
            "differences": differences, "independence_status": independence,
            "warning": "Alignment is a screening step; distinct cohort identifiers do not prove sample independence."}


def _canonical_doi(value: Any) -> str:
    doi = str(value or "").strip().lower()
    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi)
    doi = re.sub(r"^doi:\s*", "", doi)
    return doi.strip()


def _valid_doi(value: Any) -> bool:
    return bool(re.fullmatch(r"10\.\d{4,9}/\S+", _canonical_doi(value)))


def assign_doi_heldout_splits(
    records: list[dict[str, Any]], *, train: float = 0.7, development: float = 0.15,
    salt: str = "formidable-doi-split-v1",
) -> dict[str, Any]:
    """Deterministically assign entire DOI groups to splits; records without DOI are rejected."""
    if not (0 < train < 1 and 0 <= development < 1 and train + development < 1):
        raise ValueError("split fractions must be positive and sum to less than one")
    groups: dict[str, list[int]] = defaultdict(list)
    rejected = []
    for index, row in enumerate(records):
        doi = _canonical_doi(row.get("doi") if isinstance(row, dict) else None)
        if not doi:
            rejected.append({"index": index, "reason": "doi_required_for_heldout_split"})
        elif not _valid_doi(doi):
            rejected.append({"index": index, "reason": "invalid_doi_format"})
        else:
            groups[doi].append(index)
    assignments = {}
    for doi in sorted(groups):
        bucket = int(_sha256(f"{salt}|{doi}")[:8], 16) / 0xFFFFFFFF
        split = "train" if bucket < train else "development" if bucket < train + development else "test"
        assignments[doi] = split
    result = {"schema_version": "doi-heldout-split-v1", "salt": salt,
              "fractions": {"train": train, "development": development, "test": 1-train-development},
              "assignments": assignments,
              "records_by_split": {
                  split: [index for doi, indices in groups.items() if assignments[doi] == split for index in indices]
                  for split in ("train", "development", "test")
              },
              "rejected_records": rejected}
    result["leakage_audit"] = validate_doi_split_leakage(result)
    return result


def validate_doi_split_leakage(split: dict[str, Any]) -> dict[str, Any]:
    assignments = split.get("assignments") if isinstance(split, dict) else None
    if not isinstance(assignments, dict):
        return {"valid": False, "reason": "assignments_missing"}
    owners: dict[str, set[str]] = defaultdict(set)
    for doi, name in assignments.items():
        owners[_canonical_doi(doi)].add(str(name))
    overlaps = sorted(doi for doi, names in owners.items() if len(names) > 1)
    invalid = sorted(doi for doi, name in assignments.items()
                     if name not in {"train", "development", "test"} or not _valid_doi(doi))
    return {"valid": not overlaps and not invalid, "overlapping_dois": overlaps,
            "invalid_split_labels": invalid, "doi_group_count": len(assignments)}


def _prf(tp: int, fp: int, fn: int) -> dict[str, float]:
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "support": tp + fn}


def evaluate_adjudicated_cases(
    cases: list[dict[str, Any]], *, split_manifest: dict[str, Any] | None = None,
    reviewer_adjudication: dict[str, Any] | None = None,
    evidence_records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate adjudicated labels and explicitly verify any claimed DOI-held-out test scope."""
    usable = [x for x in cases if isinstance(x, dict)
              and x.get("adjudication_status") in {"adjudicated", "adjudicated_by_third_reviewer"}
              and x.get("gold_label") and x.get("predicted_label")]
    if not usable:
        return {"status": "no_adjudicated_cases", "case_count": 0, "metrics": {},
                "warning": "No scientific accuracy metric is reported without adjudicated labels."}
    labels = sorted({str(x["gold_label"]) for x in usable} | {str(x["predicted_label"]) for x in usable})
    matrix = {g: {p: 0 for p in labels} for g in labels}
    for row in usable:
        matrix[str(row["gold_label"])][str(row["predicted_label"])] += 1
    per_class = {}
    for label in labels:
        tp = matrix[label][label]
        fp = sum(matrix[g][label] for g in labels if g != label)
        fn = sum(matrix[label][p] for p in labels if p != label)
        per_class[label] = _prf(tp, fp, fn)
    macro_f1 = sum(v["f1"] for v in per_class.values()) / len(per_class)
    correct = sum(matrix[label][label] for label in labels)
    causal_gold = {"direct_causal", "empirical_effect", "causal_effect_estimate"}
    noncausal_gold = {"association", "association_correlation", "null_no_effect", "hypothesis_speculation",
                      "reverse_direction", "insufficient_or_ambiguous"}
    noncausal_gold_count = sum(1 for x in usable if x["gold_label"] in noncausal_gold)
    false_upgrades = sum(1 for x in usable if x["gold_label"] in noncausal_gold and x["predicted_label"] in causal_gold)
    confidence_rows = []
    for row in usable:
        confidence = row.get("confidence")
        if isinstance(confidence, (int, float)) and not isinstance(confidence, bool) and 0 <= confidence <= 1:
            confidence_rows.append((float(confidence), float(str(row["predicted_label"]) == str(row["gold_label"]))))
    heldout_test_valid = False
    heldout_reason = "no_doi_split_manifest_supplied"
    if isinstance(split_manifest, dict):
        leakage = validate_doi_split_leakage(split_manifest)
        assignments = split_manifest.get("assignments") or {}
        case_dois = [_canonical_doi(x.get("doi")) for x in usable]
        if not leakage.get("valid"):
            heldout_reason = "doi_split_leakage_detected"
        elif not all(case_dois):
            heldout_reason = "one_or_more_adjudicated_cases_missing_doi"
        elif not all(assignments.get(doi) == "test" for doi in case_dois):
            heldout_reason = "cases_not_all_assigned_to_frozen_test_split"
        else:
            heldout_test_valid = True
            heldout_reason = "all_cases_in_doi_heldout_test_split"
    real_adjudicated = all(x.get("dataset_type") == "real_adjudicated" for x in usable)
    adjudicated_rows = (reviewer_adjudication or {}).get("adjudicated", []) if isinstance(reviewer_adjudication, dict) else []
    adjudication_by_case = {
        str(row.get("case_id")): row for row in adjudicated_rows
        if isinstance(row, dict) and row.get("case_id")
    }
    reviewer_complete = all(
        str(case.get("case_id") or "") in adjudication_by_case
        and isinstance(adjudication_by_case[str(case.get("case_id"))].get("reviewer_count"), int)
        and adjudication_by_case[str(case.get("case_id"))]["reviewer_count"] >= 2
        and adjudication_by_case[str(case.get("case_id"))].get("reviewer_qualification_recorded") is True
        and adjudication_by_case[str(case.get("case_id"))].get("reviewer_independence_attested") is True
        and adjudication_by_case[str(case.get("case_id"))].get("conflict_of_interest_declared") is True
        for case in usable
    )
    agreement = (reviewer_adjudication or {}).get("reviewer_agreement", {}) if isinstance(reviewer_adjudication, dict) else {}
    observed_agreement = agreement.get("observed_agreement") if isinstance(agreement, dict) else None
    reviewer_agreement_reported = (
        isinstance(agreement, dict)
        and isinstance(agreement.get("paired_case_count"), int) and agreement["paired_case_count"] > 0
        and isinstance(observed_agreement, (int, float)) and 0 <= observed_agreement <= 1
    )
    evidence_by_id = {
        str(row.get("evidence_id") or row.get("chunk_id") or ""): row
        for row in (evidence_records or []) if isinstance(row, dict)
        and str(row.get("evidence_id") or row.get("chunk_id") or "")
    }
    provenance_checks = []
    for case in usable:
        provenance_checks.append(validate_claim_provenance(
            case, evidence_by_id,
            full_text_available=case.get("full_text_available") is True,
            analysis_scope=str(case.get("analysis_scope") or "full_text"),
        ))
    grounding_complete = bool(usable) and all(row.get("valid") is True for row in provenance_checks)
    calibration = None
    if confidence_rows:
        brier = sum((p-y)**2 for p,y in confidence_rows) / len(confidence_rows)
        bins = []
        for index in range(10):
            lower, upper = index / 10, (index + 1) / 10
            bucket = [(p,y) for p,y in confidence_rows if lower <= p < upper or (index == 9 and p == 1)]
            if bucket:
                bins.append({"lower": lower, "upper": upper,
                             "count": len(bucket), "mean_confidence": sum(p for p,_ in bucket)/len(bucket),
                             "accuracy": sum(y for _,y in bucket)/len(bucket)})
        ece = sum(b["count"] * abs(b["mean_confidence"]-b["accuracy"]) for b in bins) / len(confidence_rows)
        calibration = {"brier_score": brier, "expected_calibration_error_10_bins": ece,
                       "case_count": len(confidence_rows),
                       "warning": "Only valid if confidence values have a consistent probability interpretation."}
    return {
        "status": "evaluated_adjudicated_cases",
        "dataset_type": "real_adjudicated" if real_adjudicated else "mixed_or_synthetic",
        "evaluation_scope": "doi_heldout_test" if heldout_test_valid else "adjudicated_pilot_not_heldout",
        "heldout_test_validation": {"valid": heldout_test_valid, "reason": heldout_reason},
        "scientific_acceptance_eligible": bool(
            real_adjudicated and heldout_test_valid and reviewer_complete
            and reviewer_agreement_reported and grounding_complete
            and calibration is not None and len(confidence_rows) == len(usable)
        ),
        "reviewer_count_requirement_met": reviewer_complete,
        "reviewer_agreement_reported": reviewer_agreement_reported,
        "grounding_complete": grounding_complete,
        "calibration_complete": bool(calibration is not None and len(confidence_rows) == len(usable)),
        "case_count": len(usable), "accuracy": correct / len(usable), "macro_f1": macro_f1,
        "per_class": per_class, "confusion_matrix": matrix,
        "false_causal_upgrade_rate": false_upgrades / noncausal_gold_count if noncausal_gold_count else None,
        "noncausal_gold_case_count": noncausal_gold_count,
        "false_causal_upgrade_count": false_upgrades,
        "calibration": calibration,
        "grounding": {
            "invalid_evidence_reference_rate": sum(
                row.get("reason") in {"unknown_evidence_id", "source_hash_missing_or_malformed",
                                      "claim_source_hash_missing_or_malformed", "source_hash_mismatch",
                                      "page_locator_mismatch", "character_start_mismatch", "character_end_mismatch",
                                      "source_doi_missing", "source_doi_mismatch"}
                for row in provenance_checks
            ) / len(usable),
            "exact_quote_failure_rate": sum(row.get("reason") == "exact_quote_not_found" for row in provenance_checks) / len(usable),
            "provenance_valid_rate": sum(row.get("valid") is True for row in provenance_checks) / len(usable),
            "case_checks": provenance_checks,
        },
        "limitations": [
            "Metrics describe only the adjudicated cases supplied; they do not imply corpus-wide accuracy.",
            "Synthetic fixtures are software tests, not scientific validation.",
            "Confidence calibration is omitted when no consistently interpreted probabilities are supplied.",
        ],
    }


def adjudicate_reviewer_labels(
    reviews: list[dict[str, Any]], *, adjudications: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Reconcile two distinct reviewers and retain explicit qualification/independence attestations."""
    by_case: dict[str, dict[str, str]] = defaultdict(dict)
    metadata: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in reviews:
        if not isinstance(row, dict):
            continue
        case_id, reviewer, label = (str(row.get(k) or "").strip() for k in ("case_id", "reviewer_id", "label"))
        if case_id and reviewer and label:
            if reviewer in by_case[case_id] and by_case[case_id][reviewer] != label:
                raise ValueError("a reviewer cannot submit conflicting labels for one case")
            by_case[case_id][reviewer] = label
            meta = {
                "qualified_expert": row.get("qualified_expert") is True,
                "independence_attested": row.get("independence_attested") is True,
                "conflict_of_interest_declared": row.get("conflict_of_interest_declared") is True,
            }
            if reviewer in metadata[case_id] and metadata[case_id][reviewer] != meta:
                raise ValueError("reviewer attestations must be consistent across one case")
            metadata[case_id][reviewer] = meta
    rows, unresolved = [], []
    for case_id, votes in sorted(by_case.items()):
        if len(votes) < 2:
            unresolved.append({"case_id": case_id, "reason": "fewer_than_two_independent_reviewers"})
            continue
        unique = set(votes.values())
        adjudicator_raw = (adjudications or {}).get(case_id)
        adjudicator = ""
        adjudicator_id = None
        if isinstance(adjudicator_raw, dict):
            candidate_label = str(adjudicator_raw.get("label") or "").strip()
            candidate_id = str(adjudicator_raw.get("reviewer_id") or "").strip()
            attestations_valid = all(adjudicator_raw.get(key) is True for key in (
                "qualified_expert", "independence_attested", "conflict_of_interest_declared"
            ))
            if candidate_label and candidate_id and candidate_id not in votes and attestations_valid:
                adjudicator = candidate_label
                adjudicator_id = candidate_id
                metadata[case_id][adjudicator_id] = {
                    "qualified_expert": True,
                    "independence_attested": True,
                    "conflict_of_interest_declared": True,
                }
            else:
                adjudicator = ""
        else:
            # A bare label is not evidence of an independent third reviewer.
            adjudicator = ""
        if len(unique) == 1:
            gold, status = next(iter(unique)), "adjudicated"
        elif adjudicator:
            gold, status = adjudicator, "adjudicated_by_third_reviewer"
        else:
            unresolved.append({"case_id": case_id, "reason": "reviewer_disagreement_requires_adjudication",
                               "reviewer_labels": dict(votes)})
            continue
        reviewer_meta = list(metadata[case_id].values())
        qualification_recorded = len(reviewer_meta) >= 2 and all(x["qualified_expert"] for x in reviewer_meta)
        independence_attested = len(reviewer_meta) >= 2 and all(x["independence_attested"] for x in reviewer_meta)
        coi_declared = len(reviewer_meta) >= 2 and all(x["conflict_of_interest_declared"] for x in reviewer_meta)
        rows.append({
            "case_id": case_id, "gold_label": gold, "reviewer_labels": dict(votes),
            "reviewer_ids": sorted(metadata[case_id]), "reviewer_count": len(metadata[case_id]),
            "adjudication_status": status,
            "reviewer_qualification_recorded": qualification_recorded,
            "reviewer_independence_attested": independence_attested,
            "conflict_of_interest_declared": coi_declared,
            "reviewer_attestations": metadata[case_id],
        })
    # Pairwise agreement supports multiple reviewers while retaining case-level overlap counts.
    reviewer_ids = sorted({reviewer for votes in by_case.values() for reviewer in votes})
    pairwise = []
    paired_cases: set[str] = set()
    for index, reviewer_a in enumerate(reviewer_ids):
        for reviewer_b in reviewer_ids[index + 1:]:
            paired = [
                (case_id, votes[reviewer_a], votes[reviewer_b])
                for case_id, votes in by_case.items()
                if reviewer_a in votes and reviewer_b in votes
            ]
            if not paired:
                continue
            paired_cases.update(case_id for case_id, _, _ in paired)
            observed = sum(label_a == label_b for _, label_a, label_b in paired) / len(paired)
            labels = set(label for _, label_a, label_b in paired for label in (label_a, label_b))
            marginal_a = {label: sum(label_a == label for _, label_a, _ in paired) / len(paired) for label in labels}
            marginal_b = {label: sum(label_b == label for _, _, label_b in paired) / len(paired) for label in labels}
            expected = sum(marginal_a[label] * marginal_b[label] for label in labels)
            pair_kappa = ((observed - expected) / (1 - expected) if expected < 1
                          else (1.0 if observed == 1 else None))
            pairwise.append({
                "reviewer_a": reviewer_a, "reviewer_b": reviewer_b,
                "paired_case_count": len(paired), "observed_agreement": observed,
                "cohen_kappa": pair_kappa,
            })
    total_pairs = sum(row["paired_case_count"] for row in pairwise)
    observed_agreement = (
        sum(row["observed_agreement"] * row["paired_case_count"] for row in pairwise) / total_pairs
        if total_pairs else None
    )
    defined_kappas = [row for row in pairwise if row["cohen_kappa"] is not None]
    mean_pairwise_kappa = (
        sum(row["cohen_kappa"] * row["paired_case_count"] for row in defined_kappas)
        / sum(row["paired_case_count"] for row in defined_kappas)
        if defined_kappas else None
    )
    agreement_method = "mean_pairwise_cohen_kappa" if len(reviewer_ids) > 2 else "cohen_kappa"
    return {"adjudicated": rows, "unresolved": unresolved,
            "reviewer_agreement": {"cohen_kappa": mean_pairwise_kappa, "observed_agreement": observed_agreement,
                                   "paired_case_count": len(paired_cases), "reviewer_pair_count": len(pairwise),
                                   "method": agreement_method, "pairwise": pairwise},
            "limitations": ["Reviewer agreement is not a substitute for reviewer qualifications or adjudication.",
                            "Blinding and conflict-of-interest controls must be managed by the evaluation protocol."]}
