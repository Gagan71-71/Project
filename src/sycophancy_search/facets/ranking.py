"""Explainable cross-facet ranking that keeps relevance and credibility apart.

``relevance`` is query-to-record lexical match only. ``credibility`` features
(identifier validity, provenance completeness, verification, access) are
reported next to it and are never folded into the relevance score, and no model
explanation or citation count can raise either.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Iterable
import math
import re

from ..unified_research_item import UnifiedResearchItem
from .schema import RESTRICTED_ACCESS_CLASSES

_TOKEN = re.compile(r"[a-z0-9]+(?:[-'][a-z0-9]+)*")
_STOP = frozenset("a an and are as at be by for from in into is it of on or that the to with vs versus".split())


def tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall((text or "").lower()) if t not in _STOP and len(t) > 1]


def _fields(item: UnifiedResearchItem) -> dict[str, list[str]]:
    return {"title": tokens(item.title), "summary": tokens(item.summary),
            "classifications": tokens(" ".join(map(str, item.classifications)))}


def relevance_features(query: str, items: list[UnifiedResearchItem]) -> list[dict[str, Any]]:
    q = list(dict.fromkeys(tokens(query)))
    docs = [_fields(i) for i in items]
    n = max(1, len(items))
    df = Counter()
    for d in docs:
        df.update(set(d["title"] + d["summary"] + d["classifications"]))
    out = []
    for item, d in zip(items, docs):
        weights = {"title": 2.0, "summary": 1.0, "classifications": 1.0}
        score, matched = 0.0, []
        for term in q:
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            term_score = 0.0
            for name, words in d.items():
                if not words:
                    continue
                tf = words.count(term)
                if tf:
                    norm = tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * len(words) / 40))
                    term_score += weights[name] * norm
            if term_score:
                matched.append(term)
            score += idf * term_score
        coverage = len(matched) / len(q) if q else 0.0
        out.append({"relevance": round(score, 4), "query_term_coverage": round(coverage, 3),
                    "matched_terms": matched, "unmatched_terms": [t for t in q if t not in matched]})
    return out


def credibility_features(item: UnifiedResearchItem) -> dict[str, Any]:
    ver = item.verification or {}
    prov = item.provenance or {}
    provenance_fields = ["provider", "endpoint", "retrieved_at"]
    return {
        "has_persistent_identifier": bool(item.identifiers),
        "identifier_check": ver.get("identifier", "unknown"),
        "verification_status": ver.get("status", "unverified"),
        "provenance_completeness": round(sum(bool(prov.get(k)) for k in provenance_fields) / len(provenance_fields), 3),
        "access_status": item.access_status,
        "license_status": item.license_status,
        "restricted": item.access_status in RESTRICTED_ACCESS_CLASSES,
    }


def rank_items(query: str, items: Iterable[UnifiedResearchItem]) -> list[dict[str, Any]]:
    """Return items ordered by relevance with every feature that produced the order.

    Ties break by record id so the order is reproducible. Credibility features
    are displayed beside relevance and never change it.
    """
    items = list(items)
    rel = relevance_features(query, items)
    ranked = [{"item": item, "relevance": r, "credibility": credibility_features(item)}
              for item, r in zip(items, rel)]
    ranked.sort(key=lambda x: (-x["relevance"]["relevance"], -x["relevance"]["query_term_coverage"],
                               x["item"].record_id))
    for position, row in enumerate(ranked, start=1):
        row["rank"] = position
        cov = row["relevance"]["query_term_coverage"]
        row["why_retrieved"] = (
            f"Matched {len(row['relevance']['matched_terms'])} of "
            f"{len(row['relevance']['matched_terms']) + len(row['relevance']['unmatched_terms'])} query terms"
            f" ({', '.join(row['relevance']['matched_terms']) or 'none'}) in {row['item'].provider} metadata."
            if cov else f"Returned by {row['item'].provider} for this query; no query term appears in its title or summary.")
    return ranked
