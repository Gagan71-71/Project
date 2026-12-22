"""NeuroSync inside the literature search: one question, one paper list, one verdict.

The causal engine keeps its own targeted search. This module hands it the papers the workspace search
already found, so both sets are judged together, and then records on each listed paper what the engine
did with it. It changes no verdict: it only joins inputs and labels outputs.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Mapping

from . import causal_engine_service as svc
from .licensing.paper_licensing import summarize_paper_licence
from .link_validation import verify_live_candidate


def _keys(paper: Mapping[str, Any]) -> list[str]:
    """Identity keys for one paper, the same three the engine joins on (PMID, DOI, long title)."""
    record = svc.normalize_record(paper)
    pmid = str(record.get("pmid") or "")
    doi = str((record.get("identifiers") or {}).get("doi") or paper.get("doi") or "").lower()
    title = svc._title_key(record.get("title"))
    keys = [f"pmid:{pmid}"] if pmid and not pmid.startswith("doi:") else []
    if doi:
        keys.append(f"doi:{doi}")
    if len(title) > 20:
        keys.append(f"title:{title}")
    return keys


def _reading(pid: str, engine: Mapping[str, Any], cards: Mapping[str, list]) -> dict[str, Any]:
    result = engine.get("result") or {}
    if pid in cards:
        return {"status": "evidence", "statements": [{"role": c.get("role"), "snippet": c.get("snippet")}
                                                     for c in cards[pid]]}
    if pid in (result.get("final_top") or []):
        return {"status": "compared"}
    judged = ((result.get("rerank") or {}).get("judged") or {}).get(pid)
    if judged is not None:
        return {"status": "read", "full_match": bool(judged.get("full_match"))}
    return {"status": "read"}


def _listed_record(record: Mapping[str, Any]) -> dict[str, Any]:
    """An engine-only paper in the shape the results list reads."""
    pmid = str(record.get("pmid") or "")
    return {"title": record.get("title"), "abstract": record.get("abstract"), "year": record.get("year"),
            "doi": (record.get("identifiers") or {}).get("doi") or record.get("doi"),
            "url": record.get("url") or (f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid.isdigit() else None),
            "sources": list(record.get("providers") or []), "publication_types": record.get("publication_types"),
            "relevance_band": "causal engine",
            "explanation": "Found by the causal engine's targeted search."}


def _check_identity(paper: dict[str, Any], verify_record: Callable[..., Any]) -> None:
    """The same DOI/identity and licence checks the search runs; a paper that fails stays listed and says so."""
    try:
        passed = verify_record(paper) is not None
    except Exception as exc:  # one unreachable registry must not lose the answer
        paper["explanation"] += f" The publication identity check could not run ({type(exc).__name__})."
    else:
        if not passed:
            paper["explanation"] += " It did NOT pass the publication identity check; verify it before citing."
    paper["licence_summary"] = summarize_paper_licence(paper)


def attach_causal_reading(result: dict[str, Any], question: str, *, verify: bool = True,
                          answer: Callable[..., Mapping[str, Any]] | None = None,
                          verify_record: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Run the causal engine on the search's papers plus its own, and put its reading into ``result``.

    Sets ``result["neurosync"]`` (verdict summary). Each listed paper the engine read gets ``causal_reading``.
    Papers it used as evidence move to the top of ``top_results``; papers only it found are added to the list.
    """
    answer = answer or svc.answer_causal_question
    found = [p for p in result.get("papers", []) if p.get("title") and p.get("abstract")]
    engine = answer(question, verify=verify, extra_papers=found)
    summary = dict(engine.get("summary") or {})
    # Handle non-causal or ambiguous questions gracefully: record the status and return
    # without trying to annotate papers (there are none from the engine).
    verdict = summary.get("verdict", "")
    if verdict in ("NOT_CAUSAL", "CLARIFICATION_NEEDED"):
        result["neurosync"] = {"question": question, "proposition": engine.get("proposition"),
                               "pool_size": 0, "summary": summary,
                               "error": engine.get("error"),
                               "clarification_needed": engine.get("clarification_needed", False),
                               "clarification_question": engine.get("clarification_question", "")}
        return result
    cards: dict[str, list] = {}
    for card in summary.get("evidence") or []:
        cards.setdefault(str(card.get("paper_id")), []).append(card)

    papers = list(result.get("papers", []))
    index: dict[str, dict[str, Any]] = {}
    for paper in papers:
        paper.pop("causal_reading", None)
        for key in _keys(paper):
            index.setdefault(key, paper)
    deciding, extra = [], []
    for record in engine.get("candidate_records") or []:
        pid = str(record.get("pmid") or record.get("id") or "")
        keys = _keys(record)
        paper = next((index[k] for k in keys if k in index), None)
        if paper is None:
            paper = _listed_record(record)
            papers.append(paper)
            extra.append(paper)
            for key in keys:
                index.setdefault(key, paper)
        paper["causal_reading"] = _reading(pid, engine, cards)
        if pid in cards:
            deciding.append(paper)

    if extra:
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda p: _check_identity(p, verify_record or verify_live_candidate), extra))

    listed, seen = [], set()
    for paper in deciding + list(result.get("top_results", [])) + extra:
        if id(paper) not in seen:
            seen.add(id(paper))
            listed.append(paper)
    result["papers"] = papers
    result["top_results"] = listed
    result["neurosync"] = {"question": question, "proposition": engine.get("proposition"),
                           "pool_size": engine.get("pool_size", 0), "summary": summary,
                           "error": engine.get("error")}
    return result
