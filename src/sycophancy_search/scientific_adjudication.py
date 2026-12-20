"""Deterministic contracts and guardrails for scientific evidence adjudication.

This module complements evidence_intelligence, causal_ingestion and
disagreement_engine. It does not replace a scientific verifier: it validates
provenance, makes causal language conservative, and diagnoses scope mismatch.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
import hashlib
import re
from typing import Any, Mapping


class EvidenceRelation(StrEnum):
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    NEUTRAL = "neutral"
    INSUFFICIENT = "insufficient"


class CausalStrength(StrEnum):
    DIRECT_INTERVENTIONAL = "direct_interventional"
    QUASI_EXPERIMENTAL = "quasi_experimental"
    OBSERVATIONAL_CAUSAL_ESTIMATE = "observational_causal_estimate"
    ASSOCIATION = "association"
    MECHANISTIC = "mechanistic"
    HYPOTHESIS = "hypothesis"
    UNCLEAR = "unclear"


class CoverageStatus(StrEnum):
    NOT_SEARCHED = "not_searched"
    NOT_FOUND = "not_found"
    NOT_ASSESSED = "not_assessed"
    ASSESSED_FOUND = "assessed_found"
    ASSESSED_NONE = "assessed_none"


_SCOPE_FIELDS = (
    "population", "exposure", "comparator", "outcome", "timeframe",
    "study_design", "measurement", "estimand",
)
_CAUSAL_ALIASES = {
    "direct_causal": CausalStrength.DIRECT_INTERVENTIONAL,
    "randomized_trial": CausalStrength.DIRECT_INTERVENTIONAL,
    "interventional": CausalStrength.DIRECT_INTERVENTIONAL,
    "quasi_experimental": CausalStrength.QUASI_EXPERIMENTAL,
    "natural_experiment": CausalStrength.QUASI_EXPERIMENTAL,
    "observational_causal_estimate": CausalStrength.OBSERVATIONAL_CAUSAL_ESTIMATE,
    "association_correlation": CausalStrength.ASSOCIATION,
    "association": CausalStrength.ASSOCIATION,
    "mechanistic": CausalStrength.MECHANISTIC,
    "hypothesis_speculation": CausalStrength.HYPOTHESIS,
    "insufficient_or_ambiguous": CausalStrength.UNCLEAR,
}
_UNKNOWN = {"", "unknown", "not reported", "not assessed", "n/a", "none"}


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _known(value: Any) -> bool:
    return _clean(value).casefold() not in _UNKNOWN


@dataclass(frozen=True)
class ResearchQuestionSpec:
    question_id: str
    question: str
    subquestions: tuple[str, ...] = ()
    population: str = "unknown"
    exposure: str = "unknown"
    comparator: str = "unknown"
    outcomes: tuple[str, ...] = ()
    timeframe: str = "unknown"
    study_designs: tuple[str, ...] = ()
    intent: str = "exploratory"

    def __post_init__(self) -> None:
        if not _clean(self.question_id) or not _clean(self.question):
            raise ValueError("question_id and question are required")
        if self.intent not in {"causal", "associational", "descriptive", "exploratory", "theoretical"}:
            raise ValueError("unsupported research question intent")


@dataclass(frozen=True)
class EvidenceUnit:
    evidence_id: str
    paper_id: str
    text: str
    quote: str
    source: str = ""
    doi: str = ""
    page: int | None = None
    section: str = ""
    access_level: str = "unknown"
    source_sha256: str = ""
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, row: Mapping[str, Any]) -> "EvidenceUnit":
        if not isinstance(row, Mapping):
            raise ValueError("evidence unit must be a mapping")
        text = row.get("text")
        quote = row.get("quote") or row.get("exact_quote")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("evidence text is required")
        if not isinstance(quote, str) or not quote.strip():
            raise ValueError("exact quote is required")
        evidence_id = _clean(row.get("evidence_id") or row.get("chunk_id"))
        paper_id = _clean(row.get("paper_id"))
        if not evidence_id or not paper_id:
            raise ValueError("evidence_id and paper_id are required")
        if quote not in text:
            raise ValueError("exact quote does not occur in supplied evidence text")
        page = row.get("page")
        if page is not None and (isinstance(page, bool) or not isinstance(page, int) or page < 1):
            raise ValueError("page must be a positive integer")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        supplied = _clean(row.get("source_sha256") or row.get("document_sha256"))
        if supplied and not re.fullmatch(r"[0-9a-fA-F]{64}", supplied):
            raise ValueError("source_sha256 must be a 64-character hexadecimal digest")
        return cls(
            evidence_id=evidence_id, paper_id=paper_id, text=text, quote=quote,
            source=_clean(row.get("source") or row.get("url")),
            doi=_clean(row.get("doi")), page=page,
            section=_clean(row.get("section")), access_level=_clean(row.get("access_level") or "unknown"),
            source_sha256=supplied.lower() if supplied else digest,
            metadata=dict(row.get("metadata") or {}),
        )


def validate_relation_result(
    result: Mapping[str, Any], evidence: EvidenceUnit
) -> dict[str, Any]:
    """Validate a verifier's relation and evidence attribution; no semantic claim is made."""
    if not isinstance(result, Mapping):
        raise ValueError("verifier result must be a mapping")
    relation = _clean(result.get("relation")).casefold()
    if relation not in {item.value for item in EvidenceRelation}:
        raise ValueError("invalid evidence relation")
    ids = result.get("evidence_ids")
    if not isinstance(ids, list) or ids != [evidence.evidence_id]:
        raise ValueError("verifier must cite exactly the supplied evidence ID")
    confidence = result.get("confidence")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
        raise ValueError("confidence must be numeric and within [0, 1]")
    rationale = _clean(result.get("rationale"))
    if not rationale:
        raise ValueError("verifier rationale is required")
    quote = result.get("quote") or result.get("exact_quote")
    if quote is not None and quote != evidence.quote:
        raise ValueError("verifier quote differs from the validated source quote")
    return {
        "relation": relation, "evidence_ids": ids, "paper_id": evidence.paper_id,
        "confidence": float(confidence), "rationale": rationale[:1200],
        "quote": evidence.quote, "source_sha256": evidence.source_sha256,
        "status": "validated_attribution_not_scientific_truth",
    }


def classify_causal_strength(
    relationship_type: str,
    *,
    study_design: str = "unknown",
    hedging: bool = False,
    negation: bool = False,
    reverse_direction: bool = False,
) -> dict[str, Any]:
    """Map extracted language to a conservative tier; never infer design from rhetoric."""
    raw = _clean(relationship_type).casefold()
    candidate = _CAUSAL_ALIASES.get(raw, CausalStrength.UNCLEAR)
    design = _clean(study_design).casefold()
    reasons: list[str] = []
    if negation:
        reasons.append("negated_relationship")
    if reverse_direction:
        reasons.append("reverse_direction_detected")
    if hedging:
        reasons.append("hedged_claim")
    if candidate == CausalStrength.DIRECT_INTERVENTIONAL and not any(
        marker in design for marker in ("random", "trial", "intervention", "controlled")
    ):
        candidate = CausalStrength.UNCLEAR
        reasons.append("interventional_label_without_design_support")
    if candidate in {CausalStrength.DIRECT_INTERVENTIONAL, CausalStrength.QUASI_EXPERIMENTAL,
                     CausalStrength.OBSERVATIONAL_CAUSAL_ESTIMATE} and (hedging or negation or reverse_direction):
        candidate = CausalStrength.UNCLEAR
        reasons.append("causal_direction_or_certainty_not_established")
    if candidate == CausalStrength.ASSOCIATION:
        reasons.append("association_is_not_causal_identification")
    if candidate == CausalStrength.HYPOTHESIS:
        reasons.append("hypothesis_is_not_empirical_causal_evidence")
    return {
        "causal_strength": candidate.value,
        "causal_eligible_for_directional_synthesis": candidate in {
            CausalStrength.DIRECT_INTERVENTIONAL,
            CausalStrength.QUASI_EXPERIMENTAL,
            CausalStrength.OBSERVATIONAL_CAUSAL_ESTIMATE,
        },
        "reasons": reasons,
        "study_design": study_design,
        "status": "design_and_context_review_required",
    }


def compare_scope(left: Mapping[str, Any], right: Mapping[str, Any]) -> dict[str, Any]:
    """Compare estimand-defining dimensions before a contradiction label is considered."""
    differences: list[dict[str, str]] = []
    unknown: list[str] = []
    matched: list[str] = []
    for field_name in _SCOPE_FIELDS:
        a, b = _clean(left.get(field_name)), _clean(right.get(field_name))
        if not _known(a) or not _known(b):
            unknown.append(field_name)
        elif a.casefold() == b.casefold():
            matched.append(field_name)
        else:
            differences.append({"dimension": field_name, "left": a, "right": b})
    if differences:
        classification = "not_comparable" if any(
            d["dimension"] in {"outcome", "measurement", "estimand"} for d in differences
        ) else "contextual_heterogeneity"
    elif unknown:
        classification = "insufficient_context"
    else:
        classification = "scope_aligned_candidate"
    return {
        "classification": classification, "matched_dimensions": matched,
        "unknown_dimensions": unknown, "differences": differences,
        "direct_contradiction_permitted": classification == "scope_aligned_candidate",
        "warning": "Scope alignment is necessary but not sufficient to establish a contradiction.",
    }


def coverage_status(*, searched: bool, candidates_found: bool, assessed: bool) -> str:
    """Keep absence, non-search and pending adjudication distinct."""
    if not searched:
        return CoverageStatus.NOT_SEARCHED.value
    if not candidates_found:
        return CoverageStatus.NOT_FOUND.value
    if not assessed:
        return CoverageStatus.NOT_ASSESSED.value
    return CoverageStatus.ASSESSED_FOUND.value


def evidence_unit_to_dict(unit: EvidenceUnit) -> dict[str, Any]:
    return asdict(unit)
