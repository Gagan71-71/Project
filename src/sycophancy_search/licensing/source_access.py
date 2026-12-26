"""Per-source licence and access classification with evidence (roadmap RS-08).

Each scholarly provider adapter keeps the licence/access facts it was given in
``record["access_evidence"]`` (``{"provider", "field", "value"}`` items, copied
verbatim). This module turns that evidence into a classification for one source:

* ``licence``: ``declared`` (with the normalised licence term and its kind) or
  ``unknown``. A licence is only ever taken from an explicit licence field. Open
  access, a PMC listing or a free PDF never implies a licence.
* ``access``: ``open_access`` or ``not_open_access`` only when the provider says
  so explicitly (``is_oa`` / ``isOpenAccess``); otherwise ``unknown``.

Every classification carries the evidence items it was derived from. Records
from different providers are never merged here: ``source_access_by_provider``
keeps one classification per provider, so disagreements stay visible.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from .trident_licence_core import normalise_term

SCHEMA = "source-access/1"
UNKNOWN = "unknown"

# Provider fields that state a licence, and fields that state open-access status.
_LICENCE_FIELDS = {"primary_location.license", "license", "openAccessPdf.license"}
_ACCESS_FLAG_FIELDS = {"primary_location.is_oa", "isOpenAccess"}

# Anchored to the start of the value, so a look-alike host or a link inside a query string is not read as CC.
_CC_HOST = r"^(?:https?://)?(?:www\.)?creativecommons\.org/"
_CC_URL = re.compile(_CC_HOST + r"licenses/([a-z-]+)/(\d(?:\.\d)?)(?![\w.])[\w./?=&#-]*$", re.I)
_CC0_URL = re.compile(_CC_HOST + r"publicdomain/zero/(\d\.\d)(?![\w.])[\w./?=&#-]*$", re.I)


def _licence_text(value: Any) -> list[str]:
    """Licence strings from one evidence value (a string, or Crossref's list of dicts)."""
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, Mapping):
        url = value.get("URL") or value.get("url")
        return [str(url).strip()] if url else []
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            out.extend(_licence_text(item))
        return out
    return []


def normalise_licence(text: str) -> dict[str, str]:
    """Normalise a licence string or URL. Unrecognised text stays as given, marked unrecognised."""
    raw = str(text or "").strip()
    probe = raw
    cc0 = _CC0_URL.search(raw)
    cc = _CC_URL.search(raw)
    if cc0:
        probe = f"CC0 {cc0.group(1)}"
    elif cc:
        probe = f"CC {cc.group(1).upper().replace('-', ' ')} {cc.group(2)}"
    kind, term = normalise_term(probe)
    if kind == "unrecognised":
        term = raw
    return {"kind": kind, "term": term, "raw": raw}


def _flag(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().casefold()
    if text in {"y", "yes", "true", "1"}:
        return True
    if text in {"n", "no", "false", "0"}:
        return False
    return None


def classify_source_access(evidence: Iterable[Mapping[str, Any]], provider: str = "") -> dict[str, Any]:
    """Classify one source's licence and access from its evidence items."""
    items = [dict(e) for e in evidence or () if isinstance(e, Mapping)]
    licence_items = [e for e in items if e.get("field") in _LICENCE_FIELDS]
    terms: list[dict[str, str]] = []
    for item in licence_items:
        for text in _licence_text(item.get("value")):
            normalised = normalise_licence(text)
            if normalised["term"] and normalised not in terms:
                terms.append(normalised)
    flags = [(e, _flag(e.get("value"))) for e in items if e.get("field") in _ACCESS_FLAG_FIELDS]
    stated = {flag for _, flag in flags if flag is not None}
    if stated == {True}:
        access_status = "open_access"
    elif stated == {False}:
        access_status = "not_open_access"
    elif stated == {True, False}:
        access_status = "conflicting"
    else:
        access_status = UNKNOWN
    return {
        "schema": SCHEMA,
        "provider": provider or next((str(e.get("provider")) for e in items if e.get("provider")), ""),
        "licence": {
            "status": "declared" if terms else UNKNOWN,
            "terms": terms,
            "evidence": licence_items,
            "note": ("Licence taken only from the provider's licence field." if terms else
                     "No licence field from this provider; open access or a PMC listing does not imply one."),
        },
        "access": {
            "status": access_status,
            "evidence": [e for e, _ in flags] + [e for e in items if e.get("field") not in _LICENCE_FIELDS
                                                 and e.get("field") not in _ACCESS_FLAG_FIELDS],
        },
    }


def source_access_by_provider(records: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """One classification per provider for records describing the same work.

    Evidence from records of the same provider is pooled; different providers are
    kept apart, so a licence one provider states is never attributed to another.
    """
    pooled: dict[str, list[Mapping[str, Any]]] = {}
    for record in records or ():
        provider = str(record.get("source") or record.get("provider") or "unknown")
        pooled.setdefault(provider, [])
        pooled[provider].extend(record.get("access_evidence") or [])
    return {provider: classify_source_access(items, provider) for provider, items in pooled.items()}


def attach_source_access(record: dict[str, Any]) -> dict[str, Any]:
    """Store the classification on a provider record (``record["source_access"]``)."""
    provider = str(record.get("source") or record.get("provider") or "unknown")
    record["source_access"] = {provider: classify_source_access(record.get("access_evidence") or [], provider)}
    return record
