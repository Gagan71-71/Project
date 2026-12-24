"""Access-aware scholarly record resolver.

Resolves metadata and legally discoverable full-text locations without bypassing
publisher authentication, paywalls, robots controls, or licence restrictions.
"""
from __future__ import annotations
import re
from typing import Any
from urllib.parse import quote
import requests

DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$", re.I)
UA = "ResearchWorkspace/2.0 (scholarly access resolver; polite API use)"


def normalize_doi(value: str | None) -> str | None:
    value = str(value or "").strip()
    value = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", value, flags=re.I)
    value = value.rstrip(".,;)")
    return value if DOI_RE.match(value) else None


def _get_json(url: str, *, params=None, timeout=15, session=requests) -> dict[str, Any]:
    headers={"User-Agent": UA, "Accept": "application/json"}
    if session is requests:
        from .secure_egress import managed_get
        response=managed_get(url,params=params,headers=headers,timeout=timeout,
            allowed_hosts={"api.openalex.org","api.crossref.org","www.ebi.ac.uk","api.unpaywall.org"})
        try:
            response.raise_for_status()
            payload=response.json()
        finally:
            response.close()
    else:
        # Explicit session injection is retained as a deterministic unit-test seam.
        response = session.get(url, params=params, headers=headers, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("Provider returned an unexpected response")
    return payload


def _arxiv_licence(doi: str, *, timeout: int, session) -> dict[str, str] | None:
    """The licence arXiv records for an arXiv DOI (its API feed omits it; OAI-PMH has it)."""
    match = re.match(r"^10\.48550/arxiv\.(.+)$", doi, re.I)
    if not match:
        return None
    arxiv_id = match.group(1)
    params = {"verb": "GetRecord", "identifier": "oai:arXiv.org:" + arxiv_id, "metadataPrefix": "arXiv"}
    url, headers = "https://oaipmh.arxiv.org/oai", {"User-Agent": UA}
    if session is requests:
        from .secure_egress import managed_get
        response = managed_get(url, params=params, headers=headers, timeout=timeout,
                               allowed_hosts={"oaipmh.arxiv.org"})
    else:
        response = session.get(url, params=params, headers=headers, timeout=timeout)
    try:
        response.raise_for_status()
        found = re.search(r"<license>\s*(https?://[^<\s]+)\s*</license>", response.text)
    finally:
        getattr(response, "close", lambda: None)()
    if not found:
        return None
    return {"source": "arXiv", "licence": found.group(1), "url": found.group(1)}


def _same_title(a: Any, b: Any) -> bool:
    squash = lambda value: re.sub(r"\W+", "", str(value or "")).casefold()
    return bool(squash(a)) and squash(a) == squash(b)


def _access_label(has_abstract: bool, locations: list[dict], pmc_fulltext: bool) -> str:
    if any(x.get("is_oa") and (x.get("pdf_url") or x.get("landing_page_url")) for x in locations) or pmc_fulltext:
        return "FULL_TEXT_LOCATION_FOUND"
    if has_abstract:
        return "ABSTRACT_ONLY"
    return "METADATA_ONLY"


def resolve_paper_access(record: dict[str, Any], *, email: str | None = None,
                         timeout: int = 15, session=requests) -> dict[str, Any]:
    """Resolve identity and access evidence for one scholarly record.

    Returns discovery/access facts only. It does not assert that a link is live,
    that a full text was read, or that a licence permits redistribution.
    """
    if not isinstance(record, dict):
        raise TypeError("record must be a dictionary")
    doi = normalize_doi(record.get("doi"))
    title = str(record.get("title") or "").strip()
    if not doi and not title:
        raise ValueError("A DOI or title is required")
    errors, sources, locations = [], [], []
    licence_records: list[dict[str, Any]] = []
    metadata = {k: record.get(k) for k in ("title", "authors", "year", "venue", "url", "abstract") if record.get(k) not in (None, "")}
    has_abstract = bool(str(record.get("abstract") or "").strip())
    openalex_id = record.get("openalex_id")
    try:
        if doi:
            oa = _get_json("https://api.openalex.org/works/https://doi.org/" + quote(doi, safe="/"), timeout=timeout, session=session)
        elif openalex_id:
            oa = _get_json("https://api.openalex.org/works/" + quote(str(openalex_id).rsplit("/", 1)[-1]), timeout=timeout, session=session)
        else:
            oa = _get_json("https://api.openalex.org/works", params={"search": title, "per-page": 5,
                "select": "id,doi,title,publication_year,publication_date,authorships,abstract_inverted_index,primary_location,best_oa_location,locations,open_access,is_retracted,updated_date"}, timeout=timeout, session=session)
            candidates = oa.get("results", [])
            # A search hit with another title is another paper: its DOI and licence must not be used.
            oa = next((c for c in candidates if _same_title(c.get("title"), title)), {})
        if oa:
            sources.append("OpenAlex")
            metadata.update({"title": oa.get("title") or metadata.get("title"),
                "doi": (oa.get("doi") or "").replace("https://doi.org/", "") or doi,
                "year": oa.get("publication_year") or metadata.get("year"),
                "openalex_id": oa.get("id"), "is_retracted": oa.get("is_retracted"),
                "updated_date": oa.get("updated_date")})
            inverted = oa.get("abstract_inverted_index") or {}
            if inverted:
                words = sorted((pos, word) for word, positions in inverted.items() for pos in positions)
                has_abstract = True
                metadata["abstract"] = " ".join(w for _, w in words)
            raw_locations = oa.get("locations") or []
            if oa.get("best_oa_location"):
                raw_locations = [oa["best_oa_location"], *raw_locations]
            if oa.get("primary_location"):
                raw_locations.append(oa["primary_location"])
            seen = set()
            for loc in raw_locations:
                if not isinstance(loc, dict): continue
                source = loc.get("source") or {}
                if loc.get("license"):
                    licence_records.append({"source": "OpenAlex" + (f" ({source['display_name']})" if source.get("display_name") else ""),
                        "licence": loc["license"], "url": None})
                item = {"host": source.get("display_name"), "host_type": source.get("type"),
                    "landing_page_url": loc.get("landing_page_url"), "pdf_url": loc.get("pdf_url"),
                    "is_oa": bool(loc.get("is_oa")), "version": loc.get("version"),
                    "license": loc.get("license"), "location_id": loc.get("id")}
                key = (item["landing_page_url"], item["pdf_url"], item["host"])
                if key not in seen and (item["landing_page_url"] or item["pdf_url"]):
                    seen.add(key); locations.append(item)
    except Exception as exc:
        errors.append({"provider": "OpenAlex", "error": type(exc).__name__})

    crossref = None
    if doi:
        try:
            crossref = _get_json("https://api.crossref.org/works/" + quote(doi, safe="/"), timeout=timeout, session=session).get("message", {})
            if crossref:
                sources.append("Crossref")
                metadata.setdefault("title", (crossref.get("title") or [None])[0])
                metadata.setdefault("publisher", crossref.get("publisher"))
                metadata["crossref_update_to"] = crossref.get("update-to", [])
                # Only Creative Commons links: publishers also list text-mining terms here.
                licence_records.extend({"source": "Crossref", "licence": x["URL"], "url": x["URL"]}
                    for x in (crossref.get("license") or []) if "creativecommons.org/" in str(x.get("URL") or ""))
        except Exception as exc:
            errors.append({"provider": "Crossref", "error": type(exc).__name__})

    pmc_fulltext = False
    pmcid = None
    if doi:
        try:
            ep = _get_json("https://www.ebi.ac.uk/europepmc/webservices/rest/search", params={
                "query": f'EXT_ID:"{doi}"', "format": "json", "resultType": "core", "pageSize": 5}, timeout=timeout, session=session)
            for item in ep.get("resultList", {}).get("result", []):
                if item.get("pmcid"):
                    pmcid = item["pmcid"]
                    pmc_fulltext = bool(item.get("isOpenAccess") == "Y")
                    if item.get("license"):
                        licence_records.append({"source": "Europe PMC", "licence": item["license"], "url": None})
                    locations.append({"host": "Europe PMC", "host_type": "repository",
                        "landing_page_url": f"https://europepmc.org/articles/{pmcid}",
                        "pdf_url": f"https://europepmc.org/articles/{pmcid}?pdf=render" if pmc_fulltext else None,
                        "is_oa": pmc_fulltext, "version": "repository_version", "license": item.get("license")})
                    sources.append("Europe PMC")
                    break
        except Exception as exc:
            errors.append({"provider": "Europe PMC", "error": type(exc).__name__})

    unpaywall = None
    if doi and email:
        try:
            unpaywall = _get_json("https://api.unpaywall.org/v2/" + quote(doi, safe="/"),
                params={"email": email}, timeout=timeout, session=session)
            sources.append("Unpaywall")
            best = unpaywall.get("best_oa_location") or {}
            if best.get("license"):
                licence_records.append({"source": "Unpaywall", "licence": best["license"], "url": None})
            if best:
                locations.append({"host": (best.get("host_type") or "Unpaywall location"),
                    "landing_page_url": best.get("url"), "pdf_url": best.get("url_for_pdf"),
                    "is_oa": True, "version": best.get("version"), "license": best.get("license")})
        except Exception as exc:
            errors.append({"provider": "Unpaywall", "error": type(exc).__name__})

    found_doi = normalize_doi(metadata.get("doi")) or doi
    if found_doi:
        try:
            arxiv = _arxiv_licence(found_doi, timeout=timeout, session=session)
            if arxiv:
                licence_records.append(arxiv)
                sources.append("arXiv")
        except Exception as exc:
            errors.append({"provider": "arXiv", "error": type(exc).__name__})

    # Deduplicate locations, prefer explicit OA locations, and never equate a URL with verified retrieval.
    unique, seen = [], set()
    for loc in locations:
        key = (loc.get("landing_page_url"), loc.get("pdf_url"))
        if key not in seen:
            seen.add(key); unique.append(loc)
    access = _access_label(has_abstract, unique, pmc_fulltext)
    return {"schema_version": "1.0", "paper": metadata, "doi": doi,
        "access_status": access, "access_status_explanation": {
            "FULL_TEXT_LOCATION_FOUND": "A provider reports a potentially readable full-text location; retrieval and completeness have not yet been verified.",
            "ABSTRACT_ONLY": "An abstract is available, but no eligible full-text location was identified.",
            "METADATA_ONLY": "Only bibliographic metadata is available from the supplied record and checked providers."}[access],
        "metadata_sources": sorted(set(sources)), "locations": unique,
        "licence_records": licence_records,
        "publisher_or_registry_update_signals": {"crossref_update_to": (crossref or {}).get("update-to", []),
            "openalex_is_retracted": metadata.get("is_retracted"), "openalex_updated_date": metadata.get("updated_date")},
        "pmcid": pmcid, "errors": errors,
        "analysis_policy": {"topical_relevance_can_use": ["metadata", "abstract", "accessible text"],
            "methodological_assessment_requires": ["methods", "results", "study limitations"],
            "missing_information_state": "NOT_ASSESSED", "full_text_read": False,
            "license_clearance": "NOT_ESTABLISHED", "authentication_bypass": False}}
