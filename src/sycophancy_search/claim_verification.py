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
from numbers import Real
from typing import Any, Callable, Iterable, Protocol, runtime_checkable
import hashlib
import math
import re

from . import claim_checks as checks
from .evidence_intelligence import EvidenceIntelligence, EvidenceItem, retrieve_candidates
from .scientific_context import build_context_packet, interpret_claim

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


def _is_retracted(row: dict[str, Any]) -> bool:
    return (row.get("retracted") is True or row.get("is_retracted") is True
            or str(row.get("retraction_status") or "").strip().lower() == "retracted")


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
        elif _is_retracted(row):
            # Retraction is not a policy choice: a retracted article cannot support or contradict
            # a claim on any path, with or without an eligibility policy.
            excluded.append({"evidence_id": row.get("evidence_id"), "source_class": klass,
                             "reason": "The source is marked as retracted; it cannot evidence findings."})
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
    unavailable = False
    for atom in atoms:
        empty = {"verdict": "insufficient_evidence", "abstention_reasons": ["no_eligible_evidence_supplied"],
                 "support_evidence_ids": [], "contradiction_evidence_ids": [], "relations": []}
        try:
            assessment = engine.assess_claim(atom.text, eligible, top_k=top_k) if eligible and not unavailable \
                else empty
        except VerifierUnavailable:
            unavailable, assessment = True, empty
        outcome, reasons = _atomic_outcome(assessment, by_id, bool(eligible), verifier is not None)
        parts.append({**atom.to_dict(), "outcome": outcome, "reasons": reasons,
                      "engine_verdict": assessment.get("verdict"),
                      "support_evidence_ids": assessment.get("support_evidence_ids", []),
                      "contradiction_evidence_ids": assessment.get("contradiction_evidence_ids", []),
                      "relations": assessment.get("relations", [])})
    if unavailable:
        # A verifier that drops out part-way leaves the whole claim unchecked.
        for part in parts:
            part["outcome"], part["reasons"] = "Unverified", ["verifier_unavailable"]
    overall, explanation = _overall([p["outcome"] for p in parts])
    return {"claim": " ".join(claim.split()), "outcome": overall, "explanation": explanation,
            "atomic_claims": parts, "excluded_evidence": excluded, "eligible_evidence_count": len(eligible),
            "notes": ["No evidence found is not the same as false; only contradicting evidence makes a part "
                      "Contradicted.",
                      "Automated outcome; human review is required before relying on it for research or publication."]}


# ---------------------------------------------------------------- pluggable verifier

CHECK_POLICY_VERSION = "formidable-claim-checks-v2"
VERIFIER_RELATIONS = ("supports", "contradicts", "neutral", "insufficient")
CHECKED_OUTCOME_LABELS = {
    checks.SUPPORTED: "Supported", checks.PARTIALLY_SUPPORTED: "Partially supported",
    checks.CONTRADICTED: "Contradicted", checks.CONFLICTING: "Conflicting",
    checks.INSUFFICIENT: "Insufficient evidence", checks.UNVERIFIED: "Unverified",
}
# Flags that stop a verifier's "contradicts" from counting: the evidence is not
# grounded, not about the same population/comparator, or not trustworthy text.
_CONTRADICTION_BLOCKING = frozenset({
    "quote_not_found", "quote_locator_mismatch", "quote_not_relevant_to_claim", "instruction_like_source_text",
    "snippet_not_sufficient_evidence", "population_mismatch", "comparator_mismatch",
    "non_human_evidence_for_unqualified_claim",
})
_JUDGMENT_KEYS = frozenset({"relation", "confidence", "quote", "rationale", "evidence_ids"})


class VerifierUnavailable(RuntimeError):
    """The verifier could not be reached, timed out or refused the request."""


class VerifierOutputError(ValueError):
    """The verifier answered, but its output fails the judgment schema."""


@runtime_checkable
class ClaimVerifier(Protocol):
    """A passage-level verifier: ``verifier(claim_part, evidence_item) -> judgment``.

    The judgment is ``{"relation", "confidence", "quote", "rationale"}``; the
    quote must be copied from the passage. Raise :class:`VerifierUnavailable`
    when the model cannot be reached. An optional ``describe()`` returns model
    id, digest and prompt version for the audit record.
    """

    def __call__(self, claim: str, item: EvidenceItem) -> dict[str, Any]: ...


def validate_verifier_judgment(raw: Any) -> dict[str, Any]:
    """Strictly validate one verifier judgment; raise VerifierOutputError otherwise."""
    if not isinstance(raw, dict):
        raise VerifierOutputError("judgment must be an object")
    extra = set(raw) - _JUDGMENT_KEYS
    if extra:
        raise VerifierOutputError(f"judgment has unexpected fields: {sorted(extra)}")
    relation = raw.get("relation")
    if relation not in VERIFIER_RELATIONS:
        raise VerifierOutputError("relation must be one of " + ", ".join(VERIFIER_RELATIONS))
    confidence = raw.get("confidence")
    if isinstance(confidence, bool) or not isinstance(confidence, Real) or not math.isfinite(float(confidence)) \
            or not 0 <= float(confidence) <= 1:
        raise VerifierOutputError("confidence must be a finite number within [0, 1]")
    rationale = raw.get("rationale")
    if not isinstance(rationale, str) or not rationale.strip() or len(rationale) > 1000:
        raise VerifierOutputError("rationale must be a non-empty string of at most 1000 characters")
    quote = raw.get("quote", "")
    if not isinstance(quote, str) or len(quote) > 1000:
        raise VerifierOutputError("quote must be a string of at most 1000 characters")
    return {"relation": relation, "confidence": float(confidence), "quote": quote.strip(),
            "rationale": rationale.strip()}


def verifier_metadata(verifier: Any) -> dict[str, Any]:
    """Model id, digest and prompt version when the verifier reports them."""
    base = {"verifier": type(verifier).__name__, "model": None, "model_digest": None, "prompt_version": None}
    describe = getattr(verifier, "describe", None)
    if callable(describe):
        try:
            info = describe()
        except Exception:  # metadata is best-effort and must not decide anything
            info = {}
        if isinstance(info, dict):
            base.update({k: info[k] for k in info if isinstance(k, str)})
    return base


# ---------------------------------------------------------------- checked pipeline

def _passage_row(row: dict[str, Any]) -> dict[str, Any]:
    """Row whose ``text`` is the passage a verifier reads (text, else abstract, else full text)."""
    if isinstance(row.get("text"), str) and row["text"].strip():
        return row
    for key in ("abstract", "full_text"):
        if isinstance(row.get(key), str) and row[key].strip():
            return {k: v for k, v in row.items() if k != "passage_sha256"} | {"text": row[key]}
    return row


def _restrict(judgment: dict[str, Any], result: dict[str, Any], view: checks.EvidenceView,
              min_confidence: float) -> tuple[str, list[str]]:
    """Apply deterministic restrictions to one verifier judgment; they always win."""
    relation, flags = judgment["relation"], set(result["flags"])
    if relation in {"neutral", "insufficient"}:
        return "none", []
    if judgment["confidence"] < min_confidence:
        return "none", ["below_min_confidence"]
    if not judgment["quote"]:
        return "none", ["verifier_gave_no_quote"]
    if relation == "contradicts":
        blocked = sorted(flags & _CONTRADICTION_BLOCKING)
        return ("none", ["overridden_by_deterministic_check"] + blocked) if blocked else ("contradiction", [])
    blocked = sorted(flags & checks.BLOCKING)
    if blocked:
        return "none", ["overridden_by_deterministic_check"] + blocked
    capped = sorted(flags & checks.CAPPING)
    if SOURCE_CLASSES.get(view.source_class) != "eligible_primary":
        capped.append("secondary_source_only")
    return ("partial_support", ["capped_by_deterministic_check"] + capped) if capped else ("support", [])


def _context_reading(atom: AtomicClaim, view: checks.EvidenceView, quote: str) -> tuple[dict[str, Any], list[str]]:
    """Read the decisive quote inside its own source text (issue #214). It can only lower an outcome.

    A causal claim is capped when the quote, read with the paper's design, is an association,
    prediction, order in time, hypothesis or null finding. A claim that does not mention a
    subgroup is capped when the quote is a subgroup result.
    """
    record = dict(view.raw)
    record["full_text"] = view.text  # the same text the quote was verified against
    for duplicate in ("abstract", "summary", "evidence_chunks"):
        record.pop(duplicate, None)
    reading = interpret_claim(build_context_packet(record, quote))
    caps = []
    claim_causal = checks.check_causal_language(atom.text, "")["claim_causal"]
    if claim_causal and not reading["abstained"] and not reading["supports_causal_inference"]:
        caps.append("context_does_not_support_causal_claim")
    if "subgroup_result" in reading["flags"] and not re.search(r"sub-?group", atom.text, re.I):
        caps.append("subgroup_result_generalised")
    keep = ("classification", "abstained", "abstention_reasons", "supports_causal_inference", "confirmatory",
            "direction", "study_design", "flags", "null_interpretation", "missing_context", "confidence",
            "verification_requirements", "locators", "schema_version")
    return {k: reading[k] for k in keep}, caps


def _judge(verifier: Any, atom: AtomicClaim, view: checks.EvidenceView, item: EvidenceItem,
           min_confidence: float) -> dict[str, Any]:
    """One verifier call plus deterministic checks; VerifierUnavailable propagates."""
    try:
        judgment = validate_verifier_judgment(verifier(atom.text, item))
    except VerifierUnavailable:
        raise
    except (VerifierOutputError, ValueError, TypeError, KeyError) as exc:
        result = checks.run_checks(atom.text, view)
        return {"source_id": view.source_id, "verifier_status": "invalid_output",
                "verifier_error": type(exc).__name__ + ": " + str(exc)[:200], "effect": "none",
                "restrictions": ["verifier_output_invalid"], "checks": result}
    result = checks.run_checks(atom.text, view, quote=judgment["quote"] or None)
    effect, restrictions = _restrict(judgment, result, view, min_confidence)
    context = None
    if effect in {"support", "partial_support"}:
        context, caps = _context_reading(atom, view, judgment["quote"])
        if caps:
            if effect == "support":
                effect, restrictions = "partial_support", ["capped_by_deterministic_check"]
            restrictions = restrictions + caps
    return {"source_id": view.source_id, "verifier_status": "ok", "verifier_relation": judgment["relation"],
            "verifier_confidence": judgment["confidence"], "verifier_rationale": judgment["rationale"],
            "effect": effect, "restrictions": restrictions, "checks": result,
            **({"context_reading": context} if context else {})}


def _checked_part(atom: AtomicClaim, judgments: list[dict[str, Any]], *, verifier_state: str,
                  has_sufficient: bool, has_snippets: bool) -> tuple[str, list[str]]:
    if verifier_state == "not_configured":
        return checks.UNVERIFIED, ["no_verifier_configured"]
    if verifier_state == "unavailable":
        return checks.UNVERIFIED, ["verifier_unavailable"]
    if not has_sufficient:
        if has_snippets:
            return checks.INSUFFICIENT, ["snippet_not_sufficient_evidence"]
        return checks.UNVERIFIED, ["no_eligible_evidence_supplied"]
    called = [j for j in judgments if j.get("verifier_status") in {"ok", "invalid_output"}]
    valid = [j for j in called if j["verifier_status"] == "ok"]
    if called and not valid:
        return checks.UNVERIFIED, ["verifier_output_invalid"]
    outcome, reasons = checks.combine_outcome(valid)
    if outcome == checks.SUPPORTED and len(valid) < len(called):
        outcome, reasons = checks.PARTIALLY_SUPPORTED, ["some_verifier_outputs_invalid"]
    if any(j["effect"] == "none" and "overridden_by_deterministic_check" in j["restrictions"] for j in valid):
        reasons = reasons + ["verifier_judgment_overridden_by_deterministic_check"]
    return outcome, reasons


def _checked_overall(outcomes: list[str]) -> tuple[str, bool, str]:
    s = set(outcomes)
    supported_any = bool({checks.SUPPORTED, checks.PARTIALLY_SUPPORTED} & s)
    if s == {checks.SUPPORTED}:
        return checks.SUPPORTED, False, "Every part is supported by unrestricted primary evidence."
    if checks.CONTRADICTED in s:
        return checks.CONTRADICTED, supported_any, (
            "At least one part is contradicted" + (", so the statement as a whole is misleading." if supported_any
                                                   else " and no part is supported."))
    if checks.CONFLICTING in s:
        return checks.CONFLICTING, False, "Eligible evidence both supports and contradicts at least one part."
    if supported_any:
        return checks.PARTIALLY_SUPPORTED, False, "Some parts are supported, restricted, or not confirmed."
    if s == {checks.UNVERIFIED}:
        return checks.UNVERIFIED, False, "The claim was not checked by a verifier against eligible evidence."
    return checks.INSUFFICIENT, False, "Evidence was checked but does not take a confident position."


def _disagreement(judgments: list[dict[str, Any]]) -> dict[str, Any]:
    """Which sources took which side, including positions the deterministic checks overrode (CV-07)."""
    side = {"support": "supporting_sources", "partial_support": "supporting_sources",
            "contradiction": "contradicting_sources"}
    out: dict[str, Any] = {"supporting_sources": [], "contradicting_sources": [], "overridden_positions": []}
    for j in judgments:
        if j["effect"] in side:
            out[side[j["effect"]]].append(j["source_id"])
        elif j.get("verifier_relation") in {"supports", "contradicts"}:
            out["overridden_positions"].append({"source_id": j["source_id"],
                                                "verifier_relation": j["verifier_relation"],
                                                "restrictions": j.get("restrictions", [])})
    out["sources_disagree"] = bool(out["supporting_sources"] and out["contradicting_sources"])
    return out


def verify_claim_checked(claim: str, evidence: list[dict[str, Any]], *, verifier: ClaimVerifier | None = None,
                         min_confidence: float = 0.65, top_k: int = 10,
                         eligibility: Any = None) -> dict[str, Any]:
    """Verify a claim with deterministic checks first and an optional verifier second.

    Outcomes: supported, partially_supported, contradicted, conflicting,
    insufficient_evidence, unverified. Deterministic restrictions always win: a
    verifier's confidence cannot upgrade a part that failed a check or has no
    sufficient eligible evidence. A verifier that is unavailable leaves every
    part ``unverified``; nothing is ever silently supported.
    """
    if not 0 <= min_confidence <= 1:
        raise ValueError("min_confidence must be within [0, 1]")
    atoms = decompose_claim(claim)
    policy_excluded: list[dict[str, Any]] = []
    if eligibility is not None:
        from .claim_eligibility import EligibilityPolicy, apply_eligibility
        if not isinstance(eligibility, EligibilityPolicy):
            raise TypeError("eligibility must be an EligibilityPolicy")
        evidence, policy_excluded = apply_eligibility(claim, evidence, eligibility)
    eligible, excluded = split_eligible_evidence(evidence)
    excluded = policy_excluded + excluded
    rows = [_passage_row(r) for r in eligible]
    items = [EvidenceItem.from_dict(r) for r in rows]
    if len({i.evidence_id for i in items}) != len(items):
        raise ValueError("Evidence IDs must be unique within a claim verification")
    views = {i.evidence_id: checks.evidence_view({**r, "evidence_id": i.evidence_id}) for r, i in zip(eligible, items)}
    by_id = {i.evidence_id: i for i in items}
    state = "not_configured" if verifier is None else "available"
    parts = []
    for atom in atoms:
        judgments = []
        for cand in retrieve_candidates(atom.text, items, top_k=top_k):
            view, item = views[cand["evidence_id"]], by_id[cand["evidence_id"]]
            if state == "available" and not view.is_snippet:
                try:
                    judgments.append(_judge(verifier, atom, view, item, min_confidence))
                    continue
                except VerifierUnavailable:
                    state = "unavailable"
            judgments.append({"source_id": view.source_id, "effect": "none",
                              "verifier_status": "not_called_snippet" if view.is_snippet and state == "available"
                              else "not_called_" + state, "restrictions": [],
                              "checks": checks.run_checks(atom.text, view)})
        parts.append((atom, judgments))
    has_sufficient = any(not v.is_snippet for v in views.values())
    has_snippets = any(v.is_snippet for v in views.values())
    out_parts = []
    for atom, judgments in parts:
        outcome, reasons = _checked_part(atom, judgments, verifier_state=state, has_sufficient=has_sufficient,
                                         has_snippets=has_snippets)
        refs = {e: [j["checks"]["reference"] for j in judgments if j["effect"] in kinds]
                for e, kinds in (("supporting_evidence", {"support", "partial_support"}),
                                 ("contradicting_evidence", {"contradiction"}))}
        out_parts.append({**atom.to_dict(), "outcome": outcome, "outcome_label": CHECKED_OUTCOME_LABELS[outcome],
                          "reasons": reasons, **refs, "disagreement": _disagreement(judgments),
                          "judgments": judgments})
    overall, misleading, explanation = _checked_overall([p["outcome"] for p in out_parts])
    return {"claim": " ".join(claim.split()), "outcome": overall, "outcome_label": CHECKED_OUTCOME_LABELS[overall],
            "misleading": misleading, "explanation": explanation, "atomic_claims": out_parts,
            "excluded_evidence": excluded,
            "context_only_evidence": [{"source_id": v.source_id, "reason": "snippet_not_sufficient_evidence"}
                                      for v in views.values() if v.is_snippet],
            "eligible_evidence_count": len(items), "check_policy_version": CHECK_POLICY_VERSION,
            **({"eligibility_policy": eligibility.to_dict()} if eligibility is not None else {}),
            "verifier": {"status": state, **(verifier_metadata(verifier) if verifier is not None else {})},
            "notes": ["Deterministic checks run first and their restrictions win over any model judgment.",
                      "No evidence found is not the same as false; only contradicting evidence makes a part "
                      "contradicted.",
                      "Automated outcome; human review is required before relying on it for research or publication."]}
