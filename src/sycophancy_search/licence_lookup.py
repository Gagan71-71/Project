"""Licences and full-text locations looked up before a verdict is shown.

Used by search results, Saved Papers and Find & collect. Every record names the
source it came from. Only hosts already on the research egress list are used.
"""
from __future__ import annotations

import html
import json
import os
import re
import tempfile
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import quote

from .access_resolver import normalize_doi, _get_json

ARXIV_HOST = "export.arxiv.org"
_ARXIV_REF = re.compile(r"(?:arxiv\.org/(?:abs|pdf)/|^10\.48550/arxiv\.|^arxiv:)"
                        r"([a-z-]+(?:\.[a-z]{2})?/\d{7}|\d{4}\.\d{4,5})", re.I)
_ARXIV_ID = re.compile(r"^(?:[a-z-]+(?:\.[a-z]{2})?/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?$", re.I)
_LICENCE_LINK = re.compile(r'class="abs-license">\s*<a href="(https?://(?:creativecommons|arxiv)\.org/[^"]+)"', re.I)
MAX_ARXIV_LOOKUPS = 20
RETRY_FAILED_AFTER = 60  # seconds before a lookup with a failed provider is tried again
WORKERS = 3  # Crossref and OpenAlex only; arXiv asks for one request at a time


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


def crossref_records(entries: Any, today: date | None = None) -> list[dict]:
    """Creative Commons records from Crossref's licence list that are in effect today.

    Publishers also list text-mining terms here, so other links are left out.
    """
    today = today or date.today()
    out = []
    for entry in entries or []:
        url = str(entry.get("URL") or "")
        if "creativecommons.org/" not in url:
            continue
        parts = ((entry.get("start") or {}).get("date-parts") or [[None]])[0]
        if parts and parts[0]:
            year, month, day = (list(parts) + [1, 1])[:3]
            if (year, month, day) > (today.year, today.month, today.day):
                continue  # embargoed: the licence has not started
        source = "Crossref (accepted manuscript)" if entry.get("content-version") == "am" else "Crossref"
        out.append({"source": source, "licence": url, "url": url})
    return out


def _crossref_licences(dois: list[str], get_json) -> dict[str, list[dict]]:
    data = get_json("https://api.crossref.org/works",
                    params={"filter": ",".join("doi:" + d for d in dois), "rows": len(dois),
                            "select": "DOI,license"})
    return {str(item.get("DOI")).casefold(): crossref_records(item.get("license"))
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
    two requests a paper, so it is for short lists. Results are kept in ``cache``;
    one with a failed provider is looked up again after ``RETRY_FAILED_AFTER`` seconds.
    """
    def stale(row: dict | None) -> bool:
        return row is None or bool(row["failed"]) and time.time() - row.get("at", 0) >= RETRY_FAILED_AFTER

    todo = [p for p in papers if stale(cache.get((paper_id(p), by_title)))]
    found: dict[str, dict] = {paper_id(p): {"records": [], "failed": [], "oa": False,
                                             "doi": normalize_doi(p.get("doi")),
                                             "arxiv_id": arxiv_id_of(p)} for p in todo}

    def attempt(row: dict, provider: str, call: Callable[[], Any]) -> Any:
        try:
            return call()
        except Exception:
            row["failed"].append(provider)
            return None

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        if by_title:
            wanted = [(found[paper_id(p)], str(p.get("title"))) for p in todo
                      if p.get("title") and not found[paper_id(p)]["doi"]]
            answers = [(row, pool.submit(crossref_doi_by_title, title, get_json=get_json)) for row, title in wanted]
            for row, answer in answers:
                row["doi"] = attempt(row, "Crossref", answer.result)

        # A comma or pipe would split the batch filter, so such a DOI cannot be checked here.
        for row in found.values():
            if row["doi"] and ("," in row["doi"] or "|" in row["doi"]):
                row["failed"] += ["Crossref", "OpenAlex"]
        dois = list(dict.fromkeys(r["doi"].casefold() for r in found.values()
                                  if r["doi"] and "," not in r["doi"] and "|" not in r["doi"]))
        chunks = [dois[start:start + 40] for start in range(0, len(dois), 40)]
        calls = [(chunk, provider, pool.submit(call, chunk, get_json)) for chunk in chunks
                 for provider, call in (("Crossref", _crossref_licences), ("OpenAlex", _openalex))]
        for chunk, provider, pending in calls:  # applied in a fixed order, whichever answers first
            rows = [r for r in found.values() if r["doi"] and r["doi"].casefold() in chunk]
            try:
                answer = pending.result()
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
        row["at"] = time.time()
        cache[(paper_id(p), by_title)] = row

    return [_with_lookup(p, cache[(paper_id(p), by_title)]) for p in papers]


def _with_lookup(paper: Mapping[str, Any], row: Mapping[str, Any]) -> dict:
    copy = dict(paper)
    kept = list(paper.get("reuse_evidence") or [])
    kept += [r for r in row["records"] if r not in kept]
    if kept:
        copy["reuse_evidence"] = kept
    if row["doi"] and not copy.get("doi"):
        copy["found_doi"] = row["doi"]
    if row["arxiv_id"]:
        copy["arxiv_id"] = row["arxiv_id"]
    copy["full_text_found"] = bool(row["oa"] or row["arxiv_id"] or paper.get("full_text_found"))
    copy["lookup_failed"] = sorted(set(row["failed"]))
    return copy


def remembered(papers: list[dict], cache: dict, *, by_title: bool = False) -> list[dict]:
    """Copies of the papers with what an earlier check found. Never goes online.

    A paper with no earlier check is marked ``licence_checked: False``.
    """
    out = []
    for p in papers:
        key = paper_id(p)
        row = cache.get((key, by_title)) or cache.get((key, not by_title))
        out.append(_with_lookup(p, row) if row else {**p, "licence_checked": False})
    return out


def load_cache(path: Path) -> dict:
    """Saved lookups; an absent or unreadable file means nothing has been checked."""
    try:
        rows = json.loads(Path(path).read_text(encoding="utf-8"))
        return {(str(key), bool(by_title)): {k: row[k] for k in ("records", "failed", "oa", "doi", "arxiv_id", "at")}
                for key, by_title, row in rows}
    except (OSError, ValueError, TypeError, KeyError):
        return {}


def save_cache(path: Path, cache: Mapping) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        json.dump([[key, by_title, row] for (key, by_title), row in cache.items()], out)
    os.replace(temporary, path)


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
