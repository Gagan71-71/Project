"""Domain-agnostic intent tagging and diversity-aware result selection.

Signals are explanatory metadata, not substitutes for topic relevance or source
verification. The module intentionally uses transparent lexical heuristics so it
works without API keys or downloaded models.
"""
from __future__ import annotations
import re
from collections import Counter
from .text import tokenize

INTENT_PATTERNS = {
    "definition_overview": ("what is", "definition", "overview", "introduction", "taxonomy", "conceptual framework"),
    "evidence_research": ("study", "experiment", "empirical", "evidence", "results", "findings", "analysis"),
    "methods_implementation": ("method", "methodology", "implementation", "architecture", "system design", "algorithm", "workflow"),
    "measurement_benchmarks": ("benchmark", "evaluation", "metric", "measurement", "dataset", "performance"),
    "solutions_mitigation": ("mitigation", "prevent", "reduce", "improve", "solution", "intervention", "best practices"),
    "impact_risks": ("impact", "risk", "harm", "safety", "consequence", "effect", "failure"),
    "comparison": ("versus", "comparison", "comparative", "trade-off", "alternative", "survey"),
    "policy_governance": ("policy", "regulation", "compliance", "governance", "standard", "guideline"),
    "news_updates": ("news", "announcement", "update", "release", "2026", "2025"),
    "critique_limitations": ("limitation", "critique", "challenge", "gap", "open problem", "future work"),
}

TECHNICAL_MARKERS = (
    "algorithm", "architecture", "benchmark", "dataset", "equation", "experiment",
    "implementation", "methodology", "model", "protocol", "regression", "statistical",
    "theorem", "training", "validation", "api", "code", "configuration", "specification",
)


def _text(record: dict) -> str:
    fields = [record.get(k, "") for k in ("title", "abstract", "summary", "description", "key_takeaway", "content", "full_text", "venue")]
    keywords = record.get("keywords") or []
    return " ".join(str(x or "") for x in fields) + " " + " ".join(map(str, keywords))


def classify_intents(record: dict) -> list[str]:
    text = re.sub(r"\s+", " ", _text(record).lower())
    hits = []
    for label, patterns in INTENT_PATTERNS.items():
        if any(term in text for term in patterns):
            hits.append(label)
    return hits or ["general_reference"]


def technical_depth(record: dict) -> dict:
    text = _text(record).lower()
    words = tokenize(text)
    marker_hits = sorted({m for m in TECHNICAL_MARKERS if m in text})
    has_abstract = bool(record.get("abstract") or record.get("description"))
    has_full_text = bool(record.get("full_text") or record.get("content"))
    score = min(1.0, len(marker_hits) / 8.0 + (0.15 if has_abstract else 0) + (0.2 if has_full_text else 0))
    level = "technical" if score >= 0.65 else "practitioner" if score >= 0.3 else "introductory_or_unknown"
    return {"technical_depth_score": round(score, 3), "technical_depth_label": level,
            "technical_markers": marker_hits, "technical_word_count": len(words)}


def _tokens(record: dict) -> set[str]:
    return set(tokenize(_text(record)))


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / max(1, len(a | b))


def add_universal_signals(records: list[dict]) -> list[dict]:
    """Attach intent and depth labels; does not modify relevance scores."""
    out = []
    for original in records:
        row = dict(original)
        row["intent_clusters"] = classify_intents(row)
        row.update(technical_depth(row))
        out.append(row)
    return out


def diversify_rank(records: list[dict], top_k: int = 100, relevance_weight: float = 0.82) -> list[dict]:
    """Greedy MMR within strict relevance tiers; relevance remains dominant.

    Intent clusters contribute a small novelty bonus, never a relevance-tier
    promotion. The raw relevance_score remains unchanged for evaluation.
    """
    if top_k <= 0:
        return []
    tagged = add_universal_signals(records)
    result = []
    tiers = sorted({int(r.get("rank_tier", 3)) for r in tagged})
    for tier in tiers:
        pool = [r for r in tagged if int(r.get("rank_tier", 3)) == tier]
        selected: list[dict] = []
        remaining = list(pool)
        remaining_tokens = [_tokens(row) for row in pool]
        # Highest similarity to anything selected so far, updated as papers are selected.
        redundancy_so_far = [0.0] * len(pool)
        max_score = max([float(x.get("relevance_score", 0) or 0) for x in pool] + [1.0])
        while remaining and len(result) + len(selected) < top_k:
            best_index = None; best_value = float("-inf")
            chosen_intents = {i for chosen in selected for i in chosen.get("intent_clusters", [])}
            for candidate_index, candidate in enumerate(remaining):
                relevance = float(candidate.get("relevance_score", 0) or 0) / max_score
                redundancy = redundancy_so_far[candidate_index]
                new_intents = set(candidate.get("intent_clusters", [])) - chosen_intents
                novelty = min(1.0, len(new_intents) / 2.0)
                value = relevance_weight * relevance - (1.0 - relevance_weight) * redundancy + 0.04 * novelty
                if value > best_value:
                    best_index, best_value = candidate_index, value
            best = dict(remaining.pop(best_index))
            best_tokens = remaining_tokens.pop(best_index)
            best["diversity_score"] = round(best_value, 5)
            best["max_similarity_to_higher_selected"] = round(redundancy_so_far.pop(best_index), 4)
            selected.append(best)
            redundancy_so_far = [max(previous, _jaccard(tokens, best_tokens))
                                 for previous, tokens in zip(redundancy_so_far, remaining_tokens)]
        result.extend(selected)
        if len(result) >= top_k:
            break
    for idx, row in enumerate(result, 1):
        row["display_rank"] = idx
    return result[:top_k]
