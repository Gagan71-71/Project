"""Bounded, paginated, rate-aware iterative citation expansion with an audit trail.

The expander is transport-agnostic: it calls ``fetch_page(work_id, direction,
cursor)`` which must return ``{"results": [record, ...], "next_cursor": str|None}``.
Ready-made fetchers for OpenAlex (cursor paging) and Semantic Scholar
(offset paging) call :func:`sycophancy_search.providers._get`, so they inherit
that module's host allowlist, Semantic Scholar one-request-per-second pacing,
Retry-After handling for 429/5xx, response size cap and cache. Rate limiting is
intentionally NOT re-implemented here.

Guarantees (each tested):
* the node set never exceeds ``max_nodes`` and fetch calls never exceed ``max_requests``;
* a repeated or unchanged pagination cursor stops paging that work (no loops);
* malformed pages and fetch errors mark the work incomplete -- never silently complete;
* after ``max_consecutive_errors`` failures the expansion halts (circuit breaker);
* every skipped, truncated or unidentifiable result is counted in ``coverage``;
* traversal order is deterministic for a deterministic fetcher.
"""
from __future__ import annotations

import os
import re
from typing import Any, Callable
from urllib.parse import quote

from .identity import work_identifiers, normalize_title

DIRECTIONS = ("backward", "forward")
SCHEMA_VERSION = "citation_expansion/1.0"


def _bounded_int(name: str, value: Any, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if not (minimum <= value <= maximum):
        raise ValueError(f"{name} must be within [{minimum}, {maximum}]")
    return value


def work_key(record_or_id: Any) -> str:
    """Stable expansion key: doi > openalex > s2 > pmid > arxiv; "" if none."""
    if isinstance(record_or_id, str):
        from .reconciliation import reference_descriptor
        record_or_id = reference_descriptor(record_or_id)
    if not isinstance(record_or_id, dict):
        return ""
    ids = work_identifiers(record_or_id)
    for ns in ("doi", "openalex", "s2", "pmid", "arxiv"):
        if ids.get(ns):
            return f"{ns}:{ids[ns]}"
    return ""


# Identifier namespaces each provider's fetcher accepts, in preference order.
PROVIDER_FETCH_IDS: dict[str, tuple[tuple[str, str], ...]] = {
    "openalex": (("openalex", "{}"),),
    "semantic_scholar": (("s2", "{}"), ("doi", "DOI:{}"), ("pmid", "PMID:{}"), ("arxiv", "ARXIV:{}")),
    "crossref": (("doi", "{}"),),
}


def default_fetch_id(provider: str, identifiers: dict[str, str]) -> str | None:
    prefs = PROVIDER_FETCH_IDS.get(provider)
    if prefs is None:  # unknown provider: hand over the primary identifier value
        for ns in ("doi", "openalex", "s2", "pmid", "arxiv"):
            if identifiers.get(ns):
                return identifiers[ns]
        return None
    for ns, fmt in prefs:
        if identifiers.get(ns):
            return fmt.format(identifiers[ns])
    return None


def expand_citation_frontier(
    seeds: list[Any],
    fetch_page: Callable[[str, str, str | None], dict[str, Any]],
    *,
    provider: str = "unknown",
    direction: str = "backward",
    max_depth: int = 1,
    max_nodes: int = 100,
    max_requests: int = 50,
    max_pages_per_work: int = 5,
    max_consecutive_errors: int = 3,
    fetch_id: Callable[[dict[str, str]], str | None] | None = None,
) -> dict[str, Any]:
    """Breadth-first citation expansion bounded by depth, nodes, requests and pages.

    ``seeds`` are identifier strings or records. ``fetch_id`` maps a node's
    normalized identifiers (``{"doi": ..., "openalex": ...}``) to the
    provider-specific identifier passed to ``fetch_page``; by default
    :data:`PROVIDER_FETCH_IDS` is used. A node with no identifier the provider
    accepts is marked ``incomplete_no_fetchable_identifier`` without a request.
    Nodes are de-duplicated through an alias index over every identifier seen,
    so the same work arriving with an extra DOI is not expanded twice.
    """
    directions = ("backward", "forward") if direction == "both" else (direction,)
    if any(d not in DIRECTIONS for d in directions):
        raise ValueError("direction must be 'backward', 'forward' or 'both'")
    max_depth = _bounded_int("max_depth", max_depth, 0, 5)
    max_nodes = _bounded_int("max_nodes", max_nodes, 1, 10_000)
    max_requests = _bounded_int("max_requests", max_requests, 0, 10_000)
    max_pages_per_work = _bounded_int("max_pages_per_work", max_pages_per_work, 1, 1_000)
    max_consecutive_errors = _bounded_int("max_consecutive_errors", max_consecutive_errors, 1, 100)
    if not callable(fetch_page):
        raise TypeError("fetch_page must be callable")
    fetch_id = fetch_id or (lambda ids: default_fetch_id(provider, ids))

    audit: list[dict[str, Any]] = []
    records: dict[str, dict[str, Any]] = {}
    edges: dict[tuple[str, str], dict[str, Any]] = {}
    work_status: dict[str, str] = {}
    counters = {"requests": 0, "results_seen": 0, "unidentifiable_results": 0,
                "results_dropped_by_node_bound": 0, "edges_dropped_by_node_bound": 0,
                "self_reference_results": 0, "duplicate_results": 0, "malformed_pages": 0,
                "fetch_errors": 0, "cursor_repeats": 0, "page_bound_hits": 0, "invalid_seeds": 0,
                "duplicate_seeds": 0, "no_fetchable_identifier": 0}
    stopped_reason = "frontier_exhausted"
    alias: dict[str, str] = {}
    node_ids: dict[str, dict[str, str]] = {}

    def identifiers_of(obj: Any) -> dict[str, str]:
        if isinstance(obj, str):
            from .reconciliation import reference_descriptor
            obj = reference_descriptor(obj)
        return work_identifiers(obj) if isinstance(obj, dict) else {}

    def lookup(ids: dict[str, str]) -> str | None:
        hits = sorted({alias[f"{ns}:{v}"] for ns, v in ids.items() if f"{ns}:{v}" in alias})
        return hits[0] if hits else None

    def register(key: str, ids: dict[str, str]) -> None:
        merged = node_ids.setdefault(key, {})
        for ns, v in ids.items():
            merged.setdefault(ns, v)
            alias.setdefault(f"{ns}:{v}", key)

    frontier: list[str] = []
    for s in seeds or []:
        key = work_key(s)
        if not key:
            counters["invalid_seeds"] += 1
            audit.append({"event": "invalid_seed", "seed": str(s)[:200]})
            continue
        seed_ids = identifiers_of(s)
        existing = lookup(seed_ids)
        if existing:
            counters["duplicate_seeds"] += 1
            register(existing, seed_ids)
            continue
        if len(records) >= max_nodes:
            counters["results_dropped_by_node_bound"] += 1
            audit.append({"event": "seed_dropped_by_node_bound", "work": key})
            continue
        rec = dict(s) if isinstance(s, dict) else {"id": s}
        rec["expansion_provenance"] = {"role": "seed", "depth": 0, "provider": provider, "node_key": key}
        records[key] = rec
        register(key, seed_ids)
        frontier.append(key)

    consecutive_errors = 0
    halted = False
    for depth in range(1, max_depth + 1):
        next_frontier: list[str] = []
        for work in sorted(frontier):
            for d in directions:
                status_key = f"{work}|{d}"
                cursor: str | None = None
                seen_cursors: set[str] = set()
                pages = 0
                provider_id = fetch_id(dict(node_ids.get(work, {})))
                if not provider_id:
                    counters["no_fetchable_identifier"] += 1
                    audit.append({"event": "no_fetchable_identifier", "work": work, "direction": d})
                    work_status[status_key] = "incomplete_no_fetchable_identifier"
                    continue
                work_status[status_key] = "in_progress"
                while True:
                    if counters["requests"] >= max_requests:
                        stopped_reason = "request_budget_exhausted"
                        work_status[status_key] = "incomplete_request_budget"
                        halted = True
                        break
                    counters["requests"] += 1
                    pages += 1
                    try:
                        page = fetch_page(provider_id, d, cursor)
                    except Exception as exc:  # fail closed; never surface raw messages (may contain secrets)
                        counters["fetch_errors"] += 1
                        consecutive_errors += 1
                        audit.append({"event": "fetch_error", "work": work, "direction": d, "page": pages,
                                      "error_type": type(exc).__name__})
                        work_status[status_key] = "incomplete_fetch_error"
                        if consecutive_errors >= max_consecutive_errors:
                            stopped_reason = "circuit_open_consecutive_errors"
                            halted = True
                        break
                    if not isinstance(page, dict) or not isinstance(page.get("results"), list) or \
                            (page.get("next_cursor") is not None and not isinstance(page.get("next_cursor"), str)):
                        counters["malformed_pages"] += 1
                        consecutive_errors += 1
                        audit.append({"event": "malformed_page", "work": work, "direction": d, "page": pages})
                        work_status[status_key] = "incomplete_malformed_page"
                        if consecutive_errors >= max_consecutive_errors:
                            stopped_reason = "circuit_open_consecutive_errors"
                            halted = True
                        break
                    consecutive_errors = 0
                    added = 0
                    for result in page["results"]:
                        counters["results_seen"] += 1
                        rids = work_identifiers(result) if isinstance(result, dict) else {}
                        key = lookup(rids) or (work_key(result) if rids else "")
                        if not key:
                            counters["unidentifiable_results"] += 1
                            audit.append({"event": "unidentifiable_result", "work": work, "direction": d,
                                          "page": pages, "title": normalize_title((result or {}).get("title")
                                                                                  if isinstance(result, dict) else "")[:120]})
                            continue
                        if key == work:
                            counters["self_reference_results"] += 1
                            continue
                        if key not in records:
                            if len(records) >= max_nodes:
                                counters["results_dropped_by_node_bound"] += 1
                                counters["edges_dropped_by_node_bound"] += 1
                                audit.append({"event": "node_bound_reached", "work": work, "dropped": key})
                                work_status[status_key] = "truncated_node_bound"
                                continue
                            rec = dict(result)
                            rec["expansion_provenance"] = {"role": "discovered", "node_key": key, "depth": depth, "direction": d,
                                                           "discovered_from": work, "provider": provider, "page": pages}
                            records[key] = rec
                            register(key, rids)
                            next_frontier.append(key)
                            added += 1
                        else:
                            register(key, rids)
                            counters["duplicate_results"] += 1
                        pair = (work, key) if d == "backward" else (key, work)
                        edges.setdefault(pair, {"citing": pair[0], "cited": pair[1], "provider": provider,
                                                "direction": d, "page": pages, "depth": depth})
                    nxt = page.get("next_cursor")
                    audit.append({"event": "page_fetched", "work": work, "direction": d, "page": pages,
                                  "results": len(page["results"]), "new_nodes": added, "has_next": bool(nxt)})
                    if not nxt:
                        if work_status[status_key] == "in_progress":
                            work_status[status_key] = "complete"
                        break
                    if nxt == cursor or nxt in seen_cursors:
                        counters["cursor_repeats"] += 1
                        audit.append({"event": "cursor_repeat", "work": work, "direction": d, "page": pages})
                        work_status[status_key] = "incomplete_cursor_repeat"
                        break
                    if pages >= max_pages_per_work:
                        counters["page_bound_hits"] += 1
                        audit.append({"event": "page_bound_reached", "work": work, "direction": d, "page": pages})
                        work_status[status_key] = "incomplete_page_bound"
                        break
                    seen_cursors.add(nxt)
                    cursor = nxt
                if halted:
                    break
            if halted:
                break
        if halted:
            break
        frontier = next_frontier
        if not frontier:
            break
    else:
        if frontier and max_depth > 0:
            stopped_reason = "depth_bound_reached"
    if max_depth == 0:
        stopped_reason = "depth_bound_reached" if frontier else "frontier_exhausted"

    statuses = list(work_status.values())
    expanded_keys = {k.split("|", 1)[0] for k in work_status}
    coverage = {
        "seeds_requested": len(seeds or []), "seeds_accepted": sum(1 for r in records.values()
                                                                   if r["expansion_provenance"]["role"] == "seed"),
        "nodes": len(records), "max_nodes": max_nodes, "edges": len(edges),
        "requests_used": counters["requests"], "max_requests": max_requests,
        "work_directions_attempted": len(statuses),
        "work_directions_complete": statuses.count("complete"),
        "work_directions_incomplete": sum(1 for s in statuses if s != "complete"),
        "nodes_never_expanded": sum(1 for k in records if k not in expanded_keys),
        **{k: v for k, v in counters.items() if k != "requests"},
        "complete": stopped_reason == "frontier_exhausted" and all(s == "complete" for s in statuses)
                    and counters["results_dropped_by_node_bound"] == 0 and counters["unidentifiable_results"] == 0,
    }
    return {
        "schema_version": SCHEMA_VERSION, "provider": provider, "directions": list(directions),
        "bounds": {"max_depth": max_depth, "max_nodes": max_nodes, "max_requests": max_requests,
                   "max_pages_per_work": max_pages_per_work, "max_consecutive_errors": max_consecutive_errors},
        "stopped_reason": stopped_reason,
        "records": [records[k] for k in records],
        "edges": [edges[k] for k in sorted(edges)],
        "work_status": dict(sorted(work_status.items())),
        "audit": audit, "coverage": coverage,
        "limitations": ["Expansion is bounded; unexpanded and truncated works are listed in coverage and audit.",
                        "Provider reference lists are incomplete for some works; absence of an edge is not absence of citation."],
    }


def expansion_observations(result: dict[str, Any]) -> list[dict[str, Any]]:
    """Convert expansion edges into reconciliation observations."""
    by_key = {r["expansion_provenance"]["node_key"]: r for r in result.get("records", [])
              if isinstance(r.get("expansion_provenance"), dict) and r["expansion_provenance"].get("node_key")}
    out = []
    for e in result.get("edges", []):
        citing, cited = by_key.get(e["citing"]), by_key.get(e["cited"])
        if citing is None or cited is None:
            continue
        out.append({"citing": {k: v for k, v in citing.items() if k != "expansion_provenance"},
                    "cited": {k: v for k, v in cited.items() if k != "expansion_provenance"},
                    "provider": e["provider"], "direction": e["direction"]})
    return out


# ---------------------------------------------------------------------------
# Provider fetchers (network via providers._get; mocked in tests).
_OPENALEX_W = re.compile(r"^W\d+$")
_S2_SAFE = re.compile(r"^(?:[0-9a-f]{40}|(?:DOI|PMID|ARXIV|CorpusId):[A-Za-z0-9._/()\-:;]+)$", re.I)


def openalex_fetch_page(work_id: str, direction: str, cursor: str | None) -> dict[str, Any]:
    """OpenAlex cursor paging: backward = ``cited_by:W``, forward = ``cites:W``."""
    from ..providers import _get, _openalex_record
    wid = str(work_id).rsplit("/", 1)[-1].upper()
    if not _OPENALEX_W.match(wid):
        raise ValueError("OpenAlex work ID required (W + digits)")
    if direction not in DIRECTIONS:
        raise ValueError("invalid direction")
    params = {"filter": ("cited_by:" if direction == "backward" else "cites:") + wid,
              "per-page": 100, "cursor": cursor or "*",
              "select": "id,doi,title,publication_year,authorships,cited_by_count,referenced_works,is_retracted,type"}
    if os.getenv("OPENALEX_MAILTO"):
        params["mailto"] = os.getenv("OPENALEX_MAILTO")
    if os.getenv("OPENALEX_API_KEY"):
        params["api_key"] = os.getenv("OPENALEX_API_KEY")
    data = _get("https://api.openalex.org/works", params)
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        return {"results": None, "next_cursor": None}
    out = []
    for x in data["results"]:
        rec = _openalex_record(x, "OpenAlex citation expansion")
        rec["authorships"] = x.get("authorships") or []
        out.append(rec)
    return {"results": out, "next_cursor": (data.get("meta") or {}).get("next_cursor") or None}


def semantic_scholar_fetch_page(paper_id: str, direction: str, cursor: str | None) -> dict[str, Any]:
    """Semantic Scholar offset paging over /references (backward) or /citations (forward)."""
    from ..providers import _get
    pid = str(paper_id).strip()
    if not _S2_SAFE.match(pid):
        raise ValueError("Semantic Scholar paper ID or prefixed external ID required")
    if direction not in DIRECTIONS:
        raise ValueError("invalid direction")
    offset = int(cursor) if cursor and str(cursor).isdigit() else 0
    endpoint = "references" if direction == "backward" else "citations"
    headers = {"x-api-key": os.getenv("SEMANTIC_SCHOLAR_API_KEY")} if os.getenv("SEMANTIC_SCHOLAR_API_KEY") else None
    data = _get(f"https://api.semanticscholar.org/graph/v1/paper/{quote(pid, safe=':')}/{endpoint}",
                {"offset": offset, "limit": 100, "fields": "paperId,externalIds,title,year,authors"}, headers=headers)
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        return {"results": None, "next_cursor": None}
    inner_key = "citedPaper" if direction == "backward" else "citingPaper"
    out = []
    for item in data["data"]:
        x = (item or {}).get(inner_key) or {}
        ext = x.get("externalIds") or {}
        out.append({"title": x.get("title") or "", "doi": ext.get("DOI") or "", "year": x.get("year"),
                    "semantic_scholar_id": x.get("paperId"), "pmid": ext.get("PubMed") or "",
                    "arxiv_id": ext.get("ArXiv") or "", "authors": x.get("authors") or [],
                    "source": "Semantic Scholar"})
    nxt = data.get("next")
    return {"results": out, "next_cursor": str(nxt) if isinstance(nxt, int) and nxt > offset else None}


def crossref_reference_records(crossref_message: dict[str, Any]) -> list[dict[str, Any]]:
    """Map a Crossref work's ``reference`` list to records, keeping ``doi-asserted-by``."""
    out = []
    for ref in (crossref_message or {}).get("reference") or []:
        if not isinstance(ref, dict):
            continue
        out.append({"doi": ref.get("DOI") or "", "title": ref.get("article-title") or ref.get("volume-title") or "",
                    "year": ref.get("year"), "first_author": ref.get("author") or "",
                    "doi_asserted_by": ref.get("doi-asserted-by") or "", "unstructured": ref.get("unstructured") or "",
                    "source": "Crossref"})
    return out


def crossref_fetch_page(doi: str, direction: str, cursor: str | None) -> dict[str, Any]:
    """Crossref exposes deposited references inline (single page, backward only)."""
    from ..providers import _get
    from .identity import normalize_doi
    if direction != "backward":
        raise ValueError("Crossref reference lists support backward expansion only")
    d = normalize_doi(doi)
    if not d:
        raise ValueError("DOI required")
    data = _get("https://api.crossref.org/works/" + quote(d, safe="/():;._-"))
    msg = (data or {}).get("message") if isinstance(data, dict) else None
    if not isinstance(msg, dict):
        return {"results": None, "next_cursor": None}
    return {"results": crossref_reference_records(msg), "next_cursor": None}
