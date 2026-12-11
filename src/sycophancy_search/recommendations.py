"""Evidence-linked, opt-in research-direction recommendations.

Recommendations are generated from the retrieved corpus, not from a fixed
ranked-list template. This offline implementation uses transparent concept
profiles. It labels sparse coverage as a possible gap, never a proven gap.
Selecting a recommendation creates an independent query plan and ranking.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from .text import tokenize

PROFILES = {
    "training_alignment": {
        "label": "Training and alignment mechanisms",
        "description": "How training objectives, RLHF, preference data and reward models shape the target behaviour.",
        "concepts": ("rlhf", "reinforcement learning from human feedback", "reward model", "preference optimization", "preference data", "fine tuning", "alignment training", "dpo"),
        "queries": ("RLHF reward models preference optimization and sycophancy", "training objectives that induce or reduce language model sycophancy"),
        "why": "The corpus contains papers that can be examined for links between training signals, preference learning and the target behaviour.",
    },
    "methods_evaluation": {
        "label": "Methodology and measurement",
        "description": "How researchers operationalise, elicit and measure the behaviour, including datasets and experimental designs.",
        "concepts": ("benchmark", "measurement", "evaluation", "dataset", "multi turn", "experimental design", "elicitation", "metric", "user pressure"),
        "queries": ("methodology benchmarks and measurement of LLM sycophancy", "multi turn experimental designs for evaluating sycophancy under user pressure"),
        "why": "Comparing operational definitions and experimental designs helps establish which findings are comparable and where measurement differs.",
    },
    "prevention_mitigation": {
        "label": "Prevention and mitigation",
        "description": "Interventions intended to reduce sycophancy while preserving helpfulness and responsiveness.",
        "concepts": ("mitigation", "prevent", "reduce", "intervention", "debias", "truthfulness", "calibration", "resistance", "robustness"),
        "queries": ("interventions to prevent or reduce sycophancy in large language models", "truthfulness calibration and robustness methods against user-induced sycophancy"),
        "why": "This direction tests what interventions change the behaviour, rather than only documenting when it occurs.",
    },
    "guardrails_robustness": {
        "label": "Guardrails and robustness under pressure",
        "description": "Whether system instructions, policies, safety constraints and evaluation-time controls prevent capitulation under repeated pressure.",
        "concepts": ("guardrail", "system prompt", "instruction hierarchy", "policy", "safety constraint", "robustness", "adversarial", "pressure", "refusal"),
        "queries": ("LLM guardrails robustness against repeated user pressure and sycophancy", "system instructions and safety constraints preventing language model capitulation"),
        "why": "This explores whether controls remain effective across turns and when users persistently challenge a model.",
    },
    "mechanisms_triggers": {
        "label": "Mechanisms and elicitation triggers",
        "description": "Why and under what conversational conditions models shift positions or agree with users.",
        "concepts": ("mechanism", "cause", "trigger", "user stance", "disagreement", "pushback", "challenge", "repeated", "pressure", "position change"),
        "queries": ("mechanisms causing LLM position changes after repeated user disagreement", "user pushback persistent challenge and sycophantic responses in AI"),
        "why": "This direction focuses on the causal and conversational conditions associated with the behaviour.",
    },
    "contradictions_gaps": {
        "label": "Contradictory findings and research gaps",
        "description": "Where results disagree, methods do not generalise, or evidence remains incomplete.",
        "concepts": ("limitation", "future work", "open question", "contradict", "inconsistent", "generalization", "replication", "failure mode", "gap"),
        "queries": ("limitations contradictory findings and open questions in LLM sycophancy research", "generalization replication and unresolved problems in AI sycophancy studies"),
        "why": "A synthesis of limitations and inconsistent findings can identify what the current corpus does not yet establish.",
    },
    "human_ai_effects": {
        "label": "Human–AI interaction and downstream effects",
        "description": "How model agreement affects user beliefs, trust, decisions and human–AI interaction.",
        "concepts": ("user belief", "trust", "decision", "persuasion", "human ai interaction", "belief change", "reliance", "harm"),
        "queries": ("effects of AI sycophancy on user beliefs trust and decision making", "human AI interaction consequences of agreeable or sycophantic language models"),
        "why": "This connects model behaviour to its consequences for people and decisions.",
    },
}


def _record_text(p: dict[str, Any]) -> str:
    vals = [p.get(k) for k in ("title", "abstract", "methods", "findings", "full_text", "summary", "key_takeaway")]
    kw = p.get("keywords") or []
    if isinstance(kw, str): kw = [kw]
    return " ".join(str(x) for x in vals if x) + " " + " ".join(map(str, kw))


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def _identity(p: dict[str, Any]) -> str:
    return str(p.get("doi") or p.get("openalex_id") or p.get("title") or id(p))


def _hits(text: str, concepts: tuple[str, ...]) -> list[str]:
    t = _norm(text)
    return [c for c in concepts if c in t]


def generate_recommendations(query: str, papers: list[dict[str, Any]], max_recommendations: int = 7) -> dict[str, Any]:
    """Profile papers and produce evidence-linked suggestions for user selection."""
    if not query.strip():
        raise ValueError("query must not be empty")
    unique: dict[str, dict[str, Any]] = {}
    for p in papers:
        if p.get("title"):
            unique.setdefault(_identity(p), p)
    corpus = list(unique.values())
    total = len(corpus)
    recs = []
    for key, profile in PROFILES.items():
        matched = []
        aggregate_hits: set[str] = set()
        for p in corpus:
            hits = _hits(_record_text(p), profile["concepts"])
            if hits:
                aggregate_hits.update(hits)
                matched.append({"paper_id": _identity(p), "title": p.get("title"), "doi": p.get("doi"),
                                "url": p.get("url"), "matched_concepts": hits[:8]})
        coverage = len(matched) / total if total else 0.0
        # Sparse corpus coverage is a prompt to investigate, not evidence of a field-wide gap.
        if total == 0:
            status = "no_corpus"
        elif coverage < 0.15:
            status = "possible_undercoverage"
        elif coverage < 0.40:
            status = "moderate_coverage"
        else:
            status = "substantial_corpus_coverage"
        reason = profile["why"]
        if status == "possible_undercoverage":
            reason += " The current retrieved collection has limited coverage of this dimension; this is not proof that the wider literature has a gap."
        recs.append({
            "recommendation_id": key, "label": profile["label"], "description": profile["description"],
            "rationale": reason, "coverage_count": len(matched), "corpus_size": total,
            "coverage_fraction": round(coverage, 4), "coverage_status": status,
            "matched_concepts": sorted(aggregate_hits), "supporting_papers": matched[:12],
            "suggested_queries": [f'"{query.strip()}" {q}' for q in profile["queries"]],
            "evidence_basis": "deterministic corpus profiling of available title/abstract/methods/findings/full_text/keywords",
            "model_generated": False,
        })
    # Prioritise opportunities with fewer corpus papers, but retain a useful range
    # rather than claiming sparse coverage is intrinsically more important.
    recs.sort(key=lambda r: (r["coverage_count"], r["recommendation_id"]))
    for i, r in enumerate(recs[:max_recommendations], 1):
        r["display_order"] = i
    return {"query": query, "corpus_size": total, "recommendations": recs[:max_recommendations],
            "important_note": "Recommendations are optional research directions. Coverage is measured only within the retrieved corpus; possible undercoverage is not proof of a literature gap.",
            "does_not_modify_standard_results": True}


def build_recommendation_search_plan(query: str, recommendation: dict[str, Any]) -> list[dict[str, str]]:
    """Turn one selected suggestion into independent, provenance-tagged queries."""
    if not query.strip():
        raise ValueError("query must not be empty")
    key = recommendation.get("recommendation_id")
    if key not in PROFILES:
        raise ValueError("Unknown recommendation_id")
    plan = []
    for i, q in enumerate(recommendation.get("suggested_queries", []), 1):
        plan.append({"query": q, "dimension": key, "dimension_label": recommendation.get("label", key),
                     "query_type": "user_selected_recommendation", "recommendation_id": key,
                     "branch_id": f"{key}:{i}"})
    return plan


def rerank_recommendation_branch(papers: list[dict[str, Any]], recommendation: dict[str, Any], top_k: int = 100) -> list[dict[str, Any]]:
    """Rerank a branch while keeping strict relevance tiers ahead of dimension fit."""
    key = recommendation.get("recommendation_id")
    profile = PROFILES.get(key)
    if not profile:
        raise ValueError("Unknown recommendation_id")
    rows = []
    for p in papers:
        text = _record_text(p)
        hits = _hits(text, profile["concepts"])
        row = dict(p)
        row["recommendation_dimension"] = key
        row["recommendation_concept_hits"] = hits
        row["recommendation_fit_score"] = round(100 * len(hits) / max(1, len(profile["concepts"])), 2)
        rows.append(row)
    rows.sort(key=lambda p: (int(p.get("rank_tier", 9)), -float(p.get("recommendation_fit_score", 0)), -float(p.get("relevance_score", 0))))
    for i, row in enumerate(rows[:top_k], 1):
        row["recommendation_branch_rank"] = i
    return rows[:top_k]
