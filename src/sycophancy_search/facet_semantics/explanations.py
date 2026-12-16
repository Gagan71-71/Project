"""Explanations that trace every statement to source fragments (PI-10).

An :class:`Explanation` pairs a plain-language statement with the fragments it
rests on and the reasoning steps between them. ``traced`` is true only when
every fragment was found verbatim in its record. Callers must not present an
untraced explanation as evidence; synthesis turns it into an abstention.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from ..facet_reasoning import EvidenceRef
from .fragments import verify_fragments


@dataclass(frozen=True)
class Explanation:
    statement: str
    fragments: tuple[EvidenceRef, ...]
    steps: tuple[str, ...]
    traced: bool
    untraced_reasons: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.statement.strip():
            raise ValueError("An explanation needs a statement.")
        if self.traced and not self.fragments:
            raise ValueError("A traced explanation must point to at least one source fragment.")

    def to_dict(self) -> dict[str, Any]:
        return {"statement": self.statement, "traced": self.traced, "steps": list(self.steps),
                "fragments": [f.__dict__ for f in self.fragments], "untraced_reasons": list(self.untraced_reasons)}


def explain(statement: str, fragments: Iterable[EvidenceRef], steps: Iterable[str],
            records: Mapping[str, Any]) -> Explanation:
    """Build an explanation; it is traced only if every fragment resolves in ``records``."""
    fragments = tuple(fragments)
    ok, failed = verify_fragments(records, fragments)
    traced = bool(fragments) and not failed
    if not fragments:
        failed = ["No source fragment was supplied."]
    return Explanation(statement, tuple(ok) if traced else fragments, tuple(steps), traced, tuple(failed))
