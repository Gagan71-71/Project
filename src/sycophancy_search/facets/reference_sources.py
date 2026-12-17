"""Supplemental article and reference discovery: CORE, Wikidata and Wikipedia.

These sources widen discovery. None of them replaces OpenAlex, which stays the
primary validation baseline (see docs/RESEARCH_SOURCE_INVENTORY.md).

* CORE aggregates open-access repository copies. A CORE record is a repository
  copy of a work, so its DOI (when stated) is the identity used for
  de-duplication, and the repository copy is never presented as the version of
  record.
* Wikidata and Wikipedia are reference works. Their records are marked
  ``discovery_only_not_evidence``: they can point to a source, but a claim is
  never supported by a Wikipedia article or a Wikidata statement alone.

Every request goes through the shared fail-closed transport; this module never
reads a credential. CORE's key is attached by the ``core`` credential profile.
"""
from __future__ import annotations

from html import unescape
from typing import Any, Mapping
import re

from .. import providers as _transport
from ..unified_research_item import UnifiedResearchItem
from .schema import classify_access, classify_licence, normalize_doi, provenance, stable_record_id

CORE_PROVIDER = "CORE"
WIKIDATA_PROVIDER = "Wikidata"
WIKIPEDIA_PROVIDER = "Wikipedia"

CORE_SEARCH_ENDPOINT = "https://api.core.ac.uk/v3/search/works/"
WIKIDATA_ENDPOINT = "https://www.wikidata.org/w/api.php"
WIKIPEDIA_ENDPOINT = "https://en.wikipedia.org/w/api.php"

DISCOVERY_ONLY = "discovery_only_not_evidence"
_TAG = re.compile(r"<[^>]+>")


class MalformedProviderResponse(_transport.ProviderRequestError):
    """A 200 answer this adapter cannot interpret; reported as an error, never as zero results."""


def _text(value: Any) -> str:
    return "" if value is None or isinstance(value, (dict, list)) else " ".join(str(value).split())


def _strip_html(value: Any) -> str:
    return _text(unescape(_TAG.sub(" ", str(value or ""))))


def _require(data: Any, key: str, provider: str) -> list[Any]:
    if not isinstance(data, Mapping):
        raise MalformedProviderResponse(f"{provider} returned a response that is not a JSON object.")
    rows = data.get(key)
    if not isinstance(rows, list):
        raise MalformedProviderResponse(f"{provider} response has no '{key}' list.")
    return rows


# ---------------------------------------------------------------------------
# CORE (api.core.ac.uk v3)
# ---------------------------------------------------------------------------

def parse_core_response(data: Any, query: str) -> list[UnifiedResearchItem]:
    rows = _require(data, "results", CORE_PROVIDER)
    out: list[UnifiedResearchItem] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        title = _text(row.get("title"))
        core_id = _text(row.get("id"))
        if not title or not core_id:
            continue
        doi = normalize_doi(row.get("doi"))
        identifiers = {"core_id": core_id}
        if doi:
            identifiers["doi"] = doi
        for src, dst in (("arxivId", "arxiv_id"), ("pubmedId", "pmid")):
            if _text(row.get(src)):
                identifiers[dst] = _text(row.get(src))
        abstract = _text(row.get("abstract"))
        download = _text(row.get("downloadUrl"))
        # A download URL alone is not proof that the copy is lawfully open, so the
        # access class stays at what the record itself shows.
        access = classify_access(has_abstract=bool(abstract))
        authors = [{"name": _text(a.get("name")), "role": "author", "source": CORE_PROVIDER}
                   for a in row.get("authors") or [] if isinstance(a, Mapping) and _text(a.get("name"))]
        licence = classify_licence([], source="CORE work record")
        record = {
            "record_id": stable_record_id("articles", CORE_PROVIDER, {"doi": doi} if doi else {"core_id": core_id}, title),
            "record_type": "repository_copy", "title": title, "summary": abstract, "identifiers": identifiers,
            "people": authors,
            "organizations": [{"name": _text(row.get("publisher")), "role": "publisher"}] if _text(row.get("publisher")) else [],
            "dates": {"published": _text(row.get("publishedDate"))[:10] or None, "year": row.get("yearPublished")},
            "source_url": f"https://core.ac.uk/works/{core_id}",
            "access_status": access["status"], "license_status": licence["status"], "license_evidence": licence,
            "provenance": provenance(CORE_PROVIDER, CORE_SEARCH_ENDPOINT, native_id=core_id, query=query),
            "verification": {"status": "registry_record_retrieved",
                             "identifier": "doi_present" if doi else "no_doi"},
            "extension": {"kind": "article", "version_note": "Repository copy harvested by CORE; it may differ from the publisher's version of record.",
                          "repository_download_url": download or None,
                          "download_note": "Listed by CORE; its licence is as stated by the hosting repository, not checked here.",
                          "data_providers": [_text(p.get("name") or p.get("url")) for p in row.get("dataProviders") or []
                                             if isinstance(p, Mapping) and _text(p.get("name") or p.get("url"))]},
        }
        out.append(UnifiedResearchItem.from_native(record, facet="articles", provider=CORE_PROVIDER))
    return out


def search_core(query: str, per_page: int = 20) -> list[UnifiedResearchItem]:
    params = {"q": query, "limit": max(1, min(int(per_page), 100)), "offset": 0}
    data = _transport._get(CORE_SEARCH_ENDPOINT, params, credential="core", credential_required=True)
    return parse_core_response(data, query)


# ---------------------------------------------------------------------------
# Wikidata (entity search) and Wikipedia (full-text search)
# ---------------------------------------------------------------------------

def parse_wikidata_response(data: Any, query: str) -> list[UnifiedResearchItem]:
    rows = _require(data, "search", WIKIDATA_PROVIDER)
    out = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        qid = _text(row.get("id"))
        label = _text(row.get("label")) or _text((row.get("display") or {}).get("label", {}).get("value")
                                                 if isinstance(row.get("display"), Mapping) else "")
        if not re.fullmatch(r"Q\d+", qid) or not label:
            continue
        licence = classify_licence([{"uri": "https://creativecommons.org/publicdomain/zero/1.0/",
                                     "text": "Wikidata structured data is published under CC0"}],
                                   source="Wikidata licensing statement")
        record = {
            "record_id": stable_record_id("articles", WIKIDATA_PROVIDER, {"wikidata_qid": qid}, label),
            "record_type": "reference_entity", "title": label, "summary": _text(row.get("description")),
            "identifiers": {"wikidata_qid": qid}, "source_url": f"https://www.wikidata.org/wiki/{qid}",
            "access_status": classify_access(has_abstract=bool(_text(row.get("description"))))["status"],
            "license_status": licence["status"], "license_evidence": licence,
            "provenance": provenance(WIKIDATA_PROVIDER, WIKIDATA_ENDPOINT, native_id=qid, query=query),
            "verification": {"status": DISCOVERY_ONLY, "identifier": "wikidata_qid"},
            "extension": {"kind": "reference", "evidence_role": DISCOVERY_ONLY,
                          "note": "A Wikidata entity identifies a subject; its statements are community-edited and are not evidence on their own."},
        }
        out.append(UnifiedResearchItem.from_native(record, facet="articles", provider=WIKIDATA_PROVIDER))
    return out


def search_wikidata(query: str, per_page: int = 20) -> list[UnifiedResearchItem]:
    params = {"action": "wbsearchentities", "search": query, "language": "en", "uselang": "en",
              "type": "item", "format": "json", "limit": max(1, min(int(per_page), 50)), "maxlag": 5}
    return parse_wikidata_response(_transport._get(WIKIDATA_ENDPOINT, params), query)


def parse_wikipedia_response(data: Any, query: str) -> list[UnifiedResearchItem]:
    if not isinstance(data, Mapping) or not isinstance(data.get("query"), Mapping):
        raise MalformedProviderResponse("Wikipedia response has no 'query' object.")
    rows = _require(data["query"], "search", WIKIPEDIA_PROVIDER)
    out = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        title, pageid = _text(row.get("title")), _text(row.get("pageid"))
        if not title or not pageid.isdigit():
            continue
        licence = classify_licence([{"uri": "https://creativecommons.org/licenses/by-sa/4.0/",
                                     "text": "Wikipedia text is published under CC BY-SA 4.0"}],
                                   source="Wikipedia licensing statement")
        snippet = _strip_html(row.get("snippet"))
        record = {
            "record_id": stable_record_id("articles", WIKIPEDIA_PROVIDER, {"wikipedia_pageid": pageid}, title),
            "record_type": "encyclopedia_entry", "title": title, "summary": snippet,
            "identifiers": {"wikipedia_pageid": pageid},
            "dates": {"last_revised": _text(row.get("timestamp")) or None},
            "source_url": "https://en.wikipedia.org/wiki/" + title.replace(" ", "_"),
            "access_status": classify_access(has_abstract=bool(snippet))["status"],
            "license_status": licence["status"], "license_evidence": licence,
            "provenance": provenance(WIKIPEDIA_PROVIDER, WIKIPEDIA_ENDPOINT, native_id=pageid, query=query),
            "verification": {"status": DISCOVERY_ONLY, "identifier": "wikipedia_pageid"},
            "extension": {"kind": "reference", "evidence_role": DISCOVERY_ONLY,
                          "note": "Wikipedia is a tertiary source. Follow its citations to the primary or peer-reviewed source."},
        }
        out.append(UnifiedResearchItem.from_native(record, facet="articles", provider=WIKIPEDIA_PROVIDER))
    return out


def search_wikipedia(query: str, per_page: int = 20) -> list[UnifiedResearchItem]:
    params = {"action": "query", "list": "search", "srsearch": query, "format": "json", "utf8": 1,
              "srlimit": max(1, min(int(per_page), 50)), "srprop": "snippet|timestamp", "maxlag": 5}
    return parse_wikipedia_response(_transport._get(WIKIPEDIA_ENDPOINT, params), query)
