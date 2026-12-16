"""Claim verification: atomic claims, eligible evidence and plain outcomes.

This layer sits on top of :class:`EvidenceIntelligence`. It adds three things
that the passage-level engine does not decide on its own:

1. **Atomic claims.** A compound statement is split into separately checkable
   parts, so one true part cannot carry a false one.
2. **Evidence eligibility.** Every piece of evidence must say what kind of
   source it is. Search-result snippets and model-generated text are never
   evidence; they are listed as excluded with the reason. Support that rests only
   on secondary reporting is not "Supported" until a primary or peer-reviewed
   source agrees.
3. **Outcomes people can read.** Supported, Partially supported, Contradicted,
   Unverified, Insufficient evidence and Misleading, each with the reasons that
   produced it.

Absence of evidence is never contradiction: a claim with nothing to check is
"Unverified", and a claim whose checked evidence takes no confident position is
"Insufficient evidence". Only evidence that contradicts it makes it
"Contradicted".
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable
import hashlib
import re

from .evidence_intelligence import EvidenceIntelligence, EvidenceItem

OUTCOMES = ("Supported", "Partially supported", "Contradicted", "Unverified", "Insufficient evidence", "Misleading")

SOURCE_CLASSES = {
    "primary_record": "eligible_primary",          # registry, statute, court record, filing, dataset
    "peer_reviewed_article": "eligible_primary",
    "official_statistics": "eligible_primary",
    "preprint": "eligible_secondary",
    "secondary_report": "eligible_secondary",      # news, review, encyclopedia
    "search_snippet": "ineligible",
    "llm_output": "ineligible",
    "unknown": "eligible_secondary",
}
_INELIGIBLE_REASONS = {
    "search_snippet": "Search-result snippets are pointers to sources, not evidence.",
    "llm_output": "Model-generated text is not evidence.",
}

_SPLIT = re.compile(r"(?<=[.;!?])\s+(?=[A-Z0-9])")
_CONJ = re.compile(r",?\s+(?:and|but|while|whereas|although)\s+(?=(?:it|they|this|the|a|an|[A-Z])\b)", re.I)
_NUMBER = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:%|percent|per cent|fold|times|million|billion|thousand)?", re.I)
_YEAR = re.compile(r"\b(1[89]\d{2}|20\d{2})\b")
_CAUSAL = re.compile(r"\b(cause[sd]?|leads? to|led to|results? in|increase[sd]?|decrease[sd]?|reduce[sd]?|prevent[s]?|"
                     r"improve[sd]?|worsen[s]?|because)\b", re.I)
_ATTRIBUTION = re.compile(r"\b(said|says|stated|claims?|according to|announced|reported)\b", re.I)
_HEDGE = re.compile(r"\b(may|might|could|possibly|suggests?|appears?|likely)\b", re.I)


@dataclass(frozen=True)
class AtomicClaim:
    claim_id: str
    text: str
    kind: str
    qualifiers: dict[str, list[str]]
    hedged: bool

    def to_dict(self) -> dict[str, Any]:
        return {"claim_id": self.claim_id, "text": self.text, "kind": self.kind,
                "qualifiers": self.qualifiers, "hedged": self.hedged}


def _kind(text: str) -> str:
    if _ATTRIBUTION.search(text):
        return "attribution"
    if _CAUSAL.search(text):
        return "causal"
    if _NUMBER.search(text):
        return "quantitative"
    return "factual"


def decompose_claim(text: str, *, max_parts: int = 12) -> list[AtomicClaim]:
    """Split a statement into atomic, separately checkable claims (deterministic)."""
    text = " ".join(str(text or "").split())
    if not text:
        raise ValueError("Claim cannot be empty")
    parts: list[str] = []
    for sentence in _SPLIT.split(text):
        for piece in _CONJ.split(sentence):
            piece = piece.strip(" ,;")
            if len(piece.split()) >= 3:
                parts.append(piece if piece[-1] in ".!?" else piece + ".")
            elif parts:
                parts[-1] = parts[-1].rstrip(".") + " " + piece + "."
            elif piece:
                parts.append(piece + ".")
    if len(parts) > max_parts:
        raise ValueError(f"Claim splits into more than {max_parts} parts; check it in smaller pieces.")
    out = []
    for i, part in enumerate(parts, start=1):
        quals = {"numbers": [m.group(0).strip() for m in _NUMBER.finditer(part) if not _YEAR.fullmatch(m.group(0).strip())],
                 "years": _YEAR.findall(part)}
        cid = "c" + hashlib.sha256(f"{i}|{part}".encode()).hexdigest()[:10]
        out.append(AtomicClaim(cid, part, _kind(part), quals, bool(_HEDGE.search(part))))
    return out


def split_eligible_evidence(evidence: Iterable[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Separate evidence that may support or contradict a claim from evidence that may not."""
    eligible, excluded = [], []
    for row in evidence:
        if not isinstance(row, dict):
            raise TypeError("Evidence rows must be mappings")
        klass = str(row.get("source_class") or "unknown")
        if klass not in SOURCE_CLASSES:
            raise ValueError(f"Unknown evidence source_class: {klass}")
        if SOURCE_CLASSES[klass] == "ineligible":
            excluded.append({"evidence_id": row.get("evidence_id"), "source_class": klass,
                             "reason": _INELIGIBLE_REASONS[klass]})
        else:
            eligible.append(row)
    return eligible, excluded


def _atomic_outcome(assessment: dict[str, Any], eligible_by_id: dict[str, dict[str, Any]],
                    had_evidence: bool, verifier_configured: bool) -> tuple[str, list[str]]:
    verdict = assessment.get("verdict")
    reasons = list(assessment.get("abstention_reasons") or [])
    if not verifier_configured:
        return "Unverified", ["no_verifier_configured"]
    if not had_evidence:
        return "Unverified", ["no_eligible_evidence_supplied"]
    if verdict == "contradicted":
        return "Contradicted", reasons
    if verdict == "mixed":
        return "Insufficient evidence", reasons + ["evidence_conflicts"]
    if verdict in {"supported", "partially_supported"}:
        support_ids = assessment.get("support_evidence_ids") or []
        primary = [i for i in support_ids
                   if SOURCE_CLASSES.get(str(eligible_by_id.get(i, {}).get("source_class") or "unknown")) == "eligible_primary"]
        if not primary:
            return "Partially supported", reasons + ["support_from_secondary_sources_only"]
        if verdict == "partially_supported":
            return "Partially supported", reasons
        return "Supported", reasons
    return "Insufficient evidence", reasons or ["no_confident_directional_evidence"]


def _overall(outcomes: list[str]) -> tuple[str, str]:
    s = set(outcomes)
    if s == {"Supported"}:
        return "Supported", "Every part of the claim is supported by primary or peer-reviewed evidence."
    if "Contradicted" in s and ({"Supported", "Partially supported"} & s):
        return "Misleading", ("Some parts are supported and at least one part is contradicted, so the statement "
                              "as a whole gives a false impression.")
    if "Contradicted" in s:
        return "Contradicted", "At least one part is contradicted and no part is supported."
    if {"Supported", "Partially supported"} & s:
        return "Partially supported", "Some parts are supported; the rest could not be confirmed."
    if s == {"Unverified"}:
        return "Unverified", "Nothing eligible was available to check the claim against."
    return "Insufficient evidence", "Evidence was checked but does not take a confident position."


def verify_claim(claim: str, evidence: list[dict[str, Any]], *,
                 verifier: Callable[[str, EvidenceItem], dict[str, Any]] | None = None,
                 min_confidence: float = 0.65, top_k: int = 10) -> dict[str, Any]:
    """Decompose a claim, check each part against eligible evidence and return plain outcomes."""
    atoms = decompose_claim(claim)
    eligible, excluded = split_eligible_evidence(evidence)
    by_id = {str(r.get("evidence_id")): r for r in eligible if r.get("evidence_id") is not None}
    engine = EvidenceIntelligence(verifier=verifier, min_confidence=min_confidence)
    parts = []
    for atom in atoms:
        assessment = engine.assess_claim(atom.text, eligible, top_k=top_k) if eligible else {
            "verdict": "insufficient_evidence", "abstention_reasons": ["no_eligible_evidence_supplied"],
            "support_evidence_ids": [], "contradiction_evidence_ids": [], "relations": []}
        outcome, reasons = _atomic_outcome(assessment, by_id, bool(eligible), verifier is not None)
        parts.append({**atom.to_dict(), "outcome": outcome, "reasons": reasons,
                      "engine_verdict": assessment.get("verdict"),
                      "support_evidence_ids": assessment.get("support_evidence_ids", []),
                      "contradiction_evidence_ids": assessment.get("contradiction_evidence_ids", []),
                      "relations": assessment.get("relations", [])})
    overall, explanation = _overall([p["outcome"] for p in parts])
    return {"claim": " ".join(claim.split()), "outcome": overall, "explanation": explanation,
            "atomic_claims": parts, "excluded_evidence": excluded, "eligible_evidence_count": len(eligible),
            "notes": ["No evidence found is not the same as false; only contradicting evidence makes a part "
                      "Contradicted.",
                      "Automated outcome; human review is required before relying on it for research or publication."]}
