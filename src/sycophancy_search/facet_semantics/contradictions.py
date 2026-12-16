"""Contradiction tracking across source types (PI-08).

Two kinds of conflict are tracked, and each keeps *why* the records conflict:

* **attribute conflicts**: two records state different values for the same
  attribute of the same subject (a trial's status in the registry versus an
  article, a patent's legal status in two registers, a docket's disposition in
  a court record versus a news report). Time-varying attributes with
  different ``as_of`` dates become ``possibly_superseded``, not a conflict;
* **stance conflicts**: one verified relationship supports a claim and another
  contradicts it. When both sides carry study context, the existing
  ``disagreement_engine.compare_findings`` decides whether they are comparable
  at all, so differing populations or outcomes are shown as such rather than as
  a contradiction.

Nothing is resolved silently. Where one source type issues the attribute (the
registry for a trial's status, the court for its docket), that is shown as an
authority note next to the conflict; both sides stay visible. Assertions whose
fragment is not found verbatim in the record are excluded and listed, so no
conflict is invented from text the records do not hold.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping
import hashlib
import json

from ..disagreement_engine import compare_findings
from ..facet_reasoning import EvidenceRef, _norm
from .fragments import fragment_status, records_by_id
from .relationships import RelationshipRecord

TIME_VARYING = frozenset({"status", "overall_status", "case_status", "legal_status", "enrollment", "assignee",
                          "retraction_status", "recruitment_status", "effective_date"})
# attribute -> source kind that issues it (shown, never used to drop the other side)
ISSUING_SOURCE = {"overall_status": "clinical_trial_record", "recruitment_status": "clinical_trial_record",
                  "enrollment": "clinical_trial_record", "case_status": "court_record",
                  "disposition": "court_record", "legal_status": "patent_register",
                  "retraction_status": "article_publisher_notice", "effective_date": "government_record",
                  "status": "issuing_body"}


@dataclass(frozen=True)
class AttributeAssertion:
    record_id: str
    source_kind: str                   # contract kind of the record making the statement
    subject: str                       # what the statement is about (an NCT id, a patent number, a docket)
    attribute: str
    value: str
    fragment: EvidenceRef
    as_of: str | None = None


@dataclass(frozen=True)
class ContradictionSide:
    record_id: str
    source_kind: str
    value: str
    fragment: EvidenceRef
    as_of: str | None = None


@dataclass(frozen=True)
class Contradiction:
    contradiction_id: str
    kind: str                          # value_conflict | possibly_superseded | stance_conflict | not_comparable
    subject: str
    attribute: str
    sides: tuple[ContradictionSide, ...]
    why: str
    status: str = "unresolved"
    authority_note: str = ""
    comparability: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"contradiction_id": self.contradiction_id, "kind": self.kind, "subject": self.subject,
                "attribute": self.attribute, "why": self.why, "status": self.status,
                "authority_note": self.authority_note, "comparability": self.comparability,
                "sides": [{**s.__dict__, "fragment": s.fragment.__dict__} for s in self.sides]}

    def summary_line(self) -> str:
        parts = "; ".join(f"{s.source_kind} {s.record_id} says {s.value!r}"
                          + (f" (as of {s.as_of})" if s.as_of else "") for s in self.sides)
        return f"[{self.kind}] {self.subject} / {self.attribute}: {parts}. {self.why}" + (
            f" {self.authority_note}" if self.authority_note else "")


@dataclass(frozen=True)
class ContradictionReport:
    contradictions: tuple[Contradiction, ...]
    excluded: tuple[dict[str, str], ...]

    def open_count(self, subject: str) -> int:
        return sum(1 for c in self.contradictions
                   if c.subject == subject and c.kind in ("value_conflict", "stance_conflict"))

    def to_dict(self) -> dict[str, Any]:
        return {"contradictions": [c.to_dict() for c in self.contradictions], "excluded": list(self.excluded),
                "lines": [c.summary_line() for c in self.contradictions],
                "note": "Contradictions are shown with both sides; none is resolved automatically."}


def _cid(*parts: Any) -> str:
    return "con_" + hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _value_key(value: str) -> str:
    return _norm(value).replace("-", " ").replace("_", " ")


def track_attribute_conflicts(assertions: Iterable[AttributeAssertion],
                              records: Mapping[str, Any] | Iterable[Any]) -> tuple[list[Contradiction], list[dict]]:
    if not isinstance(records, Mapping):
        records = records_by_id(records)
    groups: dict[tuple[str, str], list[AttributeAssertion]] = {}
    excluded = []
    for a in assertions:
        ok, why = fragment_status(records, a.fragment)
        if ok and a.fragment.record_id != a.record_id:
            ok, why = False, "The fragment belongs to another record."
        if ok and _value_key(a.value) not in _value_key(a.fragment.value):
            ok, why = False, f"The fragment does not state the value {a.value!r}."
        if not ok:
            excluded.append({"record_id": a.record_id, "attribute": a.attribute, "reason": why})
            continue
        groups.setdefault((_norm(a.subject), a.attribute), []).append(a)
    found = []
    for (subject, attribute), members in groups.items():
        values = {}
        for a in members:
            values.setdefault(_value_key(a.value), []).append(a)
        if len(values) < 2:
            continue
        sides = tuple(ContradictionSide(a.record_id, a.source_kind, a.value, a.fragment, a.as_of)
                      for group in values.values() for a in group)
        dates = {a.as_of for a in members}
        issuer = ISSUING_SOURCE.get(attribute)
        authority = (f"The {issuer.replace('_', ' ')} issues {attribute}; check it first. Both statements stay "
                     "visible." if issuer else "")
        kinds = sorted({s.source_kind for s in sides})
        if attribute in TIME_VARYING and None not in dates and len(dates) > 1:
            kind = "possibly_superseded"
            why = (f"{attribute} changes over time and the statements are dated "
                   + ", ".join(sorted(str(d) for d in dates))
                   + "; the later one may supersede the earlier. Not treated as a contradiction until the dates "
                     "are checked.")
        else:
            kind = "value_conflict"
            why = (f"{len(values)} different values for {attribute} of {members[0].subject} from "
                   + ", ".join(kinds) + (" with the same or unknown dates." if attribute in TIME_VARYING else "."))
        found.append(Contradiction(_cid(subject, attribute, [s.record_id for s in sides]), kind,
                                   members[0].subject, attribute, sides, why, authority_note=authority))
    return found, excluded


def track_stance_conflicts(relationships: Iterable[RelationshipRecord],
                           findings: Mapping[str, Mapping[str, Any]] | None = None) -> list[Contradiction]:
    """Pair verified supports/contradicts records on the same claim; keep both quotes and the reason."""
    by_claim: dict[str, dict[str, list[RelationshipRecord]]] = {}
    for rel in relationships:
        if rel.status != "verified" or rel.relation not in ("source_supports_claim", "source_contradicts_claim"):
            continue
        by_claim.setdefault(rel.target.id, {}).setdefault(rel.relation, []).append(rel)
    out = []
    findings = findings or {}
    for claim_id, sides in by_claim.items():
        for pro in sides.get("source_supports_claim", []):
            for con in sides.get("source_contradicts_claim", []):
                if pro.source.id == con.source.id:
                    why = "The same record holds statements on both sides of the claim."
                else:
                    why = (f"{pro.source.record_kind} {pro.source.id} supports the claim while "
                           f"{con.source.record_kind} {con.source.id} contradicts it, each in its own quoted words.")
                kind, comparability = "stance_conflict", None
                fa, fb = findings.get(pro.source.id), findings.get(con.source.id)
                if fa and fb:
                    comparability = compare_findings(dict(fa), dict(fb))
                    if comparability["classification"] in ("not_comparable", "contextual_divergence"):
                        kind = "not_comparable"
                        why = comparability["reason"] + " " + why
                pair = tuple(ContradictionSide(r.source.id, r.source.record_kind,
                                               "supports" if r is pro else "contradicts", r.evidence[0])
                             for r in (pro, con))
                out.append(Contradiction(_cid(claim_id, pro.relationship_id, con.relationship_id), kind, claim_id,
                                         "stance", pair, why, comparability=comparability))
    return out


def track_contradictions(*, assertions: Iterable[AttributeAssertion] = (),
                         relationships: Iterable[RelationshipRecord] = (),
                         records: Mapping[str, Any] | Iterable[Any] = (),
                         findings: Mapping[str, Mapping[str, Any]] | None = None) -> ContradictionReport:
    attribute, excluded = track_attribute_conflicts(assertions, records)
    stance = track_stance_conflicts(relationships, findings)
    return ContradictionReport(tuple(attribute + stance), tuple(excluded))
