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
_WHOLE = re.compile(r"\b(whole|entire) project\b|\ball (my |the |saved )*(papers|studies)\b", re.I)
MAX_NEUROSYNC_PAPERS = 20


def wanted(question: str) -> list[str]:
    return [name for name, pattern in (("neurosync", _CAUSAL), ("systematic_review", _REVIEW), ("datasets", _DATA))
            if pattern.search(question or "")]


def scope(question: str, saved: list[dict[str, Any]], used: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The whole project when asked for (or nothing matched), else the papers the answer used."""
    return saved if _WHOLE.search(question or "") or not used else used


def run(question: str, saved: list[dict[str, Any]], used: list[dict[str, Any]], *, client: Any,
        store_root: Any, project_id: str) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for name in wanted(question):
        try:
            if name == "neurosync":
                papers = [dict(p) for p in scope(question, saved, used) if p.get("abstract")][:MAX_NEUROSYNC_PAPERS]
                if client is None:
                    results[name] = {"error": "NeuroSync needs the local model."}
                elif not papers:
                    results[name] = {"error": "None of these papers has an abstract to read."}
                else:
                    from .causal_engine_service import answer_causal_question
                    out = answer_causal_question(question, papers=papers, client=client, verify_client=client,
                                                 harms=0, use_registry=False, use_chembl=False)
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
