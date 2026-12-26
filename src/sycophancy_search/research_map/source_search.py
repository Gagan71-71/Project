"""Search for a source to add to a map, and say what is known about its DOI and licence."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .. import licence_lookup, link_validation
from ..facets import search as facet_search
from ..licensing.reuse_verdict import LIMITED, YES, classify
from ..unified_research_item import UnifiedResearchItem

TYPES = {"All": None, "Article": "articles", "Dataset": "datasets", "Journal": "journals",
         "Patent": "patents_ip", "Original document": "primary_sources"}
MAX_RESULTS = 15
_ARXIV = re.compile(r"arxiv\.org/(?:abs|pdf)/([^\s?#]+?)(?:v\d+)?(?:\.pdf)?(?:[?#].*)?$", re.I)


def doi_in(query: str) -> str:
    """The DOI a query states (bare, doi.org link or arXiv link), else ''."""
    text = query.strip()
    arxiv = _ARXIV.search(text)
    if arxiv:
        return "10.48550/arXiv." + arxiv.group(1)
    doi = link_validation.clean_doi(text)
    return doi if re.fullmatch(r"10\.\d{4,9}/\S+", doi) else ""


def _doi_check(doi: str, title: str) -> str:
    if not doi:
        return "No DOI"
    status = link_validation.verify_doi(doi, title).get("doi_status", "")
    if status.startswith("verified"):
        return "DOI confirmed"
    if status == "title_mismatch":
        return "DOI title differs"
    if status.startswith("not_found"):
        return "DOI not found"
    return "DOI not checked"


def _licence(stated: list[str]) -> tuple[str, bool]:
    """(label, is it an open licence). Silence is never treated as permission."""
    for text in stated:
        verdict = classify(text)
        upper = str(text).upper()
        if (verdict and verdict[0] in (YES, LIMITED)) or upper.startswith(("MIT", "ODBL", "PDDL")):
            return (verdict[1] if verdict and verdict[0] in (YES, LIMITED) else f"Open licence ({text})"), True
    if any(classify(text) for text in stated):
        return "Licence stated: read its terms", False
    return "Licence unknown", False


def _payload(item: UnifiedResearchItem) -> dict[str, Any]:
    payload = item.to_map_payload()
    payload.update({"doi": item.identifiers.get("doi") or item.identifiers.get("dataset_doi") or "",
                    "url": item.source_url, "abstract": item.summary,
                    "stated_licences": [str(x) for x in (item.license_evidence.get("identifiers") or [])]
                    + [str(e.get("uri") or e.get("url") or "") for e in item.license_evidence.get("evidence") or []]})
    return payload


def label(payloads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add ``doi_check``, ``licence_label`` and ``open_licence`` to each record."""
    with ThreadPoolExecutor(max_workers=6) as pool:
        checks = list(pool.map(lambda p: _doi_check(p["doi"], p["title"]), payloads))
    try:
        looked_up = licence_lookup.enrich(payloads, {})
    except Exception:
        looked_up = payloads
    for payload, check, extra in zip(payloads, checks, looked_up):
        stated = payload.pop("stated_licences", []) + [str(r.get("licence") or "") for r in extra.get("reuse_evidence") or []]
        payload["licence_label"], payload["open_licence"] = _licence([s for s in stated if s])
        payload["doi_check"] = check
    return payloads


def search(query: str, kind: str = "All") -> dict[str, Any]:
    """{results, notes}. A provider that fails is named, never silently dropped."""
    query = query.strip()
    if not query:
        raise ValueError("Type a name, DOI or link first.")
    doi = doi_in(query)
    facet = TYPES[kind]
    if doi:
        found = link_validation.verify_doi(doi)
        title = found.get("crossref_title") or found.get("registry_title")
        if not title:
            return {"results": [], "notes": ["That DOI could not be confirmed. Check it, or add the source yourself."]}
        item = UnifiedResearchItem.from_native({"title": title, "doi": doi, "url": "https://doi.org/" + doi},
                                               facet=facet or "articles", provider="DOI registry")
        return {"results": label([_payload(item)]), "notes": []}
    if re.match(r"https?://", query, re.I):
        return {"results": [], "notes": ["Only DOI and arXiv links can be looked up. Search by name, or add it yourself."]}
    answer = facet_search.run_facet_search(query, [facet] if facet else None, per_provider=5)
    items = [row["item"] for row in answer["results"]][:MAX_RESULTS]
    failed = sorted({d["provider"] for d in answer["provider_diagnostics"]
                     if d["status"] not in ("success", "zero_results")})
    notes = ["Could not search: " + ", ".join(failed) + ". Results may be incomplete."] if failed else []
    return {"results": label([_payload(item) for item in items]), "notes": notes}
