"""Per-facet confidence inputs and abstention rules (PI-09).

There is no single opaque score. A confidence profile lists every input that
moved it, what each did (``caps``, ``lowers``, ``blocks`` or ``notes``) and
why, then derives a level of ``high``, ``moderate``, ``low`` or ``abstain``
by fixed rules anyone can re-run by hand:

1. the base comes from how the link was established (identifier match or a
   verified statement: high; source-declared: moderate; hypothesis: low);
2. any ``blocks`` input means abstain;
3. each ``caps`` input sets a ceiling; the lowest ceiling wins;
4. each ``lowers`` input drops one level, never below ``low``.

Inputs come from the record's PRI contract (``facet_reasoning``), its evidence
contract (``contracts``) and the relationship itself (verified fragments,
temporal check, open contradictions, causal level).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from ..facet_reasoning import build_pri_contract

LEVELS = ("abstain", "low", "moderate", "high")
EFFECTS = ("caps", "lowers", "blocks", "notes")
_BASE = {"identifier_match": "high", "evidence_statement": "high", "source_declared": "moderate",
         "user_asserted": "low", "model_proposed": "low"}


@dataclass(frozen=True)
class ConfidenceInput:
    name: str
    effect: str
    explanation: str
    cap: str | None = None              # ceiling for a ``caps`` input
    source: str = ""                    # where the input came from (record id, contract, relationship)

    def __post_init__(self):
        if self.effect not in EFFECTS:
            raise ValueError(f"Unsupported confidence effect: {self.effect}")
        if self.effect == "caps" and self.cap not in LEVELS[1:]:
            raise ValueError("A caps input needs a ceiling of low, moderate or high.")
        if not self.explanation.strip():
            raise ValueError("Every confidence input must explain itself.")


@dataclass(frozen=True)
class ConfidenceProfile:
    level: str
    base: str
    inputs: tuple[ConfidenceInput, ...]
    abstained: bool
    abstention_reasons: tuple[str, ...]
    explanation: str

    def to_dict(self) -> dict[str, Any]:
        return {"level": self.level, "base": self.base, "abstained": self.abstained,
                "abstention_reasons": list(self.abstention_reasons), "explanation": self.explanation,
                "inputs": [i.__dict__ for i in self.inputs],
                "method": "rule-based; no numeric score is computed"}


# Per facet: PRI-contract limitation -> (effect, cap, explanation).
FACET_RULES: dict[str, dict[str, tuple[str, str | None, str]]] = {
    "article": {
        "retracted": ("blocks", None, "The article is marked retracted."),
        "preprint_not_peer_reviewed": ("lowers", None, "Preprint: not peer reviewed."),
        "peer_review_status_not_verified": ("notes", None, "Peer-review status was not checked."),
    },
    "dataset": {
        "contents_known_from_declared_metadata_only": ("caps", "moderate", "Files were not ingested; only declared "
                                                       "metadata is known."),
        "version_not_stated": ("lowers", None, "No version: the evidence cannot be pinned to the data used."),
    },
    "journal": {
        "doaj_status_unknown_not_a_verdict": ("notes", None, "DOAJ status unknown; not a verdict either way."),
        "invalid_issn_values_rejected": ("notes", None, "Some ISSN values failed the checksum and were dropped."),
    },
    "patent": {
        "application_not_granted": ("notes", None, "Pre-grant application: claims may change."),
        "document_status_unknown": ("lowers", None, "Whether this is an application or a grant is not known."),
        "legal_status_unknown": ("notes", None, "No register statement of legal status."),
        "claims_not_retrieved": ("caps", "moderate", "Claims were not retrieved; the abstract alone describes "
                                 "the filing."),
    },
    "primary_source": {
        "mirror_not_issuing_body": ("lowers", None, "Retrieved from a mirror, not the issuing body."),
        "identity_not_verified_at_issuer": ("caps", "moderate", "The document was not fetched from its issuer."),
        "sponsor_reported_not_peer_reviewed": ("caps", "moderate", "Results are sponsor-reported."),
    },
}
_COMMON_RULES = {
    "restricted_access_metadata_only": ("caps", "moderate", "Restricted access: the text could not be checked in full."),
    "licence_unknown": ("notes", None, "No licence statement (affects reuse, not truth)."),
}


def record_inputs(item: Any, *, scope: str | None = None) -> list[ConfidenceInput]:
    """Confidence inputs a record contributes, from its PRI contract and facet rules."""
    contract = build_pri_contract(item)
    rid = contract.identity.record_id
    inputs = []
    if scope and scope not in contract.eligibility.eligible_scopes:
        inputs.append(ConfidenceInput("ineligible_scope", "blocks",
                                      f"A {contract.facet} record ({contract.authority_category}) cannot evidence "
                                      f"{scope}.", source=rid))
    if contract.completeness == "identity_missing":
        inputs.append(ConfidenceInput("identity_missing", "caps", "No persistent identifier; the record cannot be "
                                      "checked against its source.", cap="low", source=rid))
    rules = {**_COMMON_RULES, **FACET_RULES.get(contract.facet, {})}
    for limitation in contract.quality_limitations:
        if limitation in rules:
            effect, cap, why = rules[limitation]
            inputs.append(ConfidenceInput(limitation, effect, why, cap=cap, source=rid))
    return inputs


def relationship_inputs(*, verified_fragments: int, failed_fragments: Iterable[str] = (),
                        temporal_status: str | None = None, open_contradictions: int = 0,
                        causal_supported: bool | None = None, causal_explanation: str = "",
                        identifier_anchor: bool | None = None) -> list[ConfidenceInput]:
    """Inputs that come from the relationship itself rather than from a record."""
    inputs = []
    if verified_fragments == 0:
        inputs.append(ConfidenceInput("no_verified_fragment", "blocks", "No evidence fragment was found verbatim in "
                                      "the records; nothing is inferred.", source="relationship"))
    for why in failed_fragments:
        inputs.append(ConfidenceInput("fragment_not_verified", "notes", why, source="relationship"))
    if temporal_status == "violation":
        inputs.append(ConfidenceInput("temporal_violation", "caps", "The records' dates contradict the stated order.",
                                      cap="low", source="relationship"))
    elif temporal_status in ("unknown", "indeterminate"):
        inputs.append(ConfidenceInput("temporal_unchecked", "notes", f"Date order is {temporal_status}.",
                                      source="relationship"))
    if open_contradictions:
        inputs.append(ConfidenceInput("open_contradiction", "caps", f"{open_contradictions} unresolved "
                                      "contradiction(s) involve this claim.", cap="low", source="contradictions"))
    if causal_supported is False:
        inputs.append(ConfidenceInput("causal_level_not_reached", "blocks", causal_explanation or
                                      "The evidence does not reach the causal level the claim needs.",
                                      source="causal_levels"))
    if identifier_anchor is False:
        inputs.append(ConfidenceInput("no_identifier_anchor", "caps", "No fragment names the other record's exact "
                                      "identifier, so the link stays a hypothesis.", cap="low", source="relationship"))
    return inputs


def derive_profile(origin: str, inputs: Iterable[ConfidenceInput]) -> ConfidenceProfile:
    """Apply the four rules in the module docstring."""
    inputs = tuple(inputs)
    base = _BASE.get(origin, "low")
    blocks = [i for i in inputs if i.effect == "blocks"]
    if blocks:
        reasons = tuple(f"{i.name}: {i.explanation}" for i in blocks)
        return ConfidenceProfile("abstain", base, inputs, True, reasons,
                                 "Abstained because: " + "; ".join(reasons))
    rank = LEVELS.index(base)
    steps = [f"base {base} from origin {origin}"]
    for cap in (i for i in inputs if i.effect == "caps"):
        if LEVELS.index(cap.cap) < rank:
            rank = LEVELS.index(cap.cap)
            steps.append(f"capped at {cap.cap} by {cap.name}")
    for lower in (i for i in inputs if i.effect == "lowers"):
        if rank > 1:
            rank -= 1
            steps.append(f"lowered to {LEVELS[rank]} by {lower.name}")
    return ConfidenceProfile(LEVELS[rank], base, inputs, False, (), "; ".join(steps) + ".")
