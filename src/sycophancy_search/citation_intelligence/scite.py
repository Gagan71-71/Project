"""Optional Scite citation-statement adapter (interface only; refuses by default).

Scite's indexed citation statements are a proprietary, partner-sourced data
asset. This adapter therefore:

* refuses to run without BOTH an API key and an explicit ``permitted_use_confirmed``
  flag set by the operator who holds the licence (an environment variable alone
  is not consent -- the flag must be passed in code);
* performs no network I/O itself. ``api.scite.ai`` is not on the provider egress
  allowlist; the operator must inject a ``transport`` callable that implements
  their licensed access path;
* never fabricates citation statements: a statement is returned only if the
  response supplies a non-empty snippet and both DOIs; anything else is counted
  in ``coverage.rejected`` with a reason, never silently dropped or filled in;
* never claims equivalence with Scite's corpus: results carry provenance and an
  explicit "partial, unmeasured recall" note.
"""
from __future__ import annotations

from typing import Any, Callable

from .identity import normalize_doi

SCHEMA_VERSION = "scite_statements/1.0"
ALLOWED_CLASSES = {"supporting", "contrasting", "mentioning"}


class SciteUnavailable(RuntimeError):
    """Raised when the adapter is not authorised or not configured."""


class SciteAdapter:
    def __init__(self, api_key: str | None = None, *, permitted_use_confirmed: bool = False,
                 transport: Callable[[str, dict[str, Any], dict[str, str]], Any] | None = None):
        key = (api_key or "").strip()
        if not key:
            raise SciteUnavailable("Scite adapter disabled: no API key supplied")
        if permitted_use_confirmed is not True:
            raise SciteUnavailable("Scite adapter disabled: permitted use not explicitly confirmed")
        if transport is None or not callable(transport):
            raise SciteUnavailable("Scite adapter disabled: no licensed transport configured "
                                   "(api.scite.ai is not on the provider egress allowlist)")
        self._key = key
        self._transport = transport

    def __repr__(self) -> str:  # never leak the key
        return "SciteAdapter(configured=True)"

    def citation_statements(self, target_doi: str) -> dict[str, Any]:
        doi = normalize_doi(target_doi)
        if not doi:
            raise ValueError("A DOI is required")
        try:
            raw = self._transport("/citations/doi/" + doi, {}, {"Authorization": "Bearer " + self._key})
        except Exception as exc:
            return {"schema_version": SCHEMA_VERSION, "target_doi": doi, "status": "unavailable",
                    "statements": [], "error_type": type(exc).__name__,
                    "coverage": {"received": 0, "accepted": 0, "rejected": {}},
                    "provenance": {"source": "scite", "access": "operator_licensed_transport"}}
        return parse_scite_statements(raw, doi)


def parse_scite_statements(raw: Any, target_doi: str) -> dict[str, Any]:
    """Validate a Scite-style payload; reject (and count) anything incomplete."""
    doi = normalize_doi(target_doi)
    items = raw.get("citations") if isinstance(raw, dict) else None
    rejected: dict[str, int] = {}
    statements = []

    def reject(reason: str) -> None:
        rejected[reason] = rejected.get(reason, 0) + 1

    if not isinstance(items, list):
        return {"schema_version": SCHEMA_VERSION, "target_doi": doi, "status": "malformed_response",
                "statements": [], "coverage": {"received": 0, "accepted": 0, "rejected": {"malformed_response": 1}},
                "provenance": {"source": "scite", "access": "operator_licensed_transport"},
                "note": "No statements were inferred or generated locally."}
    for it in items:
        if not isinstance(it, dict):
            reject("not_an_object"); continue
        snippet = str(it.get("snippet") or "").strip()
        source = normalize_doi(it.get("source") or it.get("source_doi"))
        target = normalize_doi(it.get("target") or it.get("target_doi") or doi)
        if not snippet:
            reject("missing_snippet"); continue
        if not source:
            reject("missing_source_doi"); continue
        if target != doi:
            reject("target_doi_mismatch"); continue
        cls = str(it.get("type") or it.get("classification") or "").strip().lower()
        statements.append({"source_doi": source, "target_doi": target, "snippet": snippet,
                           "classification": cls if cls in ALLOWED_CLASSES else "unclassified",
                           "classification_origin": "scite" if cls in ALLOWED_CLASSES else "none",
                           "section": it.get("section") or None})
    statements.sort(key=lambda s: (s["source_doi"], s["snippet"]))
    return {"schema_version": SCHEMA_VERSION, "target_doi": doi, "status": "ok",
            "statements": statements,
            "coverage": {"received": len(items), "accepted": len(statements), "rejected": dict(sorted(rejected.items()))},
            "provenance": {"source": "scite", "access": "operator_licensed_transport"},
            "note": "Statements are reproduced from the licensed source only; recall versus Scite's full index is unmeasured."}
