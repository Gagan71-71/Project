"""Typed cross-facet relationship records (PI-06).

Each :class:`RelationshipRecord` has typed endpoints (a record of a named
contract kind, a claim, an entity or a technique), a direction, verbatim
evidence fragments, a status (``verified``, ``hypothesis`` or ``abstained``),
a confidence profile with its inputs, provenance and an explanation traced to
the fragments.

Rules enforced on construction:

* a ``verified`` record needs verified fragments, an origin that is an exact
  identifier, a source-declared relation or a verified evidence statement, and
  a traced explanation;
* anything a model or a user proposed is a ``hypothesis`` and stays one until
  evidence is supplied and checked; a hypothesis is never presented as verified;
* missing evidence is an ``abstained`` record that names what is missing.
  No relationship is invented to fill the gap;
* similarity bases (titles, keywords, embeddings, shared names) are refused.

``from_atomic`` converts the identifier-only IASR links and claim assessments
already built by ``facet_reasoning`` into typed records, so there is one
relationship vocabulary downstream.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping
import hashlib
import json

from ..facet_reasoning import (FORBIDDEN_BASES, AtomicRelationship, EvidenceRef, _attr, _norm, match_keys)
from .causal_levels import CAUSAL_LEVELS, assess_causal_support, classify_causal_level
from .confidence import ConfidenceProfile, derive_profile, record_inputs, relationship_inputs
from .contracts import contract_kind
from .explanations import Explanation, explain
from .fragments import fragment_from_quote, fragment_status, records_by_id, value_at

ENDPOINT_KINDS = ("record", "claim", "entity", "technique")
STATUSES = ("verified", "hypothesis", "abstained")
ORIGINS = ("identifier_match", "source_declared", "evidence_statement", "user_asserted", "model_proposed")
TRUSTED_ORIGINS = frozenset({"identifier_match", "source_declared", "evidence_statement"})
ANY = "*"

# relation -> (source endpoint, target endpoint, symmetric, caveat shown with every instance)
RELATION_SPECS: dict[str, tuple[tuple[str, str], tuple[str, str], bool, str]] = {
    "dataset_supports_publication": (("record", "dataset"), ("record", "article"), False,
                                     "The publication used or deposited this dataset; this says nothing about "
                                     "whether its conclusions follow from the data."),
    "trial_tests_claim": (("record", "clinical_trial_record"), ("claim", ANY), False,
                          "The registry states the trial tests this; it is not evidence that the claim is true."),
    "patent_describes_technique": (("record", "patent"), ("technique", ANY), False,
                                   "The patent text describes the technique; this is not a finding of novelty, "
                                   "validity, infringement or that it works."),
    "court_record_mentions_entity": (("record", "court_record"), ("entity", ANY), False,
                                     "A mention is not a finding about the entity, nor proof that it is a party."),
    "government_record_regulates_entity": (("record", "government_record"), ("entity", ANY), False,
                                           "As stated by the issuing body."),
    "source_supports_claim": (("record", ANY), ("claim", ANY), False,
                              "Support is limited to the quoted statement and the record's eligible scope."),
    "source_contradicts_claim": (("record", ANY), ("claim", ANY), False,
                                 "Contradiction is limited to the quoted statement and the record's eligible scope."),
    "record_uses_dataset": (("record", ANY), ("record", "dataset"), False, "As declared by the using record."),
    "published_in_journal": (("record", ANY), ("record", "journal"), False,
                             "Venue membership is not a quality verdict."),
    "trial_registered_for_record": (("record", "clinical_trial_record"), ("record", ANY), False,
                                    "Registration does not mean the record reports the registered outcomes."),
    "cites": (("record", ANY), ("record", ANY), False, "A citation is not agreement."),
    "same_work": (("record", ANY), ("record", ANY), True, "Matched by an exact identifier."),
    "patent_claims_priority_to": (("record", "patent"), ("record", "patent"), False,
                                  "Priority is as claimed; its validity is a legal question."),
    "government_record_regulates_record": (("record", "government_record"), ("record", ANY), False,
                                           "As declared by the issuing body."),
    "supplements": (("record", ANY), ("record", ANY), False, "As declared in DataCite metadata."),
    "is_version_of": (("record", ANY), ("record", ANY), False, "As declared in DataCite metadata."),
    "derived_from": (("record", ANY), ("record", ANY), False, "As declared in DataCite metadata."),
    "part_of": (("record", ANY), ("record", ANY), False, "As declared in DataCite metadata."),
}
CLAIM_RELATIONS = frozenset(r for r, spec in RELATION_SPECS.items() if spec[1][0] == "claim")
NAMED_TARGET_RELATIONS = frozenset(r for r, spec in RELATION_SPECS.items() if spec[1][0] in ("entity", "technique"))


@dataclass(frozen=True)
class Endpoint:
    kind: str                            # record | claim | entity | technique
    id: str
    record_kind: str = ""                # contract kind for record endpoints (article, patent, court_record ...)
    label: str = ""                      # entity/technique name as it must appear in the evidence

    def __post_init__(self):
        if self.kind not in ENDPOINT_KINDS:
            raise ValueError(f"Unsupported endpoint kind: {self.kind}")
        if not self.id.strip():
            raise ValueError("An endpoint needs an id.")
        if self.kind == "record" and not self.record_kind:
            raise ValueError("A record endpoint must name its record kind.")
        if self.kind in ("entity", "technique") and not self.label.strip():
            raise ValueError("Entity and technique endpoints need the name the evidence must contain.")


@dataclass(frozen=True)
class RelationshipProvenance:
    origin: str
    method: str
    asserted_by: str = ""
    derived_from: str = ""


@dataclass(frozen=True)
class RelationshipRecord:
    relationship_id: str
    relation: str
    source: Endpoint
    target: Endpoint
    direction: str
    status: str
    evidence: tuple[EvidenceRef, ...]
    confidence: ConfidenceProfile
    provenance: RelationshipProvenance
    explanation: Explanation
    caveat: str
    missing_evidence: tuple[str, ...] = ()
    causal_level: str | None = None
    hypothesis_note: str = ""
    temporal_status: str | None = None

    def __post_init__(self):
        spec = RELATION_SPECS.get(self.relation)
        if spec is None:
            raise ValueError(f"Unsupported relationship type: {self.relation}")
        if self.provenance.origin in FORBIDDEN_BASES:
            raise ValueError(f"{self.provenance.origin} is not evidence of a relationship.")
        if self.provenance.origin not in ORIGINS:
            raise ValueError(f"Unsupported origin: {self.provenance.origin}")
        if self.status not in STATUSES:
            raise ValueError(f"Unsupported status: {self.status}")
        for end, (want_kind, want_record) in ((self.source, spec[0]), (self.target, spec[1])):
            if end.kind != want_kind or (want_record != ANY and end.record_kind != want_record):
                raise ValueError(f"{self.relation} needs {want_kind}"
                                 f"{'' if want_record == ANY else ':' + want_record} endpoints, not "
                                 f"{end.kind}{':' + end.record_kind if end.record_kind else ''}.")
        if self.direction != ("symmetric" if spec[2] else "directed"):
            raise ValueError(f"{self.relation} must be {'symmetric' if spec[2] else 'directed'}.")
        if self.source.kind == self.target.kind == "record" and self.source.id == self.target.id:
            raise ValueError("A record cannot relate to itself.")
        if self.causal_level is not None and self.causal_level not in CAUSAL_LEVELS:
            raise ValueError(f"Unsupported causal level: {self.causal_level}")
        if self.status == "verified":
            if self.provenance.origin not in TRUSTED_ORIGINS:
                raise ValueError("A proposed or user-asserted link is a hypothesis until its evidence is verified.")
            if not self.evidence or not self.explanation.traced:
                raise ValueError("A verified relationship needs evidence fragments traced to source text.")
            if self.confidence.abstained:
                raise ValueError("A verified relationship cannot carry an abstained confidence.")
        if self.status == "hypothesis" and not self.hypothesis_note.strip():
            raise ValueError("A hypothesis must say what would confirm it.")
        if self.status == "abstained":
            if not self.missing_evidence:
                raise ValueError("An abstention must name the missing evidence.")
            if self.causal_level is not None:
                raise ValueError("An abstention carries no causal level.")

    def to_dict(self) -> dict[str, Any]:
        return {"relationship_id": self.relationship_id, "relation": self.relation,
                "source": self.source.__dict__, "target": self.target.__dict__, "direction": self.direction,
                "status": self.status, "evidence": [e.__dict__ for e in self.evidence],
                "confidence": self.confidence.to_dict(), "provenance": self.provenance.__dict__,
                "explanation": self.explanation.to_dict(), "caveat": self.caveat,
                "missing_evidence": list(self.missing_evidence), "causal_level": self.causal_level,
                "hypothesis_note": self.hypothesis_note, "temporal_status": self.temporal_status,
                "is_evidence": self.status == "verified"}


def _rid(relation: str, source: Endpoint, target: Endpoint, origin: str) -> str:
    seed = json.dumps([relation, source.kind, source.id, target.kind, target.id, origin])
    return "rel_" + hashlib.sha256(seed.encode()).hexdigest()[:16]


def record_endpoint(item: Any) -> Endpoint:
    return Endpoint("record", str(_attr(item, "record_id", "")), contract_kind(item))


def _identifier_values(item: Any) -> set[str]:
    values = set()
    for name, value in match_keys(dict(_attr(item, "identifiers", {}) or {})).items():
        values.update(_norm(v) for v in (value.split(",") if name == "issn" else [value]))
    return {v for v in values if v}


_PROSE_FIELDS = ("summary", "full_text", "evidence_chunks")


def _names_identifier(fragment: EvidenceRef, other: Any) -> bool:
    """True when a structured field (not prose) holds the other record's exact identifier."""
    if fragment.field.startswith(_PROSE_FIELDS):
        return False
    text = _norm(fragment.value)
    return any(v in text for v in _identifier_values(other))


def build_relationship(relation: str, source: Endpoint, target: Endpoint, *, fragments: Iterable[EvidenceRef],
                       origin: str, records: Mapping[str, Any] | Iterable[Any], asserted_by: str = "",
                       claim_scope: str | None = None, causal_level: str | None = None,
                       temporal_status: str | None = None, open_contradictions: int = 0,
                       causal_supported: bool | None = None, causal_explanation: str = "",
                       method: str = "build_relationship") -> RelationshipRecord:
    """Build a typed relationship from fragments; verified, hypothesis or abstained by the rules above."""
    if relation not in RELATION_SPECS:
        raise ValueError(f"Unsupported relationship type: {relation}")
    if origin in FORBIDDEN_BASES:
        raise ValueError(f"{origin} is not evidence of a relationship; only exact identifiers, source-declared "
                         "relations or verified evidence statements are.")
    if not isinstance(records, Mapping):
        records = records_by_id(records)
    spec = RELATION_SPECS[relation]
    for end in (source, target):
        if end.kind == "record" and end.id in records and contract_kind(records[end.id]) != end.record_kind:
            raise ValueError(f"Endpoint {end.id} is a {contract_kind(records[end.id])} record, not {end.record_kind}.")
    fragments = tuple(fragments)
    endpoint_records = {e.id for e in (source, target) if e.kind == "record"}
    checked, failed = [], []
    for fragment in fragments:
        ok, why = fragment_status(records, fragment)
        if ok and fragment.record_id not in endpoint_records:
            ok, why = False, f"Fragment from {fragment.record_id}, which is not an endpoint of this relationship."
        if ok and relation in CLAIM_RELATIONS | NAMED_TARGET_RELATIONS and fragment.record_id != source.id:
            ok, why = False, "Evidence for a claim, entity or technique must come from the source record."
        if ok and target.kind in ("entity", "technique") and _norm(target.label) not in _norm(fragment.value):
            ok, why = False, f"The fragment does not name the {target.kind} '{target.label}'."
        (checked.append(fragment) if ok else failed.append(why))
    inputs = []
    for end in (source, target):
        if end.kind == "record" and end.id in records:
            inputs += record_inputs(records[end.id], scope=claim_scope if end is source else None)
    anchor = None
    if source.kind == target.kind == "record" and checked and origin in ("source_declared", "identifier_match"):
        anchor = any(_names_identifier(f, records[target.id if f.record_id == source.id else source.id])
                     for f in checked if source.id in records and target.id in records)
    inputs += relationship_inputs(verified_fragments=len(checked), failed_fragments=failed,
                                  temporal_status=temporal_status, open_contradictions=open_contradictions,
                                  causal_supported=causal_supported, causal_explanation=causal_explanation,
                                  identifier_anchor=anchor)
    confidence = derive_profile(origin, inputs)
    label = target.label or target.id
    statement = (f"{source.record_kind or source.kind} {source.id} [{relation}] "
                 f"{target.record_kind or target.kind} {label}")
    steps = [f"origin: {origin}", f"{len(checked)} of {len(fragments)} fragment(s) found verbatim"]
    explanation = explain(statement, checked, steps, records) if checked else Explanation(
        statement, fragments, tuple(steps), False, tuple(failed) or ("No source fragment was supplied.",))
    base = dict(relationship_id=_rid(relation, source, target, origin), relation=relation, source=source,
                target=target, direction="symmetric" if spec[2] else "directed", evidence=tuple(checked),
                confidence=confidence, provenance=RelationshipProvenance(origin, method, asserted_by),
                explanation=explanation, caveat=spec[3], temporal_status=temporal_status)
    if confidence.abstained:
        missing = tuple(confidence.abstention_reasons) + tuple(failed)
        return RelationshipRecord(**base, status="abstained", missing_evidence=missing)
    if origin not in TRUSTED_ORIGINS or anchor is False:
        note = ("Confirm with a structured, source-declared field that names the other record's exact identifier; "
                "prose that mentions an identifier is not a declared link."
                if anchor is False else f"Proposed by {asserted_by or origin}; confirm against the source records.")
        return RelationshipRecord(**base, status="hypothesis", hypothesis_note=note, causal_level=causal_level)
    return RelationshipRecord(**base, status="verified", causal_level=causal_level)


# ---- conversion from the existing facet_reasoning IASR layer ----------------

_ATOMIC_MAP = {"cites": "cites", "describes_same_work": "same_work", "published_in": "published_in_journal",
               "registers_trial": "trial_registered_for_record", "claims_priority_to": "patent_claims_priority_to",
               "regulates": "government_record_regulates_record", "supplements": "supplements",
               "is_version_of": "is_version_of", "derived_from": "derived_from", "part_of": "part_of",
               "supports": "source_supports_claim", "contradicts": "source_contradicts_claim"}
_ANCHOR_PATHS = ("extension.dataset_identifiers", "native_payload.datasets_used", "extension.trial_registry_ids",
                 "native_payload.clinical-trial-number", "native_payload.clinical_trial_numbers",
                 "native_payload.trial_registration_ids", "extension.priority_claims", "native_payload.ISSN",
                 "native_payload.issn", "extension.venue_issn", "extension.patent_citations",
                 "extension.non_patent_citations", "citation_edges", "native_payload.referenced_works")


def _reanchor(records: Mapping[str, Any], ref: EvidenceRef) -> EvidenceRef:
    """Point an IASR evidence reference at the record field that holds it verbatim."""
    if fragment_status(records, ref)[0]:
        return ref
    item = records.get(ref.record_id)
    if item is None:
        return ref
    if ref.field.startswith("native."):
        moved = EvidenceRef(ref.record_id, "native_payload." + ref.field[len("native."):], ref.value)
        if fragment_status(records, moved)[0]:
            return moved
    if ref.field.startswith("identifiers ("):
        for name, raw in dict(_attr(item, "identifiers", {}) or {}).items():
            keys = match_keys({name: raw})
            if any(ref.value in (v.split(",") if k == "issn" else [v]) for k, v in keys.items()):
                return EvidenceRef(ref.record_id, f"identifiers.{name}", str(raw))
    for path in _ANCHOR_PATHS:
        moved = EvidenceRef(ref.record_id, path, ref.value)
        if value_at(item, path) is not None and fragment_status(records, moved)[0]:
            return moved
    return ref


def from_atomic(relationship: AtomicRelationship, records: Mapping[str, Any] | Iterable[Any],
                *, claim_scope: str | None = None) -> RelationshipRecord:
    """Convert one ``facet_reasoning.AtomicRelationship`` into a typed record."""
    if not isinstance(records, Mapping):
        records = records_by_id(records)
    src_item = records.get(relationship.source_record_id)
    if src_item is None:
        raise ValueError("The relationship's source record is not in the supplied records.")
    source = record_endpoint(src_item)
    relation = _ATOMIC_MAP.get(relationship.relation)
    if relationship.relation == "uses_dataset":
        tgt_item = records.get(relationship.target_record_id or "")
        if tgt_item is not None and source.record_kind == "article":
            relation, source = "dataset_supports_publication", record_endpoint(tgt_item)
            target = record_endpoint(src_item)
        else:
            relation = "record_uses_dataset"
            target = record_endpoint(tgt_item) if tgt_item is not None else None
    elif relationship.target_claim_id:
        target = Endpoint("claim", relationship.target_claim_id)
    else:
        tgt_item = records.get(relationship.target_record_id or "")
        target = record_endpoint(tgt_item) if tgt_item is not None else None
    if target is None:  # declared target not in the corpus: keep the declared identifier, assume no kind
        want = RELATION_SPECS[relation][1][1]
        declared = relationship.evidence[0].value if relationship.evidence else "unknown"
        target = Endpoint("record", "unresolved:" + declared, want if want != ANY else "unresolved")
    origin = relationship.basis
    fragments = [_reanchor(records, ref) for ref in relationship.evidence]
    if relationship.abstained:
        spec = RELATION_SPECS[relation]
        inputs = relationship_inputs(verified_fragments=0)
        return RelationshipRecord(
            relationship_id=_rid(relation, source, target, origin), relation=relation, source=source, target=target,
            direction="symmetric" if spec[2] else "directed", status="abstained", evidence=(),
            confidence=derive_profile(origin, inputs),
            provenance=RelationshipProvenance(origin, "facet_reasoning", derived_from=relationship.relation),
            explanation=Explanation(f"{relationship.relation} not established", tuple(fragments),
                                    tuple(r.detail for r in relationship.reasons), False,
                                    tuple(relationship.missing_evidence)),
            caveat=spec[3], missing_evidence=tuple(relationship.missing_evidence))
    built = build_relationship(relation, source, target, fragments=fragments, origin=origin, records=records,
                               claim_scope=claim_scope, temporal_status=relationship.temporal.status,
                               method="facet_reasoning:" + relationship.relation)
    return built


def build_claim_relationship(item: Any, claim_id: str, quote: str, *, stance: str,
                             records: Mapping[str, Any] | Iterable[Any], claim_level: str | None = None,
                             claim_scope: str | None = "scientific_finding",
                             open_contradictions: int = 0) -> RelationshipRecord:
    """Supports/contradicts from one verbatim quote, with the claim's causal level enforced (PI-07).

    The study design comes only from the record's own ``extension.study_design``.
    A claim made at a causal level is supported only by a statement at a level
    that can support it; otherwise the record abstains and says which level
    the quote reached.
    """
    relation = {"supports": "source_supports_claim", "contradicts": "source_contradicts_claim"}.get(stance)
    if relation is None:
        raise ValueError("stance must be supports or contradicts")
    fragment = fragment_from_quote(item, quote)
    design = str((_attr(item, "extension", {}) or {}).get("study_design") or "")
    level = classify_causal_level(quote, study_design=design).level if fragment else None
    supported, why = None, ""
    if claim_level and fragment and stance == "supports":
        support = assess_causal_support(claim_level, [(fragment, design)])
        supported, why = support.supported, support.explanation
    return build_relationship(relation, record_endpoint(item), Endpoint("claim", claim_id),
                              fragments=[fragment] if fragment else [EvidenceRef(str(_attr(item, "record_id", "")),
                                                                                 "passage text", quote)],
                              origin="evidence_statement", records=records, claim_scope=claim_scope,
                              causal_level=level if level in CAUSAL_LEVELS and supported is not False else None,
                              causal_supported=supported, causal_explanation=why,
                              open_contradictions=open_contradictions, method="build_claim_relationship")
