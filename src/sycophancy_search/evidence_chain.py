"""Deterministic evidence-chain and semantic-drift gates for Formidable.

Regression hardening: preserve precise failure reasons for source completeness and mismatch.

These checks validate supplied annotations and source locators. They do not infer
meaning from prose or certify that a reviewer/model annotation is scientifically true.
"""
from __future__ import annotations

from hashlib import sha256
import math
import re
from typing import Any

RELATIONSHIPS = frozenset({"supports", "contradicts", "contextualizes", "uncertain"})
SEMANTIC_FIELDS = (
    "population", "intervention", "comparator", "outcome", "timeframe",
    "study_design", "direction", "polarity", "causal_status",
    "effect_value", "effect_unit", "confidence_interval",
)
CAUSAL_STRENGTH = {
    "unknown": 0, "hypothesis": 1, "association": 2,
    "predictive": 2, "causal": 3, "randomized_causal_estimate": 4,
}
POLARITY = frozenset({"positive", "negative", "null", "mixed", "not_reported"})
DIRECTIONS = frozenset({"a_to_b", "b_to_a", "bidirectional", "not_applicable", "unknown"})


def _doi(value: Any) -> str:
    value = str(value or "").strip().casefold()
    value = re.sub(r"^https?://(dx\.)?doi\.org/", "", value)
    return value.rstrip(" .;,)")


def _valid_hash(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def verify_evidence_span(evidence: Any) -> dict[str, Any]:
    """Verify exact quote, content hash and optional page offsets for one source span."""
    if not isinstance(evidence, dict):
        return {"valid": False, "reason": "evidence_not_object"}
    quote = evidence.get("exact_quote", evidence.get("quote"))
    text = evidence.get("source_text", evidence.get("passage"))
    if not isinstance(quote, str) or not quote.strip():
        return {"valid": False, "reason": "quote_missing"}
    if not isinstance(text, str) or not text:
        return {"valid": False, "reason": "source_text_missing"}
    if quote not in text:
        return {"valid": False, "reason": "quote_not_exact"}
    digest = evidence.get("page_text_sha256") or evidence.get("passage_sha256")
    if digest is not None:
        if not _valid_hash(digest):
            return {"valid": False, "reason": "source_text_hash_malformed"}
        if sha256(text.encode("utf-8")).hexdigest() != digest:
            return {"valid": False, "reason": "source_text_hash_mismatch"}
    start, end = evidence.get("quote_start_char"), evidence.get("quote_end_char")
    if start is not None or end is not None:
        if (isinstance(start, bool) or not isinstance(start, int) or start < 0
                or isinstance(end, bool) or not isinstance(end, int) or end <= start):
            return {"valid": False, "reason": "offsets_invalid"}
        if text[start:end] != quote:
            return {"valid": False, "reason": "offset_quote_mismatch"}
    page = evidence.get("page")
    if page is not None and (isinstance(page, bool) or not isinstance(page, int) or page < 1):
        return {"valid": False, "reason": "page_invalid"}
    return {"valid": True, "reason": "exact_source_span_verified",
            "quote_start_char": start if start is not None else text.find(quote),
            "quote_end_char": end if end is not None else text.find(quote) + len(quote)}


def validate_attribution_path(
    path: Any, claims: Any, evidence_by_id: Any
) -> dict[str, Any]:
    """Validate a multi-hop claim path without treating graph connectivity as proof."""
    if not isinstance(path, dict) or not isinstance(claims, dict) or not isinstance(evidence_by_id, dict):
        return {"valid": False, "reason": "invalid_input_shape"}
    start, end = path.get("start_claim_id"), path.get("end_claim_id")
    steps = path.get("steps")
    if not isinstance(start, str) or not start or not isinstance(end, str) or not end:
        return {"valid": False, "reason": "path_endpoints_missing"}
    if not isinstance(steps, list) or not steps:
        return {"valid": False, "reason": "path_steps_missing"}
    if start not in claims or end not in claims:
        return {"valid": False, "reason": "unknown_path_endpoint"}
    cursor = start
    verified = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            return {"valid": False, "reason": "step_not_object", "step": index}
        source_claim, target_claim = step.get("from_claim_id"), step.get("to_claim_id")
        evidence_id = step.get("evidence_id")
        relation = step.get("relationship")
        if source_claim != cursor:
            return {"valid": False, "reason": "disconnected_path", "step": index}
        if source_claim not in claims or target_claim not in claims:
            return {"valid": False, "reason": "unknown_claim_in_path", "step": index}
        if relation not in RELATIONSHIPS:
            return {"valid": False, "reason": "invalid_relationship_label", "step": index}
        evidence = evidence_by_id.get(evidence_id)
        if not isinstance(evidence, dict):
            return {"valid": False, "reason": "unknown_evidence_id", "step": index}
        span = verify_evidence_span(evidence)
        if not span["valid"]:
            return {"valid": False, "reason": "evidence_span_invalid", "step": index,
                    "evidence_reason": span["reason"]}
        if target_claim not in (evidence.get("attributed_claim_ids") or []):
            return {"valid": False, "reason": "evidence_not_attributed_to_target_claim", "step": index}
        if evidence.get("review_status") != "reviewed":
            return {"valid": False, "reason": "evidence_not_reviewed", "step": index}
        if evidence.get("reviewed_relationship") != relation:
            return {"valid": False, "reason": "relationship_not_reviewed_or_mismatched", "step": index}
        verified.append({"step": index, "evidence_id": evidence_id, "relationship": relation,
                         "source_span": span})
        cursor = target_claim
    if cursor != end:
        return {"valid": False, "reason": "path_does_not_reach_endpoint"}
    return {"valid": True, "reason": "path_connected_and_spans_verified",
            "start_claim_id": start, "end_claim_id": end, "hop_count": len(steps),
            "verified_steps": verified,
            "warning": "A verified path establishes traceability, not causal validity or scientific truth."}


def _same_value(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        if not math.isfinite(float(left)) or not math.isfinite(float(right)):
            return False
        return math.isclose(float(left), float(right), rel_tol=1e-9, abs_tol=1e-12)
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        return list(left) == list(right)
    if isinstance(left, str) and isinstance(right, str):
        return " ".join(left.casefold().split()) == " ".join(right.casefold().split())
    return left == right


def validate_synthesis_assertion(assertion: Any, evidence_by_id: Any) -> dict[str, Any]:
    """Reject structured semantic drift against explicitly reviewed source annotations.

    Every semantic fact is required to be reviewer-annotated on the cited evidence.
    This is a deterministic consistency gate, not an NLP entailment model.
    """
    if not isinstance(assertion, dict) or not isinstance(evidence_by_id, dict):
        return {"valid": False, "reason": "invalid_input_shape"}
    refs = assertion.get("evidence_ids")
    if not isinstance(refs, list) or not refs:
        return {"valid": False, "reason": "evidence_ids_missing"}
    sources = []
    for evidence_id in refs:
        source = evidence_by_id.get(evidence_id)
        if not isinstance(source, dict):
            return {"valid": False, "reason": "unknown_evidence_id", "evidence_id": evidence_id}
        span = verify_evidence_span(source)
        if not span["valid"]:
            return {"valid": False, "reason": "evidence_span_invalid",
                    "evidence_id": evidence_id, "evidence_reason": span["reason"]}
        if source.get("review_status") != "reviewed":
            return {"valid": False, "reason": "source_semantics_not_reviewed",
                    "evidence_id": evidence_id}
        facts = source.get("semantic_facts")
        if not isinstance(facts, dict):
            return {"valid": False, "reason": "source_semantic_facts_missing",
                    "evidence_id": evidence_id}
        sources.append((evidence_id, facts))
    proposed = assertion.get("semantic_facts")
    if not isinstance(proposed, dict) or not proposed:
        return {"valid": False, "reason": "assertion_semantic_facts_missing"}
    unknown_fields = sorted(set(proposed) - set(SEMANTIC_FIELDS))
    if unknown_fields:
        return {"valid": False, "reason": "unknown_semantic_fields", "fields": unknown_fields}
    for field in SEMANTIC_FIELDS:
        if field not in proposed:
            continue
        source_values = [facts.get(field) for _, facts in sources if field in facts]
        if not source_values:
            return {"valid": False, "reason": "source_field_unannotated", "field": field}
        if len(source_values) != len(sources):
            return {"valid": False, "reason": "source_field_unannotated_or_incomplete", "field": field}
        if field == "causal_status":
            proposed_level = CAUSAL_STRENGTH.get(str(proposed[field]), -1)
            source_levels = [CAUSAL_STRENGTH.get(str(value), -1) for value in source_values]
            if proposed_level < 0 or any(level < 0 for level in source_levels):
                return {"valid": False, "reason": "causal_status_unknown", "field": field}
            if any(proposed_level > level for level in source_levels):
                return {"valid": False, "reason": "causal_strength_upgrade", "field": field}
        elif field == "direction" and proposed[field] not in DIRECTIONS:
            return {"valid": False, "reason": "direction_invalid", "field": field}
        elif field == "polarity" and proposed[field] not in POLARITY:
            return {"valid": False, "reason": "polarity_invalid", "field": field}
        else:
            # Keep source disagreement distinct from a synthesis mismatch. A single
            # cited source cannot constitute disagreement between sources.
            if any(not _same_value(source_values[0], value) for value in source_values[1:]):
                return {"valid": False, "reason": "semantic_field_mismatch_or_source_disagreement",
                        "field": field, "source_values": source_values}
            if not _same_value(proposed[field], source_values[0]):
                return {"valid": False, "reason": "semantic_field_mismatch", "field": field,
                        "source_values": source_values}
    return {"valid": True, "reason": "structured_semantics_consistent_with_reviewed_sources",
            "evidence_ids": list(dict.fromkeys(refs)),
            "checked_fields": [field for field in SEMANTIC_FIELDS if field in proposed],
            "warning": "Structured consistency is not natural-language entailment or independent scientific validation."}
