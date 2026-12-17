"""Provider status as the user sees it: eight plain states, never folded into "no results".

Internal statuses from :mod:`providers` and :mod:`facets.search` map onto:

=====================  ==================================================================
successful             searched and returned records
no results             searched successfully, nothing matched
rate limited           the provider asked us to slow down (HTTP 429)
unavailable            the provider failed or timed out, or the failure is unclassified
credential blocked     a required key is missing or the provider refused our credentials
egress blocked         this build's network policy does not allow reaching the provider
skipped                deliberately not called (paused provider, facet not selected)
not tested             no search has run against it in this session
=====================  ==================================================================

An unknown internal status maps to ``unavailable``: nothing unrecognised is ever shown as a
success. The owner also sees the internal status code and the redacted error detail; a tester
sees only the plain label and explanation.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from ..ui_role import OWNER, TESTER, scrub_for_tester

STATES = ("successful", "no_results", "rate_limited", "unavailable", "credential_blocked", "egress_blocked",
          "skipped", "not_tested")
LABELS = {"successful": "Successful", "no_results": "No results", "rate_limited": "Rate limited",
          "unavailable": "Unavailable", "credential_blocked": "Credential blocked", "egress_blocked": "Egress blocked",
          "skipped": "Skipped", "not_tested": "Not tested"}
EXPLANATIONS = {
    "successful": "Searched; records returned.",
    "no_results": "Searched successfully; nothing matched this question.",
    "rate_limited": "The provider asked us to slow down. Try again later; results may be incomplete.",
    "unavailable": "The provider could not be searched just now. Its results are missing, not empty.",
    "credential_blocked": "A required access key is missing or was refused. Its results are missing, not empty.",
    "egress_blocked": "This build is not allowed to reach this provider. Its results are missing, not empty.",
    "skipped": "Not searched on purpose (paused, or its facet was not selected).",
    "not_tested": "No search has been run against this provider yet.",
}
_INTERNAL = {
    "success": "successful", "zero_results": "no_results", "rate_limited": "rate_limited",
    "provider_unavailable": "unavailable", "error": "unavailable",
    "blocked_missing_credential": "credential_blocked", "blocked_provider_refused": "credential_blocked",
    "credentials_missing": "credential_blocked", "access_refused": "credential_blocked",
    "blocked_invalid_credential": "credential_blocked", "credentials_invalid": "credential_blocked",
    "provider_timeout": "unavailable", "timeout": "unavailable",
    "provider_malformed_response": "unavailable", "malformed_response": "unavailable",
    "blocked_egress_not_configured": "egress_blocked", "blocked_egress_host_not_allowed": "egress_blocked",
    "blocked_egress_dns_failed": "egress_blocked", "egress_blocked": "egress_blocked",
    "blocked_egress_proxy_unreachable": "egress_blocked",
    "blocked_tls_failed": "unavailable", "tls_failed": "unavailable",
    "quota_exhausted": "rate_limited",
    "provider_paused": "skipped", "paused": "skipped", "skipped": "skipped",
    "not_run": "not_tested", "not_tested": "not_tested",
}
NOT_SUCCESS = frozenset(STATES) - {"successful", "no_results"}


def user_state(status: Any) -> str:
    """Map an internal provider status to one of :data:`STATES` (unknown -> ``unavailable``)."""
    return _INTERNAL.get(str(status or "").strip(), "unavailable")


def status_rows(diagnostics: Iterable[Mapping[str, Any]], *, role: str = OWNER,
                facet_labels: Mapping[str, str] | None = None,
                registry: Mapping[str, Iterable[str]] | None = None,
                selected_facets: Iterable[str] | None = None) -> list[dict[str, Any]]:
    """One display row per provider; providers in ``registry`` that did not run are skipped/not tested."""
    labels = facet_labels or {}
    rows, seen = [], set()
    for d in diagnostics:
        state = user_state(d.get("status"))
        facet, provider = str(d.get("facet") or ""), str(d.get("provider") or "")
        seen.add((facet, provider))
        row = {"facet": labels.get(facet, facet), "provider": provider, "status": LABELS[state],
               "records": int(d.get("records_returned") or 0) if state in {"successful", "no_results"} else None,
               "what it means": EXPLANATIONS[state]}
        if role != TESTER:
            row["code"] = str(d.get("status") or "")
            detail = str(d.get("error") or "")
            codes = [c for c in (d.get("http_statuses") or []) if c is not None]
            row["detail"] = (detail + (f" (HTTP {', '.join(map(str, codes))})" if codes else "")).strip()
        rows.append(row)
    if registry:
        chosen = set(selected_facets) if selected_facets is not None else None
        for facet, providers in registry.items():
            for provider in providers:
                if (facet, provider) in seen:
                    continue
                state = "skipped" if chosen is not None and facet not in chosen else "not_tested"
                row = {"facet": labels.get(facet, facet), "provider": provider, "status": LABELS[state],
                       "records": None, "what it means": EXPLANATIONS[state]}
                if role != TESTER:
                    row["code"] = "facet_not_selected" if state == "skipped" else "not_run"
                    row["detail"] = ""
                rows.append(row)
    if role == TESTER:
        for row in rows:
            row["what it means"] = scrub_for_tester(row["what it means"])
    return rows


def summary(rows: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    counts = {LABELS[s]: 0 for s in STATES}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {k: v for k, v in counts.items() if v}


def render_provider_status(st, diagnostics: Iterable[Mapping[str, Any]] | None, *, role: str = OWNER,
                           facet_labels: Mapping[str, str] | None = None,
                           registry: Mapping[str, Iterable[str]] | None = None,
                           selected_facets: Iterable[str] | None = None) -> list[dict[str, Any]]:
    """Render the status table (and a one-line summary); returns the rows shown."""
    rows = status_rows(diagnostics or [], role=role, facet_labels=facet_labels, registry=registry,
                       selected_facets=selected_facets)
    st.subheader("Provider status")
    if not rows:
        st.info("No providers are configured.")
        return rows
    counts = summary(rows)
    st.caption(" · ".join(f"{label}: {n}" for label, n in counts.items()))
    missing = [r for r in rows if r["status"] in {LABELS[s] for s in NOT_SUCCESS - {"skipped", "not_tested"}}]
    if missing:
        st.warning(f"{len(missing)} provider(s) could not be searched. Their results are missing, not empty; "
                   "see the table for why.")
    st.table([{k: ("" if v is None else v) for k, v in row.items()} for row in rows])
    return rows
