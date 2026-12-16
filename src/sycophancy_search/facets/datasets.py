"""Dataset discovery adapters (DataCite, Zenodo).

A search hit is metadata about a dataset, typed ``dataset_search_result``. It is
never an ingested dataset; ingestion is a separate, explicit step through
``dataset_readers`` that produces a different record type.
"""
from __future__ import annotations

from typing import Any, Mapping
import re

from .. import providers as _transport
from ..unified_research_item import UnifiedResearchItem
from .schema import (classify_access, classify_licence, normalize_doi, provenance,
                     stable_record_id)

DATACITE_ENDPOINT = "https://api.datacite.org/dois"
ZENODO_ENDPOINT = "https://zenodo.org/api/records"


def _strip_html(text: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", text or "").split())


def _datacite_item(row: Mapping[str, Any], query: str) -> UnifiedResearchItem | None:
    attrs = row.get("attributes") or {}
    titles = [t.get("title", "") for t in attrs.get("titles") or [] if isinstance(t, Mapping)]
    title = next((t for t in titles if t), "")
    if not title:
        return None
    doi = normalize_doi(attrs.get("doi") or row.get("id"))
    descriptions = [d.get("description", "") for d in attrs.get("descriptions") or []
                    if isinstance(d, Mapping) and d.get("descriptionType", "Abstract") in {"Abstract", "Other", "Methods"}]
    summary = _strip_html(next((d for d in descriptions if d), ""))
    creators = []
    for c in attrs.get("creators") or []:
        if not isinstance(c, Mapping):
            continue
        ids = [n.get("nameIdentifier", "") for n in c.get("nameIdentifiers") or [] if isinstance(n, Mapping)]
        creators.append({"name": c.get("name", ""), "type": c.get("nameType", "unknown"),
                         "identifiers": [x for x in ids if x],
                         "affiliations": [a if isinstance(a, str) else a.get("name", "")
                                          for a in c.get("affiliation") or []]})
    publisher = attrs.get("publisher")
    if isinstance(publisher, Mapping):
        publisher = publisher.get("name", "")
    dates = {"published": str(attrs.get("publicationYear") or "") or None,
             "registered": attrs.get("registered") or None, "updated": attrs.get("updated") or None}
    for d in attrs.get("dates") or []:
        if isinstance(d, Mapping) and d.get("dateType") in {"Created", "Updated", "Issued", "Available"}:
            dates[d["dateType"].lower()] = d.get("date")
    rights = attrs.get("rightsList") or []
    licence = classify_licence(
        [{"uri": r.get("rightsUri", ""), "id": r.get("rightsIdentifier", ""), "name": r.get("rights", "")}
         for r in rights if isinstance(r, Mapping)], source="DataCite rightsList")
    restricted = any("restricted" in str(r.get("rightsUri", "")).lower() or
                     "closedaccess" in str(r.get("rightsUri", "")).lower() for r in rights if isinstance(r, Mapping))
    embargo = next((str(r.get("rightsUri")) for r in rights if isinstance(r, Mapping)
                    and "embargoedaccess" in str(r.get("rightsUri", "")).lower()), "")
    access = classify_access(has_abstract=bool(summary), restricted=restricted,
                             embargo_until="see source" if embargo else "")
    related = []
    for rel in attrs.get("relatedIdentifiers") or []:
        if isinstance(rel, Mapping) and rel.get("relatedIdentifier"):
            related.append({"relation_type": rel.get("relationType", ""),
                            "identifier": rel.get("relatedIdentifier", ""),
                            "identifier_type": rel.get("relatedIdentifierType", ""),
                            "origin": "source_declared"})
    identifiers = {"dataset_doi": doi} if doi else {}
    record = {
        "record_id": stable_record_id("datasets", "DataCite", identifiers, title),
        "record_type": "dataset_search_result", "title": title, "summary": summary,
        "identifiers": identifiers, "people": creators,
        "organizations": [{"name": publisher, "role": "publisher"}] if publisher else [],
        "dates": dates,
        "classifications": [s.get("subject", "") for s in attrs.get("subjects") or [] if isinstance(s, Mapping) and s.get("subject")],
        "source_url": f"https://doi.org/{doi}" if doi else str(attrs.get("url") or ""),
        "access_status": access["status"], "license_status": licence["status"],
        "license_evidence": licence,
        "provenance": provenance("DataCite", DATACITE_ENDPOINT, native_id=str(row.get("id") or ""), query=query),
        "verification": {"identifier": "doi_registered_with_datacite" if doi else "no_persistent_identifier",
                         "status": "registry_record_retrieved"},
        "extension": {"kind": "dataset", "version": attrs.get("version") or None,
                    "resource_type": (attrs.get("types") or {}).get("resourceTypeGeneral") or "unknown",
                    "formats": list(attrs.get("formats") or []), "sizes": list(attrs.get("sizes") or []),
                    "repository": publisher or "unknown", "landing_url": attrs.get("url") or "",
                    "related_identifiers": related,
                    "citation": f"{'; '.join(c['name'] for c in creators[:5])} ({attrs.get('publicationYear') or 'n.d.'}). {title}. {publisher or ''}. https://doi.org/{doi}" if doi else "",
                    "files": [], "ingested": False},
    }
    return UnifiedResearchItem.from_native(record, facet="datasets", provider="DataCite")


def search_datacite(query: str, per_page: int = 25) -> list[UnifiedResearchItem]:
    params = {"query": query, "resource-type-id": "dataset", "page[size]": min(int(per_page), 100)}
    data = _transport._get(DATACITE_ENDPOINT, params)
    rows = data.get("data") or [] if isinstance(data, Mapping) else []
    return [item for item in (_datacite_item(r, query) for r in rows if isinstance(r, Mapping)) if item]


def _zenodo_item(hit: Mapping[str, Any], query: str) -> UnifiedResearchItem | None:
    meta = hit.get("metadata") or {}
    title = str(meta.get("title") or "").strip()
    if not title:
        return None
    doi = normalize_doi(hit.get("doi") or meta.get("doi"))
    summary = _strip_html(str(meta.get("description") or ""))
    creators = [{"name": c.get("name", ""), "type": "Personal" if c.get("orcid") else "unknown",
                 "identifiers": [f"orcid:{c['orcid']}"] if c.get("orcid") else [],
                 "affiliations": [c.get("affiliation")] if c.get("affiliation") else []}
                for c in meta.get("creators") or [] if isinstance(c, Mapping)]
    licence_raw = meta.get("license")
    licence_entries = []
    if isinstance(licence_raw, Mapping):
        licence_entries.append({"id": licence_raw.get("id", "")})
    elif isinstance(licence_raw, str) and licence_raw:
        licence_entries.append({"id": licence_raw})
    licence = classify_licence(licence_entries, source="Zenodo metadata.license")
    access_right = str(meta.get("access_right") or "").lower()
    files = []
    for f in hit.get("files") or []:
        if not isinstance(f, Mapping):
            continue
        files.append({"name": f.get("key", ""), "size_bytes": f.get("size"),
                      "checksum": f.get("checksum", ""),
                      "download_url": (f.get("links") or {}).get("self", "") if access_right == "open" else ""})
    landing = (hit.get("links") or {}).get("self_html") or (hit.get("links") or {}).get("html") or ""
    access = classify_access(
        has_abstract=bool(summary), restricted=access_right in {"restricted", "closed"},
        embargo_until=str(meta.get("embargo_date") or "") if access_right == "embargoed" else "",
        open_full_text_url=files[0]["download_url"] if files and access_right == "open" else "",
        open_full_text_evidence="Zenodo metadata.access_right=open" if access_right == "open" else "")
    related = [{"relation_type": r.get("relation", ""), "identifier": r.get("identifier", ""),
                "identifier_type": r.get("scheme", ""), "origin": "source_declared"}
               for r in meta.get("related_identifiers") or [] if isinstance(r, Mapping) and r.get("identifier")]
    identifiers = {"dataset_doi": doi} if doi else {}
    record = {
        "record_id": stable_record_id("datasets", "Zenodo", identifiers or {"zenodo_id": hit.get("id")}, title),
        "record_type": "dataset_search_result", "title": title, "summary": summary,
        "identifiers": {**identifiers, **({"zenodo_id": str(hit.get("id"))} if hit.get("id") else {})},
        "people": creators, "organizations": [{"name": "Zenodo", "role": "repository"}],
        "dates": {"published": meta.get("publication_date") or None, "created": hit.get("created") or None,
                  "updated": hit.get("updated") or hit.get("modified") or None},
        "classifications": list(meta.get("keywords") or []),
        "source_url": landing or (f"https://doi.org/{doi}" if doi else ""),
        "access_status": access["status"], "license_status": licence["status"], "license_evidence": licence,
        "provenance": provenance("Zenodo", ZENODO_ENDPOINT, native_id=str(hit.get("id") or ""), query=query),
        "verification": {"identifier": "doi_present" if doi else "no_persistent_identifier",
                         "status": "registry_record_retrieved"},
        "extension": {"kind": "dataset", "version": meta.get("version") or None,
                    "resource_type": (meta.get("resource_type") or {}).get("type") or "unknown",
                    "formats": sorted({f["name"].rsplit(".", 1)[-1].lower() for f in files if "." in f["name"]}),
                    "sizes": [f"{f['size_bytes']} bytes" for f in files if f.get("size_bytes") is not None],
                    "repository": "Zenodo", "landing_url": landing, "related_identifiers": related,
                    "access_right": access_right or "unknown", "files": files, "ingested": False,
                    "citation": ""},
    }
    return UnifiedResearchItem.from_native(record, facet="datasets", provider="Zenodo")


def search_zenodo(query: str, per_page: int = 25) -> list[UnifiedResearchItem]:
    params = {"q": query, "size": min(int(per_page), 100), "type": "dataset", "sort": "bestmatch"}
    data = _transport._get(ZENODO_ENDPOINT, params)
    hits = ((data.get("hits") or {}).get("hits") or []) if isinstance(data, Mapping) else []
    return [item for item in (_zenodo_item(h, query) for h in hits if isinstance(h, Mapping)) if item]
