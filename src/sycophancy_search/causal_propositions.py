"""Causal proposition primitives for evidence-grounded scholarly retrieval.

This module intentionally separates (1) source-grounded extraction records,
(2) deterministic integrity checks, and (3) semantic interpretation supplied by
an optional LLM adapter. It does not claim to prove causality from prose.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import hashlib
import math
import re
from typing import Any, Iterable


class RelationshipType(str, Enum):
    DIRECT_CAUSAL = "direct_causal"
    EMPIRICAL_EFFECT = "empirical_effect"
    ASSOCIATION = "association_correlation"
    NULL_EFFECT = "null_no_effect"
    HYPOTHESIS = "hypothesis_speculation"
    REVERSE_DIRECTION = "reverse_direction"
    INSUFFICIENT = "insufficient_or_ambiguous"


class EvidenceTier(str, Enum):
    DIRECT_MECHANISM = "tier_1_direct_mechanism"
    STRONG_EMPIRICAL = "tier_2_strong_empirical"
    EXPLORATORY = "tier_3_correlational_exploratory"
    UNASSESSED = "unassessed"


@dataclass(frozen=True)
class SourceSpan:
    paper_id: str
    source_field: str
    quote: str
    page_start: int | None = None
    page_end: int | None = None
    char_start: int | None = None
    char_end: int | None = None
    source_sha256: str | None = None

    def __post_init__(self) -> None:
        if not self.paper_id.strip() or not self.source_field.strip():
            raise ValueError("paper_id and source_field are required")
        if not self.quote.strip():
            raise ValueError("source quote cannot be empty")
        if self.char_start is not None and self.char_start < 0:
            raise ValueError("char_start cannot be negative")
        if self.char_end is not None and self.char_end < 0:
            raise ValueError("char_end cannot be negative")
        if self.char_start is not None and self.char_end is not None and self.char_end < self.char_start:
            raise ValueError("char_end cannot precede char_start")


@dataclass(frozen=True)
class CausalProposition:
    proposition_id: str
    cause: str
    relationship: str
    effect: str
    normalized_text: str
    relationship_type: RelationshipType
    evidence_tier: EvidenceTier
    source: SourceSpan
    caveats: tuple[str, ...] = ()
    extraction_model: str | None = None
    extraction_version: str = "causal-proposition-v1"

    def __post_init__(self) -> None:
        if not self.proposition_id.strip():
            raise ValueError("proposition_id is required")
        if not all(x.strip() for x in (self.cause, self.relationship, self.effect, self.normalized_text)):
            raise ValueError("cause, relationship, effect and normalized_text are required")


@dataclass(frozen=True)
class StudyProfile:
    study_design: str = "unknown"
    sample_size: int | None = None
    geographic_scope: str = "unknown"
    external_validation: str = "unknown"
    population: str = "unknown"
    outcome: str = "unknown"
    intervention_or_exposure: str = "unknown"
    comparator: str = "unknown"
    timeframe: str = "unknown"
    limitations: tuple[str, ...] = ()
    year: int | None = None

    def __post_init__(self) -> None:
        if self.sample_size is not None and (isinstance(self.sample_size, bool) or self.sample_size < 0):
            raise ValueError("sample_size must be a non-negative integer or None")
        if self.year is not None and (isinstance(self.year, bool) or self.year < 0):
            raise ValueError("year must be a non-negative integer or None")


@dataclass(frozen=True)
class GatekeeperAssessment:
    relationship_type: RelationshipType
    evidence_tier: EvidenceTier
    hedging_detected: bool
    negation_detected: bool
    reverse_direction_detected: bool
    statistical_anchors: tuple[str, ...] = ()
    caveats: tuple[str, ...] = ()
    reasoning: str = ""
    model_name: str | None = None
    schema_version: str = "causal-gatekeeper-v1"


def validate_source_span(span: SourceSpan, source_text: str) -> dict[str, Any]:
    """Verify exact quotation and optional offsets against the supplied source field."""
    if not isinstance(source_text, str):
        raise TypeError("source_text must be a string")
    start = source_text.find(span.quote)
    if start < 0:
        return {"valid": False, "reason": "exact_quote_not_found", "char_start": None, "char_end": None}
    end = start + len(span.quote)
    if span.char_start is not None and span.char_start != start:
        return {"valid": False, "reason": "char_start_mismatch", "char_start": start, "char_end": end}
    if span.char_end is not None and span.char_end != end:
        return {"valid": False, "reason": "char_end_mismatch", "char_start": start, "char_end": end}
    return {"valid": True, "reason": "exact_match", "char_start": start, "char_end": end,
            "quote_sha256": hashlib.sha256(span.quote.encode("utf-8")).hexdigest()}


def validate_proposition(proposition: CausalProposition, source_text: str) -> dict[str, Any]:
    span_check = validate_source_span(proposition.source, source_text)
    if not span_check["valid"]:
        return {"valid": False, "errors": [span_check["reason"]], "source_validation": span_check}
    if proposition.source.source_sha256:
        actual = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
        if actual != proposition.source.source_sha256:
            return {"valid": False, "errors": ["source_sha256_mismatch"], "source_validation": span_check}
    return {"valid": True, "errors": [], "source_validation": span_check,
            "proposition_id": proposition.proposition_id}


# Lexical cue sets for classify_relationship_text. They were developed on a
# fixed 60% training split of the Yu et al. (2019) PubMed causal-language corpus
# and checked once on the held-out 40% (benchmark/expert_labelled_validation.py,
# docs/EXPERT_LABELLED_VALIDATION.md). They describe how a sentence words a
# relationship; they do not establish that the relationship is valid.
_NEGATED_CAUSAL = re.compile(
    r"\b(?:does not|do not|did not|will not|would not|cannot|can't|doesn't|don't|didn't|was not|were not|"
    r"is not|are not|has not|have not)\s+(?:significantly |substantially |further |appear to |seem to )?"
    r"(?:cause|affect|increase|reduce|decrease|prevent|trigger|induce|improve|influence|alter|change|lower|differ)\b|"
    r"\bnot\s+(?:cause|caused|causing|increase|increased|reduce|reduced|affect|affected|improve|improved)\b")
_NULL_FINDING = re.compile(
    r"\b(no (?:significant |statistically significant |clear |measurable )?(?:effect|association|difference|"
    r"relationship|correlation|impact|benefit|change)s?|not (?:significantly )?associated|"
    r"failed to (?:increase|reduce|change|improve|show)|no causal effect|did not differ|"
    r"was not (?:significantly )?(?:associated|related|correlated))\b")
_RECOMMENDATION = re.compile(
    r"\b(should|needs? to|needed|need for|must|warrants?|recommend\w*|further (?:stud|research|investig|trials?|work)\w*|"
    r"future (?:stud|research)\w*|are required|is required|is warranted|merits?)\b")
_REPORTED_FINDING = re.compile(r"\b(we found|were found|was found|showed|demonstrated|observed|identified)\b")
_ASSOCIATION = re.compile(
    r"\b(associated with|association|correlat\w*|co-occurr\w*|moved in tandem|linked (?:to|with)|link between|"
    r"related to|relationship (?:between|with)|predict(?:s|ed|ive|or|ors)?\b|risk factors?|"
    r"(?:higher|greater|lower|increased|reduced|elevated|decreased|excess) (?:\w+ )?risks?|(?:odds|hazard) ratio|"
    r"(?:significantly |considerably |markedly |slightly )?(?:higher|lower|greater|smaller|larger|more|less|fewer)\b"
    r"(?: \S+){0,4} (?:in|among|than|for) |highly prevalent|(?:more|less) prevalent|prevalence of|"
    r"differ(?:ed|s)? (?:significantly |between|by|according)|differences? (?:between|in)|"
    r"varied (?:significantly )?(?:according|by|with|across)|vary across|"
    r"at (?:higher |increased |greater )?risk|independent(?:ly)? (?:predictor|risk|associated|related))")
_EXPLICIT_ASSOCIATION = re.compile(
    r"\b(associat\w*|correlat\w*|linked|link between|relationship|predict\w*|odds|hazard ratio)\b")
_HEDGE = re.compile(
    r"\b(may|might|could|possibl\w*|potential(?:ly)?|appears? to|appeared to|seems? to|seemed to|likely|"
    r"probabl\w*|hypothes\w+|speculat\w*|cannot rule out|warrants further investigation)\b")
_EXPLICIT_HYPOTHESIS = re.compile(r"\b(hypothes\w+|speculat\w*|cannot rule out|warrants further investigation)\b")
_CAUSAL = re.compile(
    r"\b(caus(?:e|es|ed|ing|al role)|induc(?:e|es|ed|ing)|trigger(?:s|ed|ing)?|leads? to|led to|"
    r"result(?:s|ed|ing)? in|inhibit(?:s|ed)?|prevent(?:s|ed)|increas(?:e|es|ed) (?:the )?(?!risk)|"
    r"reduc(?:e|es|ed)|decreas(?:e|es|ed)|improv(?:e|es|ed)|contribut(?:e|es|ed) to|influenc(?:e|es|ed)|"
    r"impair(?:s|ed)?|affect(?:s|ed)|impact(?:s|ed)? on|has an impact|effective (?:in|for|at|to)|"
    r"(?:is|are|was|were) effective|(?:beneficial|protective|adverse|detrimental) effects?|effects? (?:of|on)|"
    r"benefi(?:t|ts|ted|cial)|protect(?:s|ed) against|promot(?:e|es|ed)|enhanc(?:e|es|ed)|efficacious|"
    r"efficacy of|protective|help(?:s|ed)? (?:to )?\w+|plays? an? role|play(?:s|ed)? a role|"
    r"(?:is|are|was|were) (?:safe and )?effective|well tolerated|attenuat(?:e|es|ed)|"
    r"plays? an? (?:causal|key|major|important|central|significant|critical) role|produc(?:e|es|ed)|"
    r"elevat(?:e|es|ed)|(?:has|have|had) an? (?:\w+ )?role|involved in|predispos\w+|derive[sd]? from|"
    r"promising (?:treatment|therapy|option|agent)|useful (?:agent|treatment|therapy|intervention)|"
    r"lower(?:s|ed)|rais(?:e|es|ed)|alleviat\w+|exacerbat\w+|worsen\w*|restor\w+|normaliz\w+|"
    r"accelerat\w+|delay(?:s|ed))\b")
# Wording that names a causal effect outright; it outranks comparison-only cues
# ("greater reduction in X") but never explicit association wording.
_STRONG_CAUSAL = re.compile(
    r"\b(caus(?:e|es|ed|ing)|result(?:s|ed|ing)? in|contribut(?:e|es|ed) to|leads? to|led to|"
    r"(?:reduc|decreas|lower)(?:e|es|ed|s)? (?:the )?(?:\w+ )?risk|(?:more|less|no more) effective|"
    r"effects? of \w+(?: \w+){0,4} on|beneficial effects?|impact on)\b")


def classify_relationship_text(text: str) -> dict[str, Any]:
    """Conservative lexical triage; semantic adjudication remains an LLM/human task.

    Order of precedence: explicit direction ambiguity, then recommendations and
    future-work statements (which state no finding), then null findings, then
    association, then causal wording (hedged causal wording is a hypothesis).
    A null finding and an association are never converted to causation.
    """
    value = re.sub(r"\s+", " ", str(text or "")).strip().lower()
    if not value:
        return {"relationship_type": RelationshipType.INSUFFICIENT.value,
                "signals": ["empty_text"], "requires_gatekeeper": True}
    reverse_or_direction = bool(re.search(r"\b(reverse causation|reverse causal|bidirectional|reciprocal)\b", value))
    # Negated causal predicates must not be classified as positive causal evidence.
    # Complex scope/double-negation is escalated to the contextual Gatekeeper.
    null = bool(_NEGATED_CAUSAL.search(value) or _NULL_FINDING.search(value))
    recommendation = bool(_RECOMMENDATION.search(value)) and not _REPORTED_FINDING.search(value)
    association = bool(_ASSOCIATION.search(value))
    explicit_association = bool(_EXPLICIT_ASSOCIATION.search(value))
    hypothesis = bool(_HEDGE.search(value))
    causal = bool(_CAUSAL.search(value))
    strong_causal = bool(_STRONG_CAUSAL.search(value))
    signals = []
    if null: signals.append("null_or_negative_finding")
    if association: signals.append("associational_language")
    if hypothesis: signals.append("hedging_or_hypothesis_language")
    if causal: signals.append("causal_or_effect_language")
    if reverse_or_direction: signals.append("explicit_direction_ambiguity")
    if recommendation: signals.append("recommendation_or_future_work")
    if reverse_or_direction:
        kind = RelationshipType.REVERSE_DIRECTION
    elif recommendation:
        kind = RelationshipType.INSUFFICIENT
    elif null:
        kind = RelationshipType.NULL_EFFECT
    elif association and (explicit_association or not strong_causal):
        kind = RelationshipType.ASSOCIATION
    elif causal and hypothesis:
        kind = RelationshipType.HYPOTHESIS
    elif causal:
        kind = RelationshipType.DIRECT_CAUSAL
    elif _EXPLICIT_HYPOTHESIS.search(value):
        kind = RelationshipType.HYPOTHESIS
    else:
        kind = RelationshipType.INSUFFICIENT
    return {"relationship_type": kind.value, "signals": signals,
            "requires_gatekeeper": True,
            "note": "Lexical triage only; does not establish causal validity."}


def study_profile_features(profile: StudyProfile) -> dict[str, Any]:
    """Return transparent, non-aggregated study descriptors; no universal quality score."""
    return {
        "study_design": profile.study_design or "unknown",
        "sample_size": profile.sample_size,
        "geographic_scope": profile.geographic_scope or "unknown",
        "external_validation": profile.external_validation or "unknown",
        "population": profile.population or "unknown",
        "outcome": profile.outcome or "unknown",
        "intervention_or_exposure": profile.intervention_or_exposure or "unknown",
        "comparator": profile.comparator or "unknown",
        "timeframe": profile.timeframe or "unknown",
        "limitations": list(profile.limitations),
        "year": profile.year,
        "assessment_status": "descriptive_profile_not_a_validated_quality_score",
    }


def compare_study_context(a: StudyProfile, b: StudyProfile) -> dict[str, Any]:
    """Assess whether two studies are comparable on the recorded key dimensions."""
    dimensions = ("population", "outcome", "intervention_or_exposure", "comparator", "timeframe", "study_design")
    comparable, unknown, differences = [], [], []
    for key in dimensions:
        av, bv = getattr(a, key), getattr(b, key)
        if av == "unknown" or bv == "unknown" or not av or not bv:
            unknown.append(key)
        elif av.strip().casefold() == bv.strip().casefold():
            comparable.append(key)
        else:
            differences.append({"dimension": key, "study_a": av, "study_b": bv})
    status = "comparable_on_recorded_dimensions" if not unknown and not differences else (
        "context_differs" if differences else "insufficient_context")
    return {"status": status, "matching_dimensions": comparable,
            "unknown_dimensions": unknown, "differences": differences,
            "warning": "Comparability screening is not a formal systematic review or meta-analysis."}


def causal_query_alignment(query_cause: str, query_effect: str, proposition: CausalProposition) -> dict[str, Any]:
    """Compare normalized entities directionally without treating fuzzy similarity as proof."""
    norm = lambda x: re.sub(r"[^a-z0-9]+", " ", x.casefold()).strip()
    qc, qe = norm(query_cause), norm(query_effect)
    pc, pe = norm(proposition.cause), norm(proposition.effect)
    forward = bool(qc and qe and (qc == pc or qc in pc or pc in qc) and (qe == pe or qe in pe or pe in qe))
    reverse = bool(qc and qe and (qc == pe or qc in pe or pe in qc) and (qe == pc or qe in pc or pc in qe))
    if forward and not reverse:
        stance = "direction_aligned"
    elif reverse and not forward:
        stance = "reverse_direction"
    else:
        stance = "entity_alignment_uncertain"
    return {"stance": stance, "query_cause": query_cause, "query_effect": query_effect,
            "proposition_cause": proposition.cause, "proposition_effect": proposition.effect,
            "requires_semantic_review": stance == "entity_alignment_uncertain"}


def proposition_to_dict(proposition: CausalProposition) -> dict[str, Any]:
    """JSON-friendly serialization with stable enum values."""
    data = asdict(proposition)
    data["relationship_type"] = proposition.relationship_type.value
    data["evidence_tier"] = proposition.evidence_tier.value
    return data


def gatekeeper_payload(proposition: CausalProposition, profile: StudyProfile,
                       local_context: str, global_anchor: str,
                       domain_calibration: str = "") -> dict[str, Any]:
    """Build a structured judge packet; the caller supplies an LLM adapter."""
    return {
        "task": "evaluate_claim_without_overstating_causality",
        "proposition": proposition_to_dict(proposition),
        "study_profile": study_profile_features(profile),
        "local_context": local_context,
        "global_anchor": global_anchor,
        "domain_calibration": domain_calibration,
        "required_checks": [
            "causal_vs_associational_language", "directionality", "negation",
            "hedging_and_speculation", "confounding_and_alternative_explanations",
            "population_and_setting_scope", "abstract_and_limitations_consistency",
            "effect_size_and_domain_meaningfulness", "statistical_uncertainty",
        ],
        "policy": [
            "Do not infer causation from association or statistical significance alone.",
            "Do not reject a finding solely because its wording is cautious.",
            "A percentage has no universal importance threshold; assess domain, baseline and uncertainty.",
            "Retain qualified findings with explicit caveats where source evidence supports them.",
            "If context is missing or ambiguous, return insufficient rather than inventing details.",
            "Every verdict must be grounded in the supplied source quotation and context.",
        ],
        "output_schema": {
            "relationship_type": [x.value for x in RelationshipType],
            "evidence_tier": [x.value for x in EvidenceTier],
            "hedging_detected": "boolean",
            "negation_detected": "boolean",
            "reverse_direction_detected": "boolean",
            "statistical_anchors": "array[string]",
            "caveats": "array[string]",
            "reasoning": "string",
        },
    }


def validate_gatekeeper_assessment(data: dict[str, Any]) -> GatekeeperAssessment:
    """Strictly parse a model verdict; reject malformed or unknown enum values."""
    required = {"relationship_type", "evidence_tier", "hedging_detected", "negation_detected",
                "reverse_direction_detected", "statistical_anchors", "caveats", "reasoning"}
    if not isinstance(data, dict) or not required.issubset(data):
        raise ValueError("gatekeeper output is missing required fields")
    for key in ("hedging_detected", "negation_detected", "reverse_direction_detected"):
        if not isinstance(data[key], bool):
            raise ValueError(f"{key} must be boolean")
    for key in ("statistical_anchors", "caveats"):
        if not isinstance(data[key], list) or not all(isinstance(x, str) for x in data[key]):
            raise ValueError(f"{key} must be an array of strings")
    if not isinstance(data["reasoning"], str):
        raise ValueError("reasoning must be a string")
    try:
        relationship = RelationshipType(data["relationship_type"])
        tier = EvidenceTier(data["evidence_tier"])
    except ValueError as exc:
        raise ValueError("unknown relationship_type or evidence_tier") from exc
    return GatekeeperAssessment(relationship, tier, data["hedging_detected"],
        data["negation_detected"], data["reverse_direction_detected"],
        tuple(data["statistical_anchors"]), tuple(data["caveats"]), data["reasoning"],
        data.get("model_name"))


def parse_causal_query(query: str) -> dict[str, str] | None:
    """Parse a deliberately narrow, explicit directional query form.

    Ambiguous natural-language questions return None and receive no deterministic
    directional boost; the cross-encoder/LLM path remains responsible for them.
    """
    value = re.sub(r"\s+", " ", str(query or "")).strip().rstrip("? .!")
    pattern = re.compile(
        r"^(?:does|do|did|can|could|will|would)\s+(.+?)\s+"
        r"(cause|causes|caused|induce|induces|trigger|triggers|lead to|leads to|"
        r"result in|results in|increase|increases|reduce|reduces|prevent|prevents)\s+(.+)$",
        re.IGNORECASE,
    )
    match = pattern.match(value)
    if not match:
        return None
    cause, predicate, effect = (x.strip(" \t,;:") for x in match.groups())
    if not cause or not effect:
        return None
    return {"cause": cause, "relationship": predicate.lower(), "effect": effect}


def causal_claim_alignment_score(query: str, claims: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Score only explicit structured claims; never infer a causal edge from keywords."""
    parsed = parse_causal_query(query)
    if not parsed:
        return {"score": 0.0, "status": "query_not_explicitly_directional",
                "matched_claim_ids": [], "reverse_claim_ids": []}
    q_cause = re.sub(r"[^a-z0-9]+", " ", parsed["cause"].casefold()).strip()
    q_effect = re.sub(r"[^a-z0-9]+", " ", parsed["effect"].casefold()).strip()
    matched, reversed_ids = [], []
    for index, claim in enumerate(claims or []):
        if not isinstance(claim, dict):
            continue
        # New validated extraction records must be causal/effect claims before
        # receiving a directional boost. Associations, nulls, hypotheses and
        # insufficient claims remain searchable but cannot satisfy a causal query.
        claim_type = str(claim.get("relationship_type") or "").casefold()
        if claim_type not in {"direct_causal", "empirical_effect"}:
            continue
        if claim.get("gatekeeper_status") != "model_adjudicated_not_expert_validated":
            continue
        assessment = claim.get("gatekeeper_assessment") or {}
        if any(assessment.get(key) is True for key in (
            "hedging_detected", "negation_detected", "reverse_direction_detected"
        )):
            continue
        cause = re.sub(r"[^a-z0-9]+", " ", str(claim.get("cause") or "").casefold()).strip()
        effect = re.sub(r"[^a-z0-9]+", " ", str(claim.get("effect") or "").casefold()).strip()
        if not cause or not effect:
            continue
        forward = (cause == q_cause or cause in q_cause or q_cause in cause) and (
            effect == q_effect or effect in q_effect or q_effect in effect)
        reverse = (effect == q_cause or effect in q_cause or q_cause in effect) and (
            cause == q_effect or cause in q_effect or q_effect in cause)
        claim_id = str(claim.get("proposition_id") or claim.get("claim_id") or index)
        if forward and not reverse:
            matched.append(claim_id)
        elif reverse and not forward:
            reversed_ids.append(claim_id)
    if matched and reversed_ids:
        return {"score": 0.0, "status": "mixed_directional_evidence",
                "matched_claim_ids": matched, "reverse_claim_ids": reversed_ids}
    if matched:
        return {"score": 1.0, "status": "direction_aligned",
                "matched_claim_ids": matched, "reverse_claim_ids": []}
    if reversed_ids:
        return {"score": -1.0, "status": "reverse_direction_only",
                "matched_claim_ids": [], "reverse_claim_ids": reversed_ids}
    return {"score": 0.0, "status": "no_structured_directional_match",
            "matched_claim_ids": [], "reverse_claim_ids": []}
