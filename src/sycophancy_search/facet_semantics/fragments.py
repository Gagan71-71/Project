"""Source fragments: the smallest piece of a record a statement can point to.

A fragment is the existing :class:`~sycophancy_search.facet_reasoning.EvidenceRef`
(record id, field path, verbatim value). This module only adds a resolver that
checks the value really is in that field of that record, so every relationship
and synthesis statement can be traced back to source text (PI-10).
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from ..facet_reasoning import EvidenceRef, _attr, _norm, locate_quote

_SEGMENT = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


def value_at(item: Any, path: str) -> Any:
    """Return the value at a dotted path such as ``extension.claims[0].text``; ``None`` if absent."""
    current: Any = item
    for name, index in _SEGMENT.findall(str(path or "")):
        if current is None:
            return None
        if index:
            if not isinstance(current, (list, tuple)) or int(index) >= len(current):
                return None
            current = current[int(index)]
        elif isinstance(current, Mapping):
            current = current.get(name)
        else:
            current = getattr(current, name, None)
    return current


def _as_text(value: Any) -> str:
    if isinstance(value, Mapping):
        for key in ("text", "quote", "value", "status", "name"):
            if isinstance(value.get(key), str):
                return value[key]
        return " ".join(str(v) for v in value.values() if isinstance(v, (str, int)) and not isinstance(v, bool))
    if isinstance(value, (list, tuple)):
        return " ".join(_as_text(v) for v in value)
    if value is None or isinstance(value, bool):
        return "" if value is None else str(value).lower()
    return str(value)


def fragment_status(records: Mapping[str, Any], fragment: EvidenceRef) -> tuple[bool, str]:
    """Check one fragment against its record. Returns ``(verified, reason)``."""
    if not str(fragment.value or "").strip():
        return False, "The fragment has no text."
    item = records.get(fragment.record_id)
    if item is None:
        return False, f"Record {fragment.record_id} is not in the supplied corpus."
    if str(fragment.field).startswith("title"):
        return False, "Titles are never evidence fragments."
    held = _as_text(value_at(item, fragment.field))
    if not held.strip():
        return False, f"Record {fragment.record_id} has no value at {fragment.field}."
    if _norm(fragment.value) not in _norm(held):
        return False, f"The fragment text is not in {fragment.field} of {fragment.record_id}."
    return True, f"Found verbatim in {fragment.field} of {fragment.record_id}."


def verify_fragments(records: Mapping[str, Any], fragments: Iterable[EvidenceRef]) -> tuple[list[EvidenceRef], list[str]]:
    """Split fragments into verified ones and the reasons the others failed."""
    ok, failed = [], []
    for fragment in fragments:
        verified, why = fragment_status(records, fragment)
        (ok.append(fragment) if verified else failed.append(why))
    return ok, failed


def fragment_from_quote(item: Any, quote: str) -> EvidenceRef | None:
    """Locate a verbatim quote in a record's passage text and return its fragment, or ``None``."""
    field_name = locate_quote(item, quote)
    if field_name is None:
        return None
    return EvidenceRef(str(_attr(item, "record_id", "")), field_name, quote)


def records_by_id(items: Iterable[Any]) -> dict[str, Any]:
    return {str(_attr(item, "record_id", "")): item for item in items}
