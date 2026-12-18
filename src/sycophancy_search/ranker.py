"""Corpus-aware ranking for AI-sycophancy discovery.

BM25 is computed against the complete candidate set (not one document at a time).
Optional semantic and cross-encoder models are lazy-loaded and never required for
offline operation.
"""
from __future__ import annotations
import math
import re
from functools import lru_cache
from collections import Counter
from .text import tokenize, normalize, phrases_in, domain_signals, CORE_TERMS, STRONG_AI_TERMS
from .strict_screen import screen_paper
from .causal_propositions import causal_claim_alignment_score

def _paper_text(p):
    # Validated propositions are a first-class searchable representation while
    # original abstract/full text remain in the lexical corpus.
    propositions = p.get("causal_propositions") or []
    proposition_text = " ".join(
        str(item.get("normalized_text") or item.get("proposition") or "")
        for item in propositions if isinstance(item, dict)
    )
    return " ".join(str(x or "") for x in (
        p.get("title"), p.get("abstract"), " ".join(p.get("keywords") or []),
        p.get("full_text"), proposition_text
    ))

def bm25_scores(query, papers, k1=1.5, b=0.75):
    """Return BM25 scores using corpus document frequency and mean document length."""
    q = tokenize(query)
    docs = [tokenize(_paper_text(p)) for p in papers]
    n = len(docs)
    if not n:
        return []
    avgdl = sum(map(len, docs)) / max(n, 1) or 1.0
    df = Counter(term for doc in docs for term in set(doc))
    out = []
    for doc in docs:
        tf = Counter(doc); dl = len(doc); score = 0.0
        for term in set(q):
            f = tf.get(term, 0)
            if f:
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                score += idf * (f * (k1 + 1)) / (f + k1 * (1 - b + b * dl / avgdl))
        out.append(score)
    return out

def _year(p):
    try: return int(p.get("year") or 0)
    except (ValueError, TypeError): return 0

def _citation_context(p, current_year=2026):
    """Expose citation velocity as context only; it must not affect relevance."""
    try:
        citations = max(0, int(float(p.get("cited_by_count") or 0)))
    except (ValueError, TypeError):
        citations = 0
    age = max(1, current_year - _year(p)) if _year(p) else 8
    velocity = math.log1p(citations / age)
    venue = str(p.get("venue") or "").strip() if p.get("venue") is not None and str(p.get("venue")) != "nan" else ""
    return {
        "citation_velocity_context": round(min(5.0, velocity * 1.2), 4),
        "venue_metadata_present": bool(venue),
    }


@lru_cache(maxsize=4)
def _load_semantic_model(model_name):
    """Cache one sentence-transformer per configured model for the process lifetime."""
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(model_name)


@lru_cache(maxsize=4)
def _load_cross_encoder_model(model_name):
    """Cache one cross-encoder per configured model for the process lifetime."""
    from sentence_transformers import CrossEncoder
    return CrossEncoder(model_name)

# Generic (non-sycophancy) scoring constants, tuned on SciFact train claims only
# and checked on the held-out SciFact dev claims and TREC-COVID
# (docs/EXPERT_LABELLED_VALIDATION.md). A query-word title match used to be
# worth 8 points up to 25, which outweighed keyword strength across the abstract.
GENERIC_BM25_FLOOR = 10.0
GENERIC_TITLE_WEIGHT = 4.0
GENERIC_TITLE_CAP = 12.0

# Model-first ranking for generic topics. When a local model has read the papers,
# one combined score decides both the order and the relevance label, so a paper
# that says the same thing in other words is not locked into the bottom group by
# a word count. Word overlap still counts through the keyword weight. Weights and
# label floors are chosen on SciFact *train* claims only, by
# benchmark/ranking_upgrade_validation.py; see docs/MODEL_FIRST_RANKING.md.
# Chosen on 505 SciFact train claims, MiniLM + ms-marco (CI run 50168392360).
MODEL_FUSION_WEIGHTS = {"keyword": 0.1, "semantic": 0.4, "rerank": 0.5}
SEMANTIC_FUSION_WEIGHTS = {"keyword": 0.2, "semantic": 0.8}
MODEL_FUSION_FLOORS = {"direct": 61.6, "adjacent": 39.5}
SEMANTIC_FUSION_FLOORS = {"direct": 62.4, "adjacent": 40.1}
SHIPPED_FUSION_SETTINGS = {"model_weights": MODEL_FUSION_WEIGHTS, "semantic_weights": SEMANTIC_FUSION_WEIGHTS,
                           "model_floors": MODEL_FUSION_FLOORS, "semantic_floors": SEMANTIC_FUSION_FLOORS}
_RERANK_LOGIT_SPAN = 11.0


def rerank_strength(probability):
    """Reranker probability on an even 0-1 scale; 0 also means "not read by the reranker".

    The probability is a logistic squeeze that puts most papers within a hair of 0
    or 1, which throws away the differences between them. Undo it, then scale.
    """
    p = float(probability)
    if p <= 0.0:
        return 0.0
    if p >= 1.0:
        return 1.0
    logit = math.log(p / (1.0 - p))
    return max(0.0, min(1.0, (logit + _RERANK_LOGIT_SPAN) / (2.0 * _RERANK_LOGIT_SPAN)))


def fuse_signals(keyword, semantic, rerank, weights):
    """Weighted mean (0-100) of signals that are each on a 0-1 scale."""
    total = sum(weights.values()) or 1.0
    return 100.0 * (weights.get("keyword", 0.0) * keyword + weights.get("semantic", 0.0) * semantic
                    + weights.get("rerank", 0.0) * rerank) / total


def _band(score, floors):
    return "direct" if score >= floors["direct"] else "adjacent" if score >= floors["adjacent"] else "irrelevant"


def model_first_scores(bm, semantic_scores, rerank_scores, *, model_weights=None, semantic_weights=None,
                       model_floors=None, semantic_floors=None):
    """(score, band) per paper, or None when no model produced a signal.

    A paper outside the reranker's shortlist is labelled from the other signals, at
    most "adjacent", and never placed above a paper of that label the reranker read.
    """
    has_semantic = any(float(x) > 0 for x in semantic_scores)
    has_rerank = any(float(x) > 0 for x in rerank_scores)
    if not (has_semantic or has_rerank):
        return None
    full = dict(model_weights or MODEL_FUSION_WEIGHTS)
    light = dict(semantic_weights or SEMANTIC_FUSION_WEIGHTS)
    if not has_semantic:
        full.pop("semantic", None)
        light.pop("semantic", None)
    full_floors = model_floors or MODEL_FUSION_FLOORS
    light_floors = semantic_floors or SEMANTIC_FUSION_FLOORS
    scale = max([GENERIC_BM25_FLOOR] + [float(x) for x in bm])
    out = []
    for keyword, semantic, rerank in zip(bm, semantic_scores, rerank_scores):
        k, s = float(keyword) / scale, max(0.0, min(1.0, float(semantic)))
        if float(rerank) > 0:
            score = fuse_signals(k, s, rerank_strength(rerank), full)
            out.append((score, _band(score, full_floors)))
            continue
        score = fuse_signals(k, s, 0.0, light)
        band = _band(score, light_floors)
        if has_rerank:
            if band == "irrelevant":
                score = min(score, full_floors["adjacent"] - 0.01)
            else:
                band, score = "adjacent", min(score, full_floors["adjacent"])
        out.append((score, band))
    return out


def score_papers(papers, query, semantic_scores=None, rerank_scores=None, *, model_first=True,
                 fusion_settings=None):
    """Score and label papers. ``model_first=False`` keeps the word-group ordering for comparison."""
    bm = bm25_scores(query, papers)
    # Generic topics compare keyword strength within the candidate set instead of
    # capping it: the old cap (bm25 * 3, max 30) made every strong keyword match
    # tie, so weaker signals decided the order among the best matches. The floor
    # keeps a lone weak match from getting full keyword credit.
    generic_bm_scale = max([GENERIC_BM25_FLOOR] + [float(x) for x in bm])
    if semantic_scores is None:
        semantic_scores = [0.0] * len(papers)
    if rerank_scores is None:
        rerank_scores = [0.0] * len(papers)
    fused = None
    if model_first and "sycoph" not in str(query or "").lower():
        fused = model_first_scores(bm, semantic_scores, rerank_scores, **(fusion_settings or {}))
    scored = []
    for i, original in enumerate(papers):
        p = dict(original)
        title, abstract = p.get("title", "") or "", p.get("abstract", "") or ""
        full = _paper_text(p)
        norm = normalize(full)
        ai_count, off_count, ai_terms, off_terms = domain_signals(full)
        exact_syc = bool(re.search(r"sycophan", normalize(title + " " + abstract)))
        strong_ai = bool(set(ai_terms) & STRONG_AI_TERMS) or any(
            x in norm for x in ("large language model", "language model", "artificial intelligence")
        )
        core_count = sum(1 for t in CORE_TERMS if t in set(tokenize(full, False)))
        phrase_hits = phrases_in(full)
        title_tokens = set(tokenize(title))
        query_tokens = set(tokenize(query))
        title_match = len(title_tokens & query_tokens)
        lexical = min(30.0, bm[i] * 3.0)
        semantic = max(0.0, min(15.0, float(semantic_scores[i]) * 15.0))
        rerank = max(0.0, min(20.0, float(rerank_scores[i]) * 20.0))
        score = lexical + min(12, title_match * 2.0) + (20 if exact_syc else 0)
        score += min(12, ai_count * 1.5) + min(8, core_count * 0.8)
        score += min(5, len(phrase_hits)) + semantic + rerank
        # Directional causal relevance is a separate signal. It only activates
        # when structured propositions have passed ingestion validation.
        causal_alignment = causal_claim_alignment_score(query, p.get("causal_propositions") or [])
        causal_component = 8.0 * causal_alignment["score"]
        score += causal_component
        if off_count and not strong_ai:
            score -= min(30, off_count * 6)
        score = max(0.0, min(100.0, score))
        if exact_syc and strong_ai:
            band = "direct"
        elif strong_ai and (core_count >= 2 or exact_syc or score >= 28):
            band = "adjacent"
        else:
            band = "low"
        reasons = []
        if exact_syc: reasons.append("sycophancy in title/abstract")
        if ai_terms: reasons.append("AI/model signals: " + ", ".join(ai_terms[:6]))
        if phrase_hits: reasons.append("phrase matches: " + ", ".join(phrase_hits[:4]))
        if semantic_scores[i]: reasons.append("semantic similarity signal")
        if rerank_scores[i]: reasons.append("cross-encoder relevance signal")
        if causal_alignment["status"] == "direction_aligned":
            reasons.append("validated causal proposition matches requested direction")
        elif causal_alignment["status"] == "reverse_direction_only":
            reasons.append("structured causal propositions describe reverse direction")
        elif causal_alignment["status"] == "mixed_directional_evidence":
            reasons.append("validated propositions include forward and reverse directions; no directional preference applied")
        if off_terms: reasons.append("off-domain signals: " + ", ".join(off_terms[:5]))
        strict = screen_paper(p, query)
        if "sycoph" in str(query).lower():
            # Domain-specific calibrated score for the primary benchmark topic.
            calibrated_score = 0.55 * score + 0.45 * strict["strict_relevance_score"]
        else:
            # Generic topics must not inherit sycophancy/AI-specific score boosts.
            generic_lexical = 30.0 * float(bm[i]) / generic_bm_scale
            generic_score = min(100.0, generic_lexical * 2.0
                                + min(GENERIC_TITLE_CAP, title_match * GENERIC_TITLE_WEIGHT)
                                + semantic + rerank + causal_component)
            calibrated_score = 0.65 * generic_score + 0.35 * strict["strict_relevance_score"]
        band = strict["strict_relevance_label"]
        ranking_basis = "word_groups"
        if fused is not None:
            calibrated_score = min(100.0, fused[i][0] + causal_component)
            band = fused[i][1]
            ranking_basis = "model_first"
            if band != strict["strict_relevance_label"]:
                reasons.append(f"relevance label set by the ranking models; word overlap alone says {strict['strict_relevance_label']}")
        citation_context = _citation_context(p)
        # A discovery dimension or citation count cannot promote a paper into
        # a stronger relevance class.
        rank_tier = {"direct": 0, "adjacent": 1, "irrelevant": 2}.get(band, 3)
        # Discovery relevance is separate from evidence completeness and study quality.
        # Missing full text must never be interpreted as a negative quality signal.
        access_level = "FULL_TEXT_SUPPLIED" if bool(str(p.get("full_text") or "").strip()) else ("ABSTRACT_AVAILABLE" if abstract.strip() else "METADATA_ONLY")
        p.update(access_level=access_level,
                 discovery_assessment_basis=("FULL_TEXT_PRESENT" if access_level == "FULL_TEXT_SUPPLIED" else "ABSTRACT_ONLY" if access_level == "ABSTRACT_AVAILABLE" else "METADATA_ONLY"),
                 discovery_assessment_confidence=("MORE_TEXT_AVAILABLE_STILL_REQUIRES_REVIEW" if access_level == "FULL_TEXT_SUPPLIED" else "LIMITED_ABSTRACT_BASIS" if access_level == "ABSTRACT_AVAILABLE" else "LOW_INFORMATION_METADATA_ONLY"),
                 evidence_completeness_status=("FULL_TEXT_CONTENT_PRESENT" if access_level == "FULL_TEXT_SUPPLIED" else "ABSTRACT_ONLY" if access_level == "ABSTRACT_AVAILABLE" else "METADATA_ONLY"),
                 methodological_assessment_status="NOT_ASSESSED" if access_level != "FULL_TEXT_SUPPLIED" else "REQUIRES_METHODS_RESULTS_AND_LIMITATIONS_REVIEW",
                 relevance_score=round(calibrated_score, 2), relevance_band=band,
                 citation_velocity_context=citation_context["citation_velocity_context"],
                 venue_metadata_present=citation_context["venue_metadata_present"],
                 rank_tier=rank_tier, ranking_basis=ranking_basis,
                 strict_relevance_score=strict["strict_relevance_score"],
                 strict_relevance_label=strict["strict_relevance_label"],
                 screen_method=strict.get("screen_method", "strict_rules_v1"),
                 screen_confidence=strict["screen_confidence"],
                 screen_evidence=strict["screen_evidence"], has_abstract=strict["has_abstract"],
                 bm25_score=round(bm[i], 4), semantic_score=round(float(semantic_scores[i]), 4),
                 reranker_score=round(float(rerank_scores[i]), 4),
                 causal_alignment_score=round(causal_component, 4),
                 causal_alignment_status=causal_alignment["status"],
                 causal_alignment_claim_ids=causal_alignment["matched_claim_ids"],
                 reverse_direction_claim_ids=causal_alignment["reverse_claim_ids"],
                 explanation="; ".join(reasons) or "limited lexical/domain evidence",
                 content_words=" ".join(dict.fromkeys(tokenize(title + " " + abstract)))[:500],
                 ai_signals=";".join(ai_terms), off_topic_signals=";".join(off_terms))
        scored.append(p)
    return scored

def score_paper(paper, query, expansion_terms=None):
    q = query + (" " + " ".join(expansion_terms) if expansion_terms else "")
    return score_papers([paper], q)[0]


def score_research_items(items, query, semantic_scores=None, rerank_scores=None):
    """Rank normalized cross-facet items through the existing ranking pipeline.

    The legacy scholarly scorer remains the single implementation; this adapter
    preserves facet/type/provenance fields and does not claim calibrated parity
    across facets until a cross-facet judged benchmark is available.
    """
    from .unified_research_item import ranking_records
    return score_papers(ranking_records(items), query,
                        semantic_scores=semantic_scores, rerank_scores=rerank_scores)
