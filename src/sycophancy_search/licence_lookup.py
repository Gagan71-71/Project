"""Licences and full-text locations looked up before a verdict is shown.

Used by search results, Saved Papers and Find & collect. Every record names the
source it came from. Only hosts already on the research egress list are used.
"""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from typing import Any, Callable, Mapping
from urllib.parse import quote

from .access_resolver import normalize_doi, _get_json

ARXIV_HOST = "export.arxiv.org"
_ARXIV_REF = re.compile(r"(?:arxiv\.org/(?:abs|pdf)/|^10\.48550/arxiv\.|^arxiv:)"
                        r"([a-z-]+(?:\.[a-z]{2})?/\d{7}|\d{4}\.\d{4,5})", re.I)
_ARXIV_ID = re.compile(r"^(?:[a-z-]+(?:\.[a-z]{2})?/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?$", re.I)
_LICENCE_LINK = re.compile(r'class="abs-license">\s*<a href="(https?://(?:creativecommons|arxiv)\.org/[^"]+)"', re.I)
MAX_ARXIV_LOOKUPS = 20


def same_title(a: Any, b: Any) -> bool:
    squash = lambda value: re.sub(r"\W+", "", str(value or "")).casefold()
    return bool(squash(a)) and squash(a) == squash(b)


def get_text(url: str, *, params=None, timeout: int = 15, max_bytes: int = 4_000_000) -> str:
    from .secure_egress import managed_get
    response = managed_get(url, params=params, timeout=timeout, max_response_bytes=max_bytes,
                           allowed_hosts={ARXIV_HOST}, headers={"User-Agent": "ResearchWorkspace/2.0"})
    try:
        response.raise_for_status()
        return response.text
    finally:
        response.close()


def arxiv_id_of(paper: Mapping[str, Any]) -> str | None:
    """The arXiv identifier a record itself states (id field, arXiv DOI or arXiv URL)."""
    stated = str(paper.get("arxiv_id") or "").strip()
    if _ARXIV_ID.match(stated):
        return re.sub(r"v\d+$", "", stated)
    for field in ("doi", "url"):
        value = str(paper.get(field) or "").removeprefix("https://doi.org/")
        found = _ARXIV_REF.search(value)
        if found:
            return found.group(1)
    return None


def arxiv_licence(arxiv_id: str, *, text: Callable[..., str] = get_text) -> dict[str, str] | None:
    """The licence shown on the paper's arXiv abstract page."""
    page = text(f"https://{ARXIV_HOST}/abs/{arxiv_id}")
    found = _LICENCE_LINK.search(page)
    if not found:
        return None
    url = html.unescape(found.group(1))
    return {"source": "arXiv", "licence": url, "url": url}


def arxiv_id_by_title(title: str, *, text: Callable[..., str] = get_text) -> str | None:
    words = re.sub(r"[^\w\s-]", " ", title).strip()
    if not words:
        return None
    feed = text(f"https://{ARXIV_HOST}/api/query",
                params={"search_query": f'ti:"{words}"', "max_results": 5})
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for entry in ET.fromstring(feed).findall("a:entry", ns):
        if same_title(entry.findtext("a:title", "", ns), title):
            return arxiv_id_of({"url": entry.findtext("a:id", "", ns)})
    return None


def crossref_doi_by_title(title: str, *, get_json: Callable[..., Any] = _get_json) -> str | None:
    data = get_json("https://api.crossref.org/works",
                    params={"query.bibliographic": title, "rows": 5, "select": "DOI,title"})
    for item in (data.get("message") or {}).get("items", []):
        if same_title((item.get("title") or [""])[0], title):
            return normalize_doi(item.get("DOI"))
    return None


def _crossref_licences(dois: list[str], get_json) -> dict[str, list[dict]]:
    data = get_json("https://api.crossref.org/works",
                    params={"filter": ",".join("doi:" + d for d in dois), "rows": len(dois),
                            "select": "DOI,license"})
    # Only Creative Commons links: publishers also list text-mining terms here.
    return {str(item.get("DOI")).casefold():
            [{"source": "Crossref", "licence": x["URL"], "url": x["URL"]}
             for x in (item.get("license") or []) if "creativecommons.org/" in str(x.get("URL") or "")]
            for item in (data.get("message") or {}).get("items", [])}


def _openalex(dois: list[str], get_json) -> dict[str, tuple[list[dict], bool, str | None]]:
    data = get_json("https://api.openalex.org/works",
                    params={"filter": "doi:" + "|".join(dois), "per-page": len(dois),
                            "select": "doi,locations,open_access"})
    out = {}
    for work in data.get("results", []):
        records, arxiv_id = [], None
        for loc in work.get("locations") or []:
            if loc.get("license"):
                host = (loc.get("source") or {}).get("display_name")
                records.append({"source": "OpenAlex" + (f" ({host})" if host else ""),
                                "licence": loc["license"], "url": None})
            arxiv_id = arxiv_id or arxiv_id_of({"url": loc.get("landing_page_url")})
        key = str(work.get("doi") or "").removeprefix("https://doi.org/").casefold()
        out[key] = (records, bool((work.get("open_access") or {}).get("is_oa")), arxiv_id)
    return out


def paper_id(paper: Mapping[str, Any]) -> str:
    return str(paper.get("doi") or paper.get("url") or paper.get("title") or "").strip().casefold()


def enrich(papers: list[dict], cache: dict, *, by_title: bool = False,
           get_json: Callable[..., Any] = _get_json, text: Callable[..., str] = get_text) -> list[dict]:
    """Copies of the papers with looked-up licences, arXiv id and full-text evidence.

    ``by_title`` also looks up a missing DOI or arXiv copy by exact title; it costs
    two requests a paper, so it is for short lists. Results are kept in ``cache``.
    """
    todo = [p for p in papers if (paper_id(p), by_title) not in cache]
    found: dict[str, dict] = {paper_id(p): {"records": [], "failed": [], "oa": False,
                                             "doi": normalize_doi(p.get("doi")),
                                             "arxiv_id": arxiv_id_of(p)} for p in todo}

    def attempt(row: dict, provider: str, call: Callable[[], Any]) -> Any:
        try:
            return call()
        except Exception:
            row["failed"].append(provider)
            return None

    for p in todo:
        row, title = found[paper_id(p)], str(p.get("title") or "")
        if by_title and title and not row["doi"]:
            row["doi"] = attempt(row, "Crossref", lambda: crossref_doi_by_title(title, get_json=get_json))

    dois = list(dict.fromkeys(r["doi"].casefold() for r in found.values() if r["doi"] and "," not in r["doi"] and "|" not in r["doi"]))
    for start in range(0, len(dois), 40):
        chunk = dois[start:start + 40]
        rows = [r for r in found.values() if r["doi"] and r["doi"].casefold() in chunk]
        for provider, call in (("Crossref", _crossref_licences), ("OpenAlex", _openalex)):
            try:
                answer = call(chunk, get_json)
            except Exception:
                for r in rows:
                    r["failed"].append(provider)
                continue
            for r in rows:
                value = answer.get(r["doi"].casefold())
                if value is None:
                    continue
                if provider == "Crossref":
                    r["records"].extend(value)
                else:
                    r["records"].extend(value[0])
                    r["oa"] = r["oa"] or value[1]
                    r["arxiv_id"] = r["arxiv_id"] or value[2]

    budget = MAX_ARXIV_LOOKUPS
    for p in todo:
        row, title = found[paper_id(p)], str(p.get("title") or "")
        if budget and by_title and title and not row["arxiv_id"]:
            row["arxiv_id"] = attempt(row, "arXiv", lambda: arxiv_id_by_title(title, text=text))
        if budget and row["arxiv_id"]:
            budget -= 1
            record = attempt(row, "arXiv", lambda: arxiv_licence(row["arxiv_id"], text=text))
            if record:
                row["records"].append(record)
        cache[(paper_id(p), by_title)] = row

    out = []
    for p in papers:
        row, copy = cache[(paper_id(p), by_title)], dict(p)
        kept = list(p.get("reuse_evidence") or [])
        kept += [r for r in row["records"] if r not in kept]
        if kept:
            copy["reuse_evidence"] = kept
        if row["doi"] and not copy.get("doi"):
            copy["found_doi"] = row["doi"]
        if row["arxiv_id"]:
            copy["arxiv_id"] = row["arxiv_id"]
        copy["full_text_found"] = bool(row["oa"] or row["arxiv_id"] or p.get("full_text_found"))
        copy["lookup_failed"] = sorted(set(row["failed"]))
        out.append(copy)
    return out


def has_full_text(paper: Mapping[str, Any]) -> bool:
    """True when a free full copy is known: never inferred from an abstract."""
    if paper.get("full_text_found") or arxiv_id_of(paper):
        return True
    if str(paper.get("access_status") or paper.get("access_level") or "").upper().startswith("FULL_TEXT"):
        return True
    return any(((v or {}).get("access") or {}).get("status") == "open_access"
               for v in (paper.get("source_access") or {}).values())


def library_url(paper: Mapping[str, Any]) -> str:
    return "https://search.worldcat.org/search?q=" + quote(str(paper.get("title") or ""))


def request_text(paper: Mapping[str, Any]) -> str:
    return (f"Subject: Request for a copy of your paper\n\nDear author,\n\n"
            f"Your paper \"{paper.get('title') or ''}\" looks very relevant to my research. "
            f"Would you be able to share a copy for my personal research use?\n\nThank you,\n[Your name, affiliation]")
