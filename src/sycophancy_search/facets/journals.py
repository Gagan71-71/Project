"""Journal-level discovery (DOAJ, Crossref journals, OpenAlex sources).

Journal records describe venues, not articles. Each source's statements are kept
with their provenance. Indexing in DOAJ is a fact the DOAJ record states; absence
from DOAJ is recorded as ``not_found_in_doaj_search``, never as a quality verdict.
Nothing here infers legitimacy or quality from a journal's name.
"""
from __future__ import annotations

from typing import Any, Mapping

from .. import providers as _transport
from ..unified_research_item import UnifiedResearchItem
from .schema import classify_licence, normalize_issn, provenance, stable_record_id

DOAJ_ENDPOINT = "https://doaj.org/api/search/journals/"
CROSSREF_JOURNALS_ENDPOINT = "https://api.crossref.org/journals"
OPENALEX_SOURCES_ENDPOINT = "https://api.openalex.org/sources"

UNKNOWN = "unknown"


def _journal_item(*, provider: str, endpoint: str, query: str, native_id: str, title: str,
                  aliases: list[str], issn_print: str, issn_electronic: str, issn_other: list[str],
                  publisher: str, subjects: list[str], open_access: str, doaj_status: str,
                  licence_entries: list[Any], homepage: str, works_count: Any,
                  publication_status: str = UNKNOWN, extra: dict[str, Any] | None = None) -> UnifiedResearchItem | None:
    title = (title or "").strip()
    if not title:
        return None
    pissn, eissn = normalize_issn(issn_print), normalize_issn(issn_electronic)
    others = sorted({x for x in (normalize_issn(v) for v in issn_other) if x and x not in {pissn, eissn}})
    rejected = sorted({str(v) for v in [issn_print, issn_electronic, *issn_other]
                       if str(v or "").strip() and not normalize_issn(v)})
    identifiers = {}
    if pissn:
        identifiers["issn_print"] = pissn
    if eissn:
        identifiers["issn_electronic"] = eissn
    if others:
        identifiers["issn_other"] = ",".join(others)
    identity_key = {"issn": sorted({x for x in [pissn, eissn, *others] if x})}
    licence = classify_licence(licence_entries, source=f"{provider} journal licence")
    record = {
        "record_id": stable_record_id("journals", provider, identity_key if identity_key["issn"] else {"provider_id": native_id}, title),
        "record_type": "journal", "title": title, "summary": "",
        "identifiers": identifiers,
        "organizations": [{"name": publisher, "role": "publisher"}] if publisher else [],
        "classifications": [s for s in subjects if s],
        "source_url": homepage or "",
        "access_status": "metadata_only",
        "license_status": licence["status"], "license_evidence": licence,
        "provenance": provenance(provider, endpoint, native_id=native_id, query=query),
        "verification": {"identifier": "issn_checksum_valid" if identifiers else "no_valid_issn",
                         "rejected_issn_values": rejected, "status": "registry_record_retrieved"},
        "extension": {"kind": "journal", "aliases": [a for a in aliases if a and a != title],
                      "publisher": publisher or UNKNOWN, "subjects": [s for s in subjects if s],
                      "open_access": open_access or UNKNOWN, "doaj_status": doaj_status or UNKNOWN,
                      "publication_status": publication_status or UNKNOWN,
                      "works_count": works_count if isinstance(works_count, int) else UNKNOWN,
                      "source_statements": [provider], **(extra or {})},
    }
    return UnifiedResearchItem.from_native(record, facet="journals", provider=provider)


def doaj_journal_page(bib: Mapping[str, Any]) -> str:
    """DOAJ's own page for a listed journal, addressed by its ISSN (electronic first)."""
    for key in ("eissn", "pissn"):
        issn = normalize_issn(bib.get(key, ""))
        if issn:
            return f"https://doaj.org/toc/{issn}"
    return ""


def search_doaj_journals(query: str, per_page: int = 25) -> list[UnifiedResearchItem]:
    # DOAJ v4 puts the query in the path; the transport percent-encodes it.
    from urllib.parse import quote
    data = _transport._get(DOAJ_ENDPOINT + quote(query, safe=""), {"pageSize": min(int(per_page), 100)})
    out = []
    for row in (data.get("results") or []) if isinstance(data, Mapping) else []:
        bib = row.get("bibjson") or {}
        journal_homepage = str((bib.get("ref") or {}).get("journal", "") or "")
        item = _journal_item(
            provider="DOAJ", endpoint=DOAJ_ENDPOINT, query=query, native_id=str(row.get("id") or ""),
            title=bib.get("title", ""), aliases=[bib.get("alternative_title", "")] if bib.get("alternative_title") else [],
            issn_print=bib.get("pissn", ""), issn_electronic=bib.get("eissn", ""), issn_other=[],
            publisher=(bib.get("publisher") or {}).get("name", ""),
            subjects=[s.get("term", "") for s in bib.get("subject") or [] if isinstance(s, Mapping)],
            # Inclusion in DOAJ is DOAJ's own statement that the journal is open access.
            open_access="open_access_per_doaj", doaj_status="listed_in_doaj",
            licence_entries=[{"type": l.get("type", ""), "url": l.get("url", "")} for l in bib.get("license") or [] if isinstance(l, Mapping)],
            # The record we retrieved is DOAJ's own journal page (always https); the publisher's
            # homepage is kept as a field because many are still plain http://.
            homepage=doaj_journal_page(bib) or (journal_homepage if journal_homepage.startswith("https://") else ""),
            works_count=None,
            extra={"journal_homepage": journal_homepage or UNKNOWN,
                   "apc": (bib.get("apc") or {}).get("has_apc", UNKNOWN),
                   "languages": list(bib.get("language") or []),
                   "doaj_last_updated": row.get("last_updated", UNKNOWN)})
        if item:
            out.append(item)
    return out


def search_crossref_journals(query: str, per_page: int = 25) -> list[UnifiedResearchItem]:
    params = {"query": query, "rows": min(int(per_page), 100)}
    mailto = __import__("os").getenv("CROSSREF_MAILTO") or __import__("os").getenv("OPENALEX_MAILTO")
    if mailto:
        params["mailto"] = mailto
    data = _transport._get(CROSSREF_JOURNALS_ENDPOINT, params)
    out = []
    for row in ((data.get("message") or {}).get("items") or []) if isinstance(data, Mapping) else []:
        typed = {t.get("type"): t.get("value") for t in row.get("issn-type") or [] if isinstance(t, Mapping)}
        item = _journal_item(
            provider="Crossref", endpoint=CROSSREF_JOURNALS_ENDPOINT, query=query,
            native_id=",".join(row.get("ISSN") or []), title=row.get("title", ""), aliases=[],
            issn_print=typed.get("print", ""), issn_electronic=typed.get("electronic", ""),
            issn_other=list(row.get("ISSN") or []), publisher=row.get("publisher", ""),
            subjects=[s.get("name", "") if isinstance(s, Mapping) else str(s) for s in row.get("subjects") or []],
            open_access=UNKNOWN, doaj_status=UNKNOWN, licence_entries=[], homepage="",
            works_count=(row.get("counts") or {}).get("total-dois"))
        if item:
            out.append(item)
    return out


def search_openalex_sources(query: str, per_page: int = 25) -> list[UnifiedResearchItem]:
    import os
    params = {"search": query, "per-page": min(int(per_page), 100), "filter": "type:journal"}
    if os.getenv("OPENALEX_MAILTO"):
        params["mailto"] = os.getenv("OPENALEX_MAILTO")
    if os.getenv("OPENALEX_API_KEY"):
        params["api_key"] = os.getenv("OPENALEX_API_KEY")
    data = _transport._get(OPENALEX_SOURCES_ENDPOINT, params)
    out = []
    for row in (data.get("results") or []) if isinstance(data, Mapping) else []:
        issns = list(row.get("issn") or [])
        is_oa = row.get("is_oa")
        item = _journal_item(
            provider="OpenAlex", endpoint=OPENALEX_SOURCES_ENDPOINT, query=query, native_id=str(row.get("id") or ""),
            title=row.get("display_name", ""), aliases=list(row.get("alternate_titles") or []),
            issn_print="", issn_electronic="", issn_other=issns + ([row["issn_l"]] if row.get("issn_l") else []),
            publisher=row.get("host_organization_name") or "",
            subjects=[t.get("display_name", "") for t in row.get("topics") or [] if isinstance(t, Mapping)][:8],
            open_access="open_access_per_openalex" if is_oa is True else ("not_open_access_per_openalex" if is_oa is False else UNKNOWN),
            doaj_status="listed_in_doaj_per_openalex" if row.get("is_in_doaj") is True else UNKNOWN,
            licence_entries=[], homepage=row.get("homepage_url") or "", works_count=row.get("works_count"),
            extra={"openalex_id": row.get("id", "")})
        if item:
            out.append(item)
    return out


def merge_journal_records(items: list[UnifiedResearchItem]) -> list[dict[str, Any]]:
    """Group journal records that share a valid ISSN; keep every source statement.

    Records only merge on an exact checksum-valid ISSN. Conflicting statements
    (for example different publishers) are kept side by side and flagged.
    """
    groups: list[dict[str, Any]] = []
    index: dict[str, int] = {}
    for item in items:
        issns = {v for k, v in item.identifiers.items() if k.startswith("issn")}
        issns = {x for v in issns for x in v.split(",") if x}
        hit = next((index[i] for i in issns if i in index), None)
        if hit is None:
            groups.append({"issns": set(issns), "records": [item]})
            hit = len(groups) - 1
        else:
            groups[hit]["issns"].update(issns)
            groups[hit]["records"].append(item)
        for i in issns:
            index[i] = hit
    merged = []
    for g in groups:
        publishers = {r.extension.get("publisher") for r in g["records"]} - {UNKNOWN, ""}
        merged.append({"issns": sorted(g["issns"]), "title": g["records"][0].title,
                       "providers": [r.provider for r in g["records"]],
                       "publishers": sorted(publishers),
                       "conflicts": ["publisher"] if len(publishers) > 1 else [],
                       "doaj_status": next((r.extension.get("doaj_status") for r in g["records"]
                                            if r.extension.get("doaj_status") not in (None, UNKNOWN)), UNKNOWN),
                       "record_ids": [r.record_id for r in g["records"]]})
    return merged
