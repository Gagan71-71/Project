"""Choose and test Formidable's model-first ranking on expert labels.

Order of work, fixed in advance:

1. Choose signal weights and label floors on SciFact **train** claims only.
2. Score the choice once on SciFact dev claims and on TREC-COVID, next to the
   previous word-group ranking, with paired bootstrap 95% intervals.

Two views are scored. "shortlist" reranks the 100 best keyword matches, the same
setting as earlier reports. "collected" lets the meaning model read every
candidate first, which is what the app does with the papers it has collected.
"""
from __future__ import annotations

import math
import time
from collections import Counter
from typing import Any, Callable, Sequence

from sycophancy_search.ranker import fuse_signals, model_first_scores, rerank_strength, score_papers, GENERIC_BM25_FLOOR
from sycophancy_search.text import tokenize
from sycophancy_search.universal_intelligence import diversify_rank

STEP = 0.1
TIE_MARGIN = 0.002      # settings this close to the best count as tied; the most even one wins
SHORTLIST = 100
MAX_TOKENS = 256
EMBEDDERS = {
    "minilm": ("sentence-transformers/all-MiniLM-L6-v2", ""),
    "bge_small": ("BAAI/bge-small-en-v1.5", "Represent this sentence for searching relevant passages: "),
}


class CachedBM25:
    """Same formula as ranker.bm25_scores, with each paper split into words only once."""

    def __init__(self, papers: Sequence[dict[str, Any]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = [Counter(tokenize(f"{p['title']} {p['abstract']}")) for p in papers]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.avgdl = (sum(self.lengths) / max(len(self.docs), 1)) or 1.0
        self.df = Counter(term for d in self.docs for term in d)
        self.postings: dict[str, list[int]] = {}
        for i, d in enumerate(self.docs):
            for term in d:
                self.postings.setdefault(term, []).append(i)

    def scores(self, query: str) -> list[float]:
        n, out = len(self.docs), [0.0] * len(self.docs)
        for term in set(tokenize(query)):
            df = self.df.get(term, 0)
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            for i in self.postings.get(term, ()):
                f = self.docs[i][term]
                out[i] += idf * (f * (self.k1 + 1)) / (f + self.k1 * (1 - self.b + self.b * self.lengths[i] / self.avgdl))
        return out


def weight_grid(names: Sequence[str], step: float = STEP) -> list[dict[str, float]]:
    """Every split of weight 1 across the named signals in steps of ``step``."""
    units = round(1 / step)
    if len(names) == 1:
        return [{names[0]: 1.0}]
    grid = []

    def fill(prefix: list[int], left: int) -> None:
        if len(prefix) == len(names) - 1:
            grid.append({n: round(u * step, 6) for n, u in zip(names, prefix + [left])})
            return
        for u in range(left + 1):
            fill(prefix + [u], left - u)

    fill([], units)
    return grid


def pick(results: list[tuple[dict[str, float], float]], margin: float = TIE_MARGIN) -> tuple[dict[str, float], float]:
    """Best setting; among near-ties the most evenly spread one, which is the least fitted."""
    best = max(score for _, score in results)
    tied = [(w, s) for w, s in results if s >= best - margin]
    return min(tied, key=lambda ws: (sum(v * v for v in ws[0].values()), -ws[1], sorted(ws[0].items())))


def quantile(values: Sequence[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, int(q * len(ordered))))]


class Reader:
    """One embedding model plus the shared reranker, with results kept per paper and per pair."""

    def __init__(self, key: str, embedder: Any, reranker: Any, pair_cache: dict[tuple[str, str], float]):
        self.key, self.model, self.reranker, self.pairs = key, embedder, reranker, pair_cache
        self.prefix = EMBEDDERS[key][1]
        self.vectors: dict[str, Any] = {}

    def semantic(self, query: str, papers: Sequence[dict[str, Any]]) -> list[float]:
        import numpy as np
        options = dict(normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
        missing = [p for p in papers if p["paper_id"] not in self.vectors]
        if missing:
            found = self.model.encode([f"{p['title']} {p['abstract']}".strip() for p in missing], batch_size=64, **options)
            self.vectors.update({p["paper_id"]: v for p, v in zip(missing, found)})
        q = self.model.encode([self.prefix + query], **options)[0]
        return [max(0.0, float(x)) for x in np.stack([self.vectors[p["paper_id"]] for p in papers]) @ q]

    def rerank(self, query: str, papers: Sequence[dict[str, Any]], scorer: Callable[..., list[float]]) -> list[float]:
        missing = [p for p in papers if (query, p["paper_id"]) not in self.pairs]
        if missing:
            for p, v in zip(missing, scorer(self.reranker, query, missing)):
                self.pairs[(query, p["paper_id"])] = v
        return [self.pairs[(query, p["paper_id"])] for p in papers]


def _top(scores: Sequence[float], papers: Sequence[dict[str, Any]], k: int) -> list[int]:
    return sorted(range(len(papers)), key=lambda i: (-scores[i], papers[i]["paper_id"]))[:k]


def _keyword_share(bm: Sequence[float]) -> list[float]:
    scale = max([GENERIC_BM25_FLOOR] + list(bm))
    return [x / scale for x in bm]


def product_order(query: str, papers: Sequence[dict[str, Any]], semantic: Sequence[float], rerank: Sequence[float],
                  *, top_k: int, settings: dict[str, Any] | None, model_first: bool) -> list[str]:
    """The app's own final ordering: score, label, sort, then the variety pass."""
    rows = score_papers(list(papers), query, semantic_scores=list(semantic), rerank_scores=list(rerank),
                        model_first=model_first, fusion_settings=settings)
    rows.sort(key=lambda r: (r["rank_tier"], -r["relevance_score"], -int(r.get("cited_by_count") or 0)))
    return [r["paper_id"] for r in diversify_rank(rows, top_k=top_k)]


def choose_settings(reader: Reader, papers: Sequence[dict[str, Any]], bm25: CachedBM25,
                    train: Sequence[dict[str, Any]], ndcg: Callable[..., float], scorer: Callable[..., list[float]],
                    ) -> dict[str, Any]:
    """Weights and label floors from training claims. Never sees dev claims or TREC-COVID."""
    queries = []
    for claim in train:
        bm = bm25.scores(claim["claim"])
        queries.append({"claim": claim["claim"], "qrels": {str(d): 1 for d in claim["evidence"]}, "bm": bm,
                        "k": _keyword_share(bm), "s": reader.semantic(claim["claim"], papers)})

    def mean_ndcg(rankings: list[list[str]]) -> float:
        return sum(ndcg(r, q["qrels"], 10) for r, q in zip(rankings, queries)) / len(queries)

    def light_order(q: dict[str, Any], w: dict[str, float], k: int) -> list[int]:
        return _top([fuse_signals(a, b, 0.0, w) for a, b in zip(q["k"], q["s"])], papers, k)

    light_results = [(w, mean_ndcg([[papers[i]["paper_id"] for i in light_order(q, w, 10)] for q in queries]))
                     for w in weight_grid(("keyword", "semantic"))]
    light, light_score = pick(light_results)
    light_floor_values = []
    for q in queries:
        q["short"] = light_order(q, light, SHORTLIST)
        subset = [papers[i] for i in q["short"]]
        q["ids"] = [p["paper_id"] for p in subset]
        q["r"] = [rerank_strength(x) for x in reader.rerank(q["claim"], subset, scorer)]
        light_floor_values += [fuse_signals(q["k"][i], q["s"][i], 0.0, light) for i in q["short"]
                               if papers[i]["paper_id"] in q["qrels"]]

    def full_scores(q: dict[str, Any], w: dict[str, float]) -> list[float]:
        return [fuse_signals(q["k"][i], q["s"][i], r, w) for i, r in zip(q["short"], q["r"])]

    def full_order(q: dict[str, Any], w: dict[str, float]) -> list[str]:
        scores = full_scores(q, w)
        return [q["ids"][j] for j in sorted(range(len(scores)), key=lambda j: (-scores[j], q["ids"][j]))[:10]]

    full_results = [(w, mean_ndcg([full_order(q, w) for q in queries])) for w in weight_grid(("keyword", "semantic", "rerank"))]
    full, full_score = pick(full_results)
    relevant, other = [], []
    for q in queries:
        for pid, score in zip(q["ids"], full_scores(q, full)):
            (relevant if pid in q["qrels"] else other).append(score)
    # Floors: "adjacent" keeps 98% of the papers experts cited, "direct" keeps 75%.
    floors = {"direct": round(quantile(relevant, 0.25), 1), "adjacent": round(quantile(relevant, 0.02), 1)}
    light_floors = {"direct": round(quantile(light_floor_values, 0.25), 1),
                    "adjacent": round(quantile(light_floor_values, 0.02), 1)}
    return {
        "settings": {"model_weights": full, "semantic_weights": light, "model_floors": floors, "semantic_floors": light_floors},
        "train_claims": len(train),
        "train_ndcg@10": round(full_score, 4),
        "train_ndcg@10_without_reranker": round(light_score, 4),
        "train_top_settings": [{"weights": w, "ndcg@10": round(s, 4)} for w, s in sorted(full_results, key=lambda x: -x[1])[:8]],
        "train_label_shares": {"expert_cited_direct": round(sum(x >= floors["direct"] for x in relevant) / len(relevant), 4),
                               "expert_cited_adjacent_or_better": round(sum(x >= floors["adjacent"] for x in relevant) / len(relevant), 4),
                               "other_direct": round(sum(x >= floors["direct"] for x in other) / len(other), 4),
                               "other_adjacent_or_better": round(sum(x >= floors["adjacent"] for x in other) / len(other), 4)},
    }


def rank_query(reader: Reader, query: str, papers: Sequence[dict[str, Any]], bm: Sequence[float],
               settings: dict[str, Any], *, top_k: int, scorer: Callable[..., list[float]]) -> dict[str, list[str]]:
    """Old and new product orderings for one question, in both views."""
    key, out = reader.key, {}
    semantic = reader.semantic(query, papers)
    by_words = _top(bm, papers, SHORTLIST)
    first = model_first_scores(bm, semantic, [0.0] * len(papers), semantic_weights=settings["semantic_weights"])
    by_both = _top([s for s, _ in first], papers, SHORTLIST) if first else by_words
    for view, chosen in (("shortlist", by_words), ("collected", by_both)):
        subset = [papers[i] for i in chosen]
        sem = [semantic[i] for i in chosen]
        rr = reader.rerank(query, subset, scorer)
        out[f"new_{key}_{view}"] = product_order(query, subset, sem, rr, top_k=top_k, settings=settings, model_first=True)
        if key == "minilm" and view == "shortlist":
            out["previous_shortlist"] = product_order(query, subset, sem, rr, top_k=top_k, settings=None, model_first=False)
            zeros = [0.0] * len(subset)
            out["previous_models_off"] = product_order(query, subset, zeros, zeros, top_k=top_k, settings=None, model_first=False)
    return out


def budget_left(started: float, budget_seconds: float) -> bool:
    return time.perf_counter() - started < budget_seconds
