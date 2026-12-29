"""Workspace capabilities the Manuscript chat runs when the question asks for them.

Routing is by plain keywords, not by the model, so a small local model cannot
skip a tool or invent its output.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .systematic_review import deduplicate_records
from .ui_panels.evidence_actions import review_records

_CAUSAL = re.compile(r"\bcaus\w*|\bneurosync\b|^\s*(does|do|can|will)\b.*\b(reduce|increase|prevent|improve|"
                     r"lead|affect|lower|raise|worsen)\w*", re.I)
_REVIEW = re.compile(r"systematic review|\bprisma\b|\bscreen(ing)?\b|\bdedup\w*|\bduplicates?\b", re.I)
_DATA = re.compile(r"\bdata ?sets?\b", re.I)
_CONTRADICTION = re.compile(r"\bcontradict\w*|\bdisagree\w*|\binconsisten\w*|\bconflict(?:s|ing)?\b(?! of interest)", re.I)
_SKEW = re.compile(r"\bskew\w*|\bimbalanc\w*|\bclass balance\b", re.I)
_SKEW_WITH_FILE = re.compile(r"\bdistribut\w*|\boutliers?\b|\bmissing (values|data)\b|\bbalanced?\b", re.I)
_RECORD = re.compile(r"\bintent\b|\bapprais\w*|\bhuman review\b|\bwhat (did|have) i\b|"
                     r"\bmy (review|focus|notes?|corrections?|ratings?)\b|\bearlier analys\w*", re.I)
MAX_COMPARED_PAPERS = 12
_WHOLE = re.compile(r"\b(whole|entire) project\b|\ball (my |the |saved )*(papers|studies)\b", re.I)
MAX_NEUROSYNC_PAPERS = 20


def wanted(question: str, *, has_table: bool = False) -> list[str]:
    q = question or ""
    names = [name for name, pattern in (("neurosync", _CAUSAL), ("contradiction", _CONTRADICTION),
                                        ("systematic_review", _REVIEW), ("datasets", _DATA), ("record", _RECORD))
             if pattern.search(q)]
    if _SKEW.search(q) or (has_table and (not q.strip() or _SKEW_WITH_FILE.search(q))):
        names.append("skew")
    return names


def _contradictions(question: str, papers: list[dict[str, Any]], project: Any) -> dict[str, Any]:
    from . import manuscript_assistant as ma
    papers = [p for p in papers if p.get("abstract")][:MAX_COMPARED_PAPERS]
    if len(papers) < 2:
        return {"error": "Save at least two papers with abstracts to compare them."}
    packs = [ma.analyze_paper(p, question, project, i) for i, p in enumerate(papers, 1)]
    titles = {p["paper_id"]: p["title"] for p in packs}
    pairs = [{"papers": [titles[i] for i in r["papers"]], "reading": r["reading"]}
             for r in ma.cross_paper(packs) if r["finding_directions_differ"]]
    return {"compared": len(packs), "differing": pairs}


def scope(question: str, saved: list[dict[str, Any]], used: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The whole project when asked for (or nothing matched), else the papers the answer used."""
    return saved if _WHOLE.search(question or "") or not used else used


def run(question: str, saved: list[dict[str, Any]], used: list[dict[str, Any]], *, client: Any,
        store_root: Any, project_id: str, project: Any = None,
        table: dict[str, Any] | None = None, context: Any = None) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for name in wanted(question, has_table=table is not None):
        try:
            if name == "skew":
                results[name] = table or {"error": "Attach a data file (CSV, TSV, XLSX or JSON) to check it for skew."}
            elif name == "record":
                from .assistant_context import listing
                results[name] = {"lines": listing(context or {})}
            elif name == "contradiction":
                # Compare across every saved paper unless the question already narrowed to two or more.
                results[name] = _contradictions(question, used if len(used) >= 2 and not _WHOLE.search(question)
                                                else saved, project)
            elif name == "neurosync":
                papers = [dict(p) for p in scope(question, saved, used) if p.get("abstract")][:MAX_NEUROSYNC_PAPERS]
                if client is None:
                    results[name] = {"error": "NeuroSync needs the local model."}
                elif not papers:
                    results[name] = {"error": "None of these papers has an abstract to read."}
                else:
                    from .causal_engine_service import answer_causal_question
                    out = answer_causal_question(question, papers=papers, client=client, verify_client=client,
                                                 harms=0, use_registry=False, use_chembl=False,
                                                 # The chat reads only what the workspace holds: no open-access
                                                 # download (full_text) and no model download (matcher).
                                                 full_text=None, matcher=None)
                    results[name] = {"summary": out.get("summary") or {}, "papers": len(papers),
                                     "error": out.get("error")}
            elif name == "systematic_review":
                papers = scope(question, saved, used)
                found = deduplicate_records(review_records({"papers": papers}))
                results[name] = {"records": len(papers), "retained": found["unique_records"],
                                 "duplicates": found["duplicates_removed"]}
            else:
                from .dataset_registry import DatasetRegistry
                results[name] = {"records": [
                    {"id": r.get("dataset_id"), "file": (r.get("profile") or {}).get("file_name"),
                     "validation": (r.get("validation") or {}).get("status")}
                    for r in DatasetRegistry(Path(store_root)).list(project_id)]}
        except Exception as exc:  # one tool failing must not lose the answer
            results[name] = {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    return results
