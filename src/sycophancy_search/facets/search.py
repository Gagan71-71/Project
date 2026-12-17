"""Unified facet search: one entry point, per-provider diagnostics, no silent skips.

A provider that fails, lacks a credential or is refused by the proxy is reported
with that exact status. It is never folded into "zero results", and a facet with
no working provider is reported as such.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable
import time

from .. import providers as _transport
from ..unified_research_item import UnifiedResearchItem, FACETS
from . import archive_sources, datasets, journals, patent_sources, patents, primary_sources, reference_sources, uspto_odp
from .ranking import rank_items
from .schema import RESTRICTED_ACCESS_CLASSES, normalize_doi


def _scholarly(name: str) -> Callable[[str, int], list[UnifiedResearchItem]]:
    def run(query: str, per_page: int) -> list[UnifiedResearchItem]:
        rows = _transport.PROVIDERS[name](query, per_page)
        out = []
        for row in rows:
            doi = normalize_doi(row.get("doi"))
            native = dict(row)
            native.update({"record_type": "article", "provider": name,
                           "provenance": {"provider": name, "endpoint": name, "retrieval_method": "provider_api",
                                          "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                           "access_status": "abstract_available" if row.get("abstract") else "metadata_only",
                           "license_status": "licence_unknown",
                           "verification": {"identifier": "doi_present" if doi else "no_doi",
                                            "status": "registry_record_retrieved"},
                           "extension": {"kind": "article", "venue": row.get("venue") or "unknown",
                                         "publication_type": row.get("publication_type") or "unknown",
                                         "is_retracted": row.get("is_retracted")}})
            if doi:
                native["doi"] = doi
            try:
                out.append(UnifiedResearchItem.from_native(native, facet="articles", provider=name))
            except ValueError:
                continue
        return out
    return run


FACET_PROVIDERS: dict[str, dict[str, Callable[[str, int], list[UnifiedResearchItem]]]] = {
    # OpenAlex is first: it is the primary validation baseline. CORE widens open-access
    # coverage; Wikidata and Wikipedia are discovery-only reference sources.
    "articles": {**{name: _scholarly(name) for name in ("OpenAlex", "Crossref", "Semantic Scholar", "arXiv",
                                                        "Europe PMC", "PubMed")},
                 reference_sources.CORE_PROVIDER: reference_sources.search_core,
                 reference_sources.WIKIDATA_PROVIDER: reference_sources.search_wikidata,
                 reference_sources.WIKIPEDIA_PROVIDER: reference_sources.search_wikipedia},
    "datasets": {"DataCite": datasets.search_datacite, "Zenodo": datasets.search_zenodo},
    "journals": {"DOAJ": journals.search_doaj_journals, "Crossref Journals": journals.search_crossref_journals,
                 "OpenAlex Sources": journals.search_openalex_sources},
    # ODP is searched first; PatentsView stays listed so its pause is reported, not hidden.
    "patents_ip": {uspto_odp.PROVIDER: uspto_odp.search_uspto_odp,
                   "USPTO PatentsView": patents.search_patentsview,
                   patent_sources.EPO_PROVIDER: patent_sources.search_epo_ops,
                   patent_sources.LENS_PROVIDER: patent_sources.search_lens_patents,
                   patent_sources.OPENCORPORATES_PROVIDER: patent_sources.search_opencorporates},
    "primary_sources": {"Federal Register": primary_sources.search_federal_register,
                        "ClinicalTrials.gov": primary_sources.search_clinicaltrials,
                        "CourtListener": primary_sources.search_courtlistener,
                        archive_sources.GOVINFO_PROVIDER: archive_sources.search_govinfo,
                        archive_sources.CHRONAM_PROVIDER: archive_sources.search_chronicling_america,
                        archive_sources.SEC_PROVIDER: archive_sources.search_sec_edgar,
                        archive_sources.IA_PROVIDER: archive_sources.search_internet_archive,
                        archive_sources.DOCUMENTCLOUD_PROVIDER: archive_sources.search_documentcloud,
                        archive_sources.MUCKROCK_PROVIDER: archive_sources.search_muckrock},
}
assert set(FACET_PROVIDERS) == set(FACETS)


def _status_for(exc: Exception) -> str:
    if isinstance(exc, patents.ProviderPaused):
        return "provider_paused"
    if isinstance(exc, _transport.MissingProviderCredential):
        return "blocked_missing_credential"
    name = type(exc).__name__
    text = str(exc)
    if "SYCO_PUBLIC_EGRESS_PROXY" in text or name == "SecureEgressError":
        return "blocked_egress_not_configured"
    if "HTTP 429" in text:
        return "rate_limited"
    if "HTTP 401" in text or "HTTP 403" in text:
        return "blocked_provider_refused"
    return "error"


def _identity_keys(item: UnifiedResearchItem) -> set[str]:
    keys = set()
    for k, v in item.identifiers.items():
        if k in {"url"} or not v:
            continue
        value = normalize_doi(v) if "doi" in k else str(v).strip().lower()
        if value:
            keys.add(f"{item.facet}:{'doi' if 'doi' in k else k}:{value}")
    return keys


def deduplicate(items: Iterable[UnifiedResearchItem]) -> tuple[list[UnifiedResearchItem], list[dict[str, Any]]]:
    """Collapse records that share an exact persistent identifier within a facet."""
    kept: list[UnifiedResearchItem] = []
    owner: dict[str, int] = {}
    merges: list[dict[str, Any]] = []
    for item in items:
        keys = _identity_keys(item)
        hit = next((owner[k] for k in keys if k in owner), None)
        if hit is None:
            kept.append(item)
            for k in keys:
                owner[k] = len(kept) - 1
        else:
            merges.append({"kept": kept[hit].record_id, "kept_provider": kept[hit].provider,
                           "duplicate": item.record_id, "duplicate_provider": item.provider,
                           "shared_identifiers": sorted(k for k in keys if owner.get(k) == hit)})
            for k in keys:
                owner.setdefault(k, hit)
    return kept, merges


def run_facet_search(query: str, facets: Iterable[str] | None = None, *, per_provider: int = 20,
                     providers: dict[str, Iterable[str]] | None = None,
                     registry: dict[str, dict[str, Callable]] | None = None) -> dict[str, Any]:
    query = " ".join(str(query or "").split())
    if not query:
        raise ValueError("A search query is required.")
    registry = registry or FACET_PROVIDERS
    selected = list(facets or registry)
    unknown = [f for f in selected if f not in registry]
    if unknown:
        raise ValueError("Unknown facet(s): " + ", ".join(unknown))
    all_items: list[UnifiedResearchItem] = []
    diagnostics: list[dict[str, Any]] = []
    for facet in selected:
        names = list((providers or {}).get(facet) or registry[facet])
        for name in names:
            adapter = registry[facet].get(name)
            _transport._REQUEST_EVENTS.clear()
            started = time.perf_counter()
            status, error, count = "success", "", 0
            if adapter is None:
                status, error = "error", f"Unknown provider for {facet}"
            else:
                try:
                    rows = adapter(query, per_provider)
                    count = len(rows)
                    all_items.extend(rows)
                    status = "success" if count else "zero_results"
                except Exception as exc:  # each provider fails independently
                    status = _status_for(exc)
                    if facet == "articles":
                        # Scholarly providers use the shared transport classification, so
                        # a timeout, malformed answer or rejected key has its own status
                        # here exactly as in the article search.
                        shared, error_class = _transport.classify_provider_failure(exc, _transport._REQUEST_EVENTS)
                        # Keep the facet's own reading when the shared classifier has no
                        # specific evidence (an untyped error), so nothing gets vaguer.
                        if error_class != "unexpected_error":
                            status = shared
                    if status == "error" and any(
                            e.get("error") == "ProxyTunnelRefused" for e in _transport._REQUEST_EVENTS):
                        # Squid answered CONNECT with 403/407: the host is not on the egress allowlist.
                        status = "blocked_egress_host_not_allowed"
                    error = _transport._redact_text(f"{type(exc).__name__}: {exc}")
            events = [dict(x) for x in _transport._REQUEST_EVENTS]
            diagnostics.append({"facet": facet, "provider": name, "status": status,
                                "status_label": _transport.status_label(status), "records_returned": count,
                                "error": error, "request_count": len(events),
                                "http_statuses": [e.get("http_status") for e in events if e.get("http_status") is not None],
                                "cache_hits": sum(bool(e.get("cache_hit")) for e in events),
                                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1)})
    unique, merges = deduplicate(all_items)
    main = [i for i in unique if i.access_status not in RESTRICTED_ACCESS_CLASSES]
    restricted = [i for i in unique if i.access_status in RESTRICTED_ACCESS_CLASSES]
    facet_status = {}
    for facet in selected:
        rows = [d for d in diagnostics if d["facet"] == facet]
        ok = [d for d in rows if d["status"] in {"success", "zero_results"}]
        facet_status[facet] = ("available" if ok and len(ok) == len(rows) else
                               "partially_available" if ok else "unavailable")
    return {"query": query, "facets": selected, "results": rank_items(query, main),
            "restricted_results": rank_items(query, restricted), "duplicates_merged": merges,
            "provider_diagnostics": diagnostics, "facet_status": facet_status}
