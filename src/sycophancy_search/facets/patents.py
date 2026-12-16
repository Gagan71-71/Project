"""Patent and IP discovery (USPTO PatentsView PatentSearch API).

PatentsView's ``patent`` endpoint serves granted US patents, so records from it
are typed ``granted_patent`` on the source's own statement. Pre-grant
applications live in a different endpoint and are never merged with grants.
Legal status (in force, lapsed, expired) is not available from this source and
stays ``unknown``: a grant date is not evidence that a patent is in force.

The PatentSearch API requires a free key (``PATENTSVIEW_API_KEY``) issued by
PatentsView. Without it the adapter fails closed with ``MissingProviderCredential``
and the facet search records the provider as BLOCKED, never as zero results.

Paused upstream (checked 2026-12-16): USPTO moved PatentsView to its Open Data
Portal on 2026-03-20 and paused the PatentSearch API with no relaunch date
("search, APIs, visualizations, and support services will pause temporarily
starting March 20", USPTO notice, updated 2026-06-04). By 2026-12-16
``search.patentsview.org`` no longer resolved: Squid answered CONNECT 503 from
the Mac. Until USPTO publishes a replacement, the adapter raises
``ProviderPaused`` without any network call, and the facet search reports
``provider_paused``, never zero results. Old PatentSearch keys do not carry
over to the Open Data Portal. Set ``PATENTSVIEW_PAUSED = False`` only when a
working PatentSearch endpoint is confirmed again.

The patents facet now searches USPTO's Open Data Portal through
``facets.uspto_odp`` (``USPTO_ODP_API_KEY``) and keeps this adapter registered,
so PatentsView keeps showing as ``provider_paused`` instead of disappearing.
See docs/PATENT_DATA_SOURCES.md.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping
import json
import re

from .. import providers as _transport
from ..unified_research_item import UnifiedResearchItem
from .schema import (TypedRelationship, classify_access, classify_licence, normalize_doi,
                     normalize_patent_number, patent_document_status, provenance, stable_record_id)

PATENTSVIEW_ENDPOINT = "https://search.patentsview.org/api/v1/patent/"
PATENTSVIEW_PAUSED = True
PATENTSVIEW_PAUSE_NOTE = ("USPTO paused the PatentsView PatentSearch API on 2026-03-20 while PatentsView "
                          "moves to the USPTO Open Data Portal, and search.patentsview.org no longer "
                          "resolves. The patents facet searches the USPTO Open Data Portal instead.")
PATENTSVIEW_PAUSE_SOURCE = ("https://www.uspto.gov/subscription-center/2026/"
                            "patentsview-migrating-uspto-open-data-portal-march-20")


class ProviderPaused(RuntimeError):
    """The provider's own service is paused upstream; nothing was requested."""
PATENT_FIELDS = [
    "patent_id", "patent_title", "patent_abstract", "patent_date", "patent_type",
    "patent_num_times_cited_by_us_patents",
    "inventors.inventor_name_first", "inventors.inventor_name_last", "inventors.inventor_id",
    "assignees.assignee_organization", "assignees.assignee_id",
    "cpc_current.cpc_group_id", "application.application_id", "application.filing_date",
]


def _name(first: Any, last: Any) -> str:
    return " ".join(x for x in (str(first or "").strip(), str(last or "").strip()) if x)


def _patentsview_item(row: Mapping[str, Any], query: str) -> UnifiedResearchItem | None:
    title = str(row.get("patent_title") or "").strip()
    pid = str(row.get("patent_id") or "").strip()
    if not title or not pid:
        return None
    norm = normalize_patent_number(pid, jurisdiction="US")
    inventors = [{"name": _name(i.get("inventor_name_first"), i.get("inventor_name_last")),
                  "role": "inventor", "source_id": i.get("inventor_id", "")}
                 for i in row.get("inventors") or [] if isinstance(i, Mapping)]
    assignees = [{"name": a.get("assignee_organization") or "", "role": "assignee",
                  "source_id": a.get("assignee_id", ""),
                  "caveat": "PatentsView notes its assignee index may be incomplete for the 2025-03-31 data update."}
                 for a in row.get("assignees") or [] if isinstance(a, Mapping) and a.get("assignee_organization")]
    applications = [a for a in row.get("application") or [] if isinstance(a, Mapping)]
    filing = next((a.get("filing_date") for a in applications if a.get("filing_date")), None)
    app_no = next((str(a.get("application_id")) for a in applications if a.get("application_id")), "")
    cpcs = sorted({c.get("cpc_group_id", "") for c in row.get("cpc_current") or []
                   if isinstance(c, Mapping) and c.get("cpc_group_id")})
    summary = str(row.get("patent_abstract") or "").strip()
    identifiers = {"patent_number": norm.get("normalized", f"US{pid}")}
    if app_no:
        identifiers["application_number"] = app_no
    record = {
        "record_id": stable_record_id("patents_ip", "USPTO", {"patent_number": identifiers["patent_number"]}, title),
        "record_type": "granted_patent", "title": title, "summary": summary,
        "identifiers": identifiers, "people": inventors, "organizations": assignees,
        "dates": {"published": row.get("patent_date") or None, "granted": row.get("patent_date") or None,
                  "filed": filing, "priority": None},
        "classifications": cpcs,
        # API record URL at the source of truth (needs the PatentsView key to open).
        "source_url": f"{PATENTSVIEW_ENDPOINT}{pid}/",
        "access_status": classify_access(has_abstract=bool(summary))["status"],
        # USPTO patent text is generally public domain in the US, but no licence
        # statement comes with the record, so the licence stays unknown here.
        "license_status": classify_licence([], source="PatentsView patent record")["status"],
        "license_evidence": classify_licence([], source="PatentsView patent record"),
        "provenance": provenance("USPTO PatentsView", PATENTSVIEW_ENDPOINT, native_id=pid, query=query),
        "verification": {"identifier": "patent_number_from_uspto_dataset", "status": "registry_record_retrieved"},
        "extension": {"kind": "patent", "jurisdiction": "US", "document_status": patent_document_status(
                          norm.get("kind_code", ""), jurisdiction="US", source_kind="grant"),
                      "kind_code": norm.get("kind_code") or "unknown",
                      "patent_type": row.get("patent_type") or "unknown",
                      "legal_status": "unknown",
                      "legal_status_note": "Not available from PatentsView; requires an authoritative register lookup.",
                      "family_id": None, "family_note": "PatentsView does not return a patent family identifier.",
                      "claims": None, "claims_note": "Claims are not requested from the search endpoint.",
                      "times_cited_by_us_patents": row.get("patent_num_times_cited_by_us_patents"),
                      "priority_date": None},
    }
    return UnifiedResearchItem.from_native(record, facet="patents_ip", provider="USPTO PatentsView")


def build_patentsview_query(query: str, *, date_from: str = "", date_to: str = "",
                            cpc_prefix: str = "") -> dict[str, Any]:
    terms = " ".join(query.split())
    if not terms:
        raise ValueError("Patent search needs a non-empty query.")
    clauses: list[dict[str, Any]] = [{"_or": [{"_text_any": {"patent_title": terms}},
                                               {"_text_any": {"patent_abstract": terms}}]}]
    if date_from:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_from):
            raise ValueError("date_from must be YYYY-MM-DD")
        clauses.append({"_gte": {"patent_date": date_from}})
    if date_to:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_to):
            raise ValueError("date_to must be YYYY-MM-DD")
        clauses.append({"_lte": {"patent_date": date_to}})
    if cpc_prefix:
        if not re.fullmatch(r"[A-HY]\d{2}[A-Z]?(?:\d{1,4}(?:/\d{1,6})?)?", cpc_prefix.upper()):
            raise ValueError("cpc_prefix must look like a CPC symbol (for example A61K or A61K38/26).")
        clauses.append({"_begins": {"cpc_current.cpc_group_id": cpc_prefix.upper()}})
    return clauses[0] if len(clauses) == 1 else {"_and": clauses}


def search_patentsview(query: str, per_page: int = 25, *, date_from: str = "", date_to: str = "",
                       cpc_prefix: str = "") -> list[UnifiedResearchItem]:
    q = build_patentsview_query(query, date_from=date_from, date_to=date_to, cpc_prefix=cpc_prefix)
    if PATENTSVIEW_PAUSED:
        raise ProviderPaused(f"{PATENTSVIEW_PAUSE_NOTE} Source: {PATENTSVIEW_PAUSE_SOURCE}")
    params = {"q": json.dumps(q, separators=(",", ":")), "f": json.dumps(PATENT_FIELDS, separators=(",", ":")),
              "o": json.dumps({"size": min(int(per_page), 100)}, separators=(",", ":"))}
    data = _transport._get(PATENTSVIEW_ENDPOINT, params, credential="patentsview", credential_required=True)
    if isinstance(data, Mapping) and data.get("error") is True:
        raise _transport.ProviderRequestError("PatentsView reported an error for this query.")
    rows = (data.get("patents") or []) if isinstance(data, Mapping) else []
    return [item for item in (_patentsview_item(r, query) for r in rows if isinstance(r, Mapping)) if item]


def deduplicate_patents(items: Iterable[UnifiedResearchItem]) -> list[UnifiedResearchItem]:
    """Drop exact duplicates by normalized publication number including kind code."""
    seen, out = set(), []
    for item in items:
        key = item.identifiers.get("patent_number") or item.record_id
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def group_patent_families(items: Iterable[UnifiedResearchItem]) -> list[dict[str, Any]]:
    """Group by an explicit source family identifier only; otherwise singletons.

    Similar titles, shared inventors or shared assignees never create a family.
    """
    groups: dict[str, list[UnifiedResearchItem]] = {}
    singles: list[list[UnifiedResearchItem]] = []
    for item in items:
        fam = item.extension.get("family_id")
        if fam:
            groups.setdefault(str(fam), []).append(item)
        else:
            singles.append([item])
    out = [{"family_id": fam, "basis": "source_declared_family_id",
            "members": [m.identifiers.get("patent_number", m.record_id) for m in members]}
           for fam, members in groups.items()]
    out += [{"family_id": None, "basis": "no_family_identifier_from_source",
             "members": [m[0].identifiers.get("patent_number", m[0].record_id)]} for m in singles]
    return out


_DOI_IN_TEXT = re.compile(r"10\.\d{4,9}/[^\s\"<>,;]+", re.I)


def link_patent_citations_to_articles(patent: UnifiedResearchItem, non_patent_citations: Iterable[str],
                                      articles: Iterable[UnifiedResearchItem]) -> list[TypedRelationship]:
    """Create patent->article links only where a cited DOI exactly matches an article DOI."""
    by_doi = {}
    for art in articles:
        doi = normalize_doi(art.identifiers.get("doi", ""))
        if doi:
            by_doi[doi] = art
    links = []
    for citation in non_patent_citations:
        for raw in _DOI_IN_TEXT.findall(str(citation or "")):
            doi = normalize_doi(raw)
            art = by_doi.get(doi)
            if art is None:
                continue
            links.append(TypedRelationship(
                relation="patent_cites_article", source_record_id=patent.record_id,
                target_record_id=art.record_id, origin="identifier_match",
                verification="verified_identifier",
                evidence={"cited_text": str(citation)[:500], "doi": doi}))
    return links
