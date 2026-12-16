"""Evidence-bound synthesis: every emitted statement traces to source fragments (PI-10, PI-05).

``build_synthesis`` turns typed relationships, contradictions and evidence
contracts into statements. A statement is emitted only when its explanation is
traced to verbatim fragments; everything else is listed as an abstention with
the missing evidence. Hypotheses are listed apart and marked as not evidence.
Statements about primary sources carry the source's provenance line
(jurisdiction, issuing body, docket or registry id, status, and whether it came
from the issuer or a mirror).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from .contracts import PRIMARY_KINDS, contract_for_item
from .contradictions import ContradictionReport
from .explanations import Explanation, explain
from .fragments import records_by_id
from .relationships import RelationshipRecord


@dataclass(frozen=True)
class SynthesisStatement:
    text: str
    kind: str                          # relationship | contradiction
    explanation: Explanation
    confidence: str
    provenance_lines: tuple[str, ...] = ()
    caveat: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "kind": self.kind, "confidence": self.confidence,
                "explanation": self.explanation.to_dict(), "provenance_lines": list(self.provenance_lines),
                "caveat": self.caveat}


def _provenance_lines(rel: RelationshipRecord, lines: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(lines[e.id] for e in (rel.source, rel.target) if e.kind == "record" and e.id in lines)


def build_synthesis(items: Iterable[Any], relationships: Iterable[RelationshipRecord] = (),
                    contradictions: ContradictionReport | None = None) -> dict[str, Any]:
    records = records_by_id(items)
    provenance: dict[str, str] = {}
    contract_problems = {}
    for rid, item in records.items():
        try:
            result = contract_for_item(item)
        except ValueError:
            continue
        if result.kind in PRIMARY_KINDS:
            if result.valid:
                provenance[rid] = result.provenance_line
            else:
                provenance[rid] = (f"{result.kind.replace('_', ' ')} {rid}: provenance incomplete ("
                                   + "; ".join(p.detail for p in result.problems) + ")")
        if not result.valid:
            contract_problems[rid] = [p.__dict__ for p in result.problems]
    statements, hypotheses, abstentions = [], [], []
    for rel in relationships:
        if rel.status == "abstained":
            abstentions.append({"relationship_id": rel.relationship_id, "relation": rel.relation,
                                "missing_evidence": list(rel.missing_evidence)})
            continue
        if rel.status == "hypothesis":
            hypotheses.append({"relationship_id": rel.relationship_id, "relation": rel.relation,
                               "note": rel.hypothesis_note, "is_evidence": False})
            continue
        explanation = explain(rel.explanation.statement, rel.evidence, rel.explanation.steps, records)
        if not explanation.traced:
            abstentions.append({"relationship_id": rel.relationship_id, "relation": rel.relation,
                                "missing_evidence": list(explanation.untraced_reasons)})
            continue
        quote = "; ".join(f"\"{f.value}\" ({f.record_id}, {f.field})" for f in explanation.fragments)
        level = f" [causal level: {rel.causal_level.replace('_', ' ')}]" if rel.causal_level else ""
        statements.append(SynthesisStatement(f"{explanation.statement}{level} — evidence: {quote}", "relationship",
                                             explanation, rel.confidence.level, _provenance_lines(rel, provenance),
                                             rel.caveat))
    for con in (contradictions.contradictions if contradictions else ()):
        explanation = explain(con.summary_line(), [s.fragment for s in con.sides], [con.why], records)
        if not explanation.traced:
            abstentions.append({"contradiction_id": con.contradiction_id,
                                "missing_evidence": list(explanation.untraced_reasons)})
            continue
        lines = tuple(provenance[s.record_id] for s in con.sides if s.record_id in provenance)
        statements.append(SynthesisStatement(con.summary_line(), "contradiction", explanation, "unresolved", lines))
    return {"statements": [s.to_dict() for s in statements], "hypotheses": hypotheses, "abstentions": abstentions,
            "contract_problems": contract_problems,
            "rule": "Only statements traced to verbatim source fragments are emitted; hypotheses are not evidence."}
