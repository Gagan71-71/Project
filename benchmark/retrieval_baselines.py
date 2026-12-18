"""Standard retrieval baselines against Formidable, on the same queries, corpus and labels.

Runs public, free baselines next to Formidable's own ranking on the two retrieval tasks
of the expert-labelled validation, with the same data, the same relevance labels and
the same metrics, so every number in one report is directly comparable:

* SciFact: retrieve the expert-cited abstracts for each of the 188 dev claims that carry
  evidence, from the full 5,183-abstract corpus.
* TREC-COVID: rank each of the 50 topics' NIST-judged pool (judged-pool reranking, as in
  the expert-labelled validation; not comparable to full-corpus leaderboards).

Baselines (independent of Formidable's code):

* ``bm25`` - Okapi BM25 (k1=1.2, b=0.75; lowercase alphanumeric tokens, English stopwords,
  no stemming).
* ``bm25_rm3`` - BM25 with RM3-style pseudo-relevance feedback (10 feedback documents,
  10 expansion terms, original query weight 0.5).
* ``dense_minilm`` / ``dense_e5_small`` / ``dense_bge_small`` / ``dense_specter2_base`` -
  bi-encoders over the whole candidate set. SPECTER2 is the base model with CLS pooling
  and without the proximity adapter, so it is not the full SPECTER2 system.
* ``hybrid_bm25_bge_rrf`` - reciprocal-rank fusion (k=60) of ``bm25`` and ``dense_bge_small``.
* ``bm25_plus_ms_marco`` - ``bm25`` top 100 reranked by the ms-marco MiniLM cross-encoder
  (the standard BEIR reranking setup).

Formidable systems come from ``expert_labelled_validation.rank_systems`` unchanged.

Every system is compared with Formidable's best product system and with ``bm25`` by a
paired bootstrap 95% confidence interval over queries (seed 20261216). Model revisions
are recorded as resolved at run time; they are not pinned. Commercial tools are listed
as not comparable: no score is reported for any system this script did not run.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _expert():
    name = "expert_labelled_validation"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "benchmark" / "expert_labelled_validation.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


EV = _expert()
SCHEMA = "retrieval-baselines/1"
SEED = EV.SEED
PRODUCT_BEST = "formidable_product_minilm_plus_ms_marco"
PRODUCT_FALLBACK = "formidable_product_bm25_strict"
RRF_K = 60

# Published context only: different query sets or settings, never compared statistically.
PUBLISHED = {
    "scifact": [{"system": "BM25 (Elasticsearch), BEIR", "ndcg@10": 0.665,
                 "source": "Thakur et al. (2021), BEIR, NeurIPS Datasets and Benchmarks",
                 "status": "published, not comparable: BEIR scores all 300 dev claims; this run scores the 188 with "
                           "expert evidence"}],
    "trec_covid": [{"system": "BM25 (Elasticsearch), BEIR", "ndcg@10": 0.656,
                    "source": "Thakur et al. (2021), BEIR, NeurIPS Datasets and Benchmarks",
                    "status": "published, not comparable: full-corpus search over 171k papers; this run reranks "
                              "each topic's judged pool"}],
}
COMPETITORS = [
    {"system": name, "status": "not comparable",
     "reason": "no public API or published score on these exact queries and labels that can be used at zero cost "
               "without scraping; no number is reported"}
    for name in ("Elicit", "Consensus", "scite", "Semantic Scholar search", "Google Scholar")
]

STOPWORDS = frozenset(
    "a an and are as at be but by for from has have if in into is it its no not of on or such that the their then "
    "there these they this to was were will with what which who whom how does do did".split())
_TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall((text or "").lower()) if t not in STOPWORDS]


class BM25:
    """Okapi BM25 over a fixed candidate set, with optional weighted query terms."""

    def __init__(self, docs: Sequence[tuple[str, str]], *, k1: float = 1.2, b: float = 0.75):
        self.ids = [d for d, _ in docs]
        self.tf = [Counter(tokenize(text)) for _, text in docs]
        self.lengths = [sum(c.values()) for c in self.tf]
        self.avg = (sum(self.lengths) / len(self.lengths)) if self.lengths else 0.0
        df: Counter[str] = Counter()
        for c in self.tf:
            df.update(c.keys())
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.k1, self.b = k1, b

    def scores(self, weights: dict[str, float]) -> list[float]:
        out = []
        for tf, length in zip(self.tf, self.lengths):
            norm = self.k1 * (1 - self.b + self.b * length / self.avg) if self.avg else self.k1
            s = 0.0
            for term, w in weights.items():
                f = tf.get(term)
                if f:
                    s += w * self.idf.get(term, 0.0) * f * (self.k1 + 1) / (f + norm)
            out.append(s)
        return out

    def rank(self, weights: dict[str, float]) -> list[str]:
        return order_by(self.ids, self.scores(weights))

    def rank_query(self, query: str) -> list[str]:
        return self.rank(dict(Counter(tokenize(query))))

    def rm3(self, query: str, *, fb_docs: int = 10, fb_terms: int = 10, original_weight: float = 0.5) -> list[str]:
        q = Counter(tokenize(query))
        base = self.scores(dict(q))
        top = sorted(range(len(base)), key=lambda i: (-base[i], self.ids[i]))[:fb_docs]
        top = [i for i in top if base[i] > 0]
        if not top:
            return order_by(self.ids, base)
        total = sum(base[i] for i in top)
        relevance: Counter[str] = Counter()
        for i in top:
            length = self.lengths[i] or 1
            for term, f in self.tf[i].items():
                relevance[term] += (f / length) * (base[i] / total)
        expansion = dict(sorted(relevance.items(), key=lambda kv: (-kv[1], kv[0]))[:fb_terms])
        q_total = sum(q.values())
        e_total = sum(expansion.values()) or 1.0
        weights: Counter[str] = Counter()
        for term, f in q.items():
            weights[term] += original_weight * f / q_total
        for term, w in expansion.items():
            weights[term] += (1 - original_weight) * w / e_total
        return self.rank(dict(weights))


def order_by(ids: Sequence[str], scores: Sequence[float]) -> list[str]:
    return [ids[i] for i in sorted(range(len(ids)), key=lambda i: (-scores[i], ids[i]))]


def rrf(*rankings: Sequence[str], k: int = RRF_K) -> list[str]:
    fused: Counter[str] = Counter()
    for ranking in rankings:
        for position, doc in enumerate(ranking, start=1):
            fused[doc] += 1.0 / (k + position)
    return [d for d, _ in sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))]


# --------------------------------------------------------------------------- encoders

ENCODERS = {
    # key: (model id, query prefix, document prefix, pooling)
    "minilm": ("sentence-transformers/all-MiniLM-L6-v2", "", "", "default"),
    "e5_small": ("intfloat/e5-small-v2", "query: ", "passage: ", "default"),
    "bge_small": ("BAAI/bge-small-en-v1.5", "Represent this sentence for searching relevant passages: ", "",
                  "default"),
    "specter2_base": ("allenai/specter2_base", "", "", "cls"),
}
CROSS_ENCODER = "cross-encoder/ms-marco-MiniLM-L-6-v2"
MAX_SEQ_LENGTH = 256


def _revision(model_id: str) -> str | None:
    try:
        from huggingface_hub import model_info
        return model_info(model_id).sha
    except Exception:  # recorded as unknown, never guessed
        return None


class Encoders:
    """Loads public models lazily; a model that fails to load skips its systems, never scores zero."""

    def __init__(self, wanted: Sequence[str]):
        self.wanted = list(wanted)
        self.status: dict[str, Any] = {}
        self._models: dict[str, Any] = {}

    def _record(self, key: str, model_id: str, loader: Callable[[], Any]) -> Any:
        if key in self._models:
            return self._models[key]
        started = time.perf_counter()
        try:
            model = loader()
            self.status[key] = {"model": model_id, "status": "loaded", "revision": _revision(model_id),
                                "seconds": round(time.perf_counter() - started, 1)}
        except Exception as exc:
            model = None
            self.status[key] = {"model": model_id, "status": "failed",
                                "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        self._models[key] = model
        return model

    def bi_encoder(self, key: str) -> Any:
        model_id, _, _, pooling = ENCODERS[key]

        def load():
            from sentence_transformers import SentenceTransformer, models
            if pooling == "cls":
                word = models.Transformer(model_id, max_seq_length=MAX_SEQ_LENGTH)
                pool = models.Pooling(word.get_word_embedding_dimension(), pooling_mode="cls")
                return SentenceTransformer(modules=[word, pool], device="cpu")
            model = SentenceTransformer(model_id, device="cpu")
            model.max_seq_length = MAX_SEQ_LENGTH
            return model
        return self._record(key, model_id, load)

    def cross_encoder(self) -> Any:
        def load():
            from sentence_transformers import CrossEncoder
            return CrossEncoder(CROSS_ENCODER, max_length=512, device="cpu")
        return self._record("ms_marco", CROSS_ENCODER, load)


def doc_text(key: str, paper: dict[str, Any], sep: str = " ") -> str:
    if key == "specter2_base":
        sep = " [SEP] "
    return f"{paper['title']}{sep}{paper['abstract']}".strip()


class DenseIndex:
    """Normalised document vectors, computed once per model and reused across queries."""

    def __init__(self, key: str, model: Any):
        self.key, self.model = key, model
        self.vectors: dict[str, Any] = {}
        self.seconds = 0.0

    def encode_docs(self, papers: Sequence[dict[str, Any]]) -> None:
        missing = [p for p in papers if p["paper_id"] not in self.vectors]
        if not missing:
            return
        started = time.perf_counter()
        prefix = ENCODERS[self.key][2]
        vectors = self.model.encode([prefix + doc_text(self.key, p) for p in missing], batch_size=64,
                                    normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
        for p, v in zip(missing, vectors):
            self.vectors[p["paper_id"]] = v
        self.seconds += time.perf_counter() - started

    def rank(self, query: str, papers: Sequence[dict[str, Any]]) -> list[str]:
        import numpy as np
        self.encode_docs(papers)
        q = self.model.encode([ENCODERS[self.key][1] + query], normalize_embeddings=True, convert_to_numpy=True,
                              show_progress_bar=False)[0]
        ids = [p["paper_id"] for p in papers]
        matrix = np.stack([self.vectors[i] for i in ids])
        return order_by(ids, (matrix @ q).tolist())


# --------------------------------------------------------------------------- scoring

def baseline_rankings(query: str, papers: Sequence[dict[str, Any]], bm25: BM25,
                      dense: dict[str, DenseIndex], cross: Any) -> dict[str, list[str]]:
    by_id = {p["paper_id"]: p for p in papers}
    out = {"bm25": bm25.rank_query(query), "bm25_rm3": bm25.rm3(query)}
    for key, index in dense.items():
        out[f"dense_{key}"] = index.rank(query, papers)
    if "dense_bge_small" in out:
        out["hybrid_bm25_bge_rrf"] = rrf(out["bm25"], out["dense_bge_small"])
    if cross is not None:
        head = out["bm25"][:100]
        scores = EV.cross_encoder_scores(cross, query, [by_id[i] for i in head])
        out["bm25_plus_ms_marco"] = order_by(head, scores) + out["bm25"][100:]
    return out


def summarise(per_query: dict[str, dict[str, dict[str, float]]], metrics: Sequence[str]) -> dict[str, Any]:
    systems = sorted({s for row in per_query.values() for s in row})
    queries = sorted(per_query)
    out: dict[str, Any] = {}
    for system in systems:
        rows = [per_query[q][system] for q in queries if system in per_query[q]]
        entry: dict[str, Any] = {"queries": len(rows), **{m: EV.mean_metric(rows, m) for m in metrics}}
        for reference in (PRODUCT_BEST, PRODUCT_FALLBACK, "bm25"):
            if system == reference or not all(system in per_query[q] and reference in per_query[q]
                                              for q in queries):
                continue
            entry[f"ndcg@10_vs_{reference}"] = EV.paired_bootstrap_ci(
                [per_query[q][system]["ndcg@10"] for q in queries],
                [per_query[q][reference]["ndcg@10"] for q in queries])
        out[system] = entry
    return out


def score_task(queries: Sequence[tuple[str, str, dict[str, int]]], papers_for: Callable[[str], list[dict[str, Any]]],
               encoders: Encoders, *, product_top_k: int, metric_fns: dict[str, Callable]) -> dict[str, Any]:
    """queries: (query id, text, qrels). papers_for(query id) returns that query's candidates."""
    dense = {key: DenseIndex(key, m) for key in encoders.wanted
             if (m := encoders.bi_encoder(key)) is not None}
    cross = encoders.cross_encoder()
    formidable_models = EV.OptionalModels(True)
    formidable_cache: dict[str, Any] = {}
    bm25_cache: dict[int, BM25] = {}
    per_query: dict[str, dict[str, dict[str, float]]] = {}
    seconds: Counter[str] = Counter()
    for qid, text, qrels in queries:
        papers = papers_for(qid)
        key = id(papers)
        if key not in bm25_cache:
            bm25_cache.clear()
            bm25_cache[key] = BM25([(p["paper_id"], f"{p['title']} {p['abstract']}") for p in papers])
        started = time.perf_counter()
        ranked = baseline_rankings(text, papers, bm25_cache[key], dense, cross)
        seconds["baselines"] += time.perf_counter() - started
        started = time.perf_counter()
        ranked.update(EV.rank_systems(text, papers, shortlist_size=100, top_k=product_top_k,
                                      models=formidable_models, embed_cache=formidable_cache))
        seconds["formidable"] += time.perf_counter() - started
        per_query[qid] = {system: {m: fn(order, qrels) for m, fn in metric_fns.items()}
                          for system, order in ranked.items()}
    return {"systems": summarise(per_query, list(metric_fns)),
            "formidable_models": formidable_models.status,
            "encode_seconds": {k: round(v.seconds, 1) for k, v in dense.items()},
            "runtime_seconds": {k: round(v, 1) for k, v in seconds.items()}}


METRICS = {
    "ndcg@10": lambda r, q: EV.ndcg_at_k(r, q, 10),
    "p@10": lambda r, q: EV.precision_at_k(r, q, 10),
    "recall@10": lambda r, q: EV.recall_at_k(r, q, 10),
    "mrr@10": lambda r, q: EV.reciprocal_rank_at_k(r, q, 10),
    "recall@100": lambda r, q: EV.recall_at_k(r, q, 100),
}


def run_scifact(cache_dir: Path, encoders: Encoders, limit: int | None) -> tuple[dict[str, Any], dict[str, Any]]:
    data, meta = EV.fetch(EV.SOURCES["scifact"], cache_dir)
    corpus, claims = EV.parse_scifact(data)
    papers = [{"paper_id": d["doc_id"], "title": d["title"], "abstract": " ".join(d["sentences"])}
              for d in corpus.values()]
    labelled = [c for c in claims if c.get("evidence")][: limit or None]
    queries = [(str(c["id"]), c["claim"], {str(d): 1 for d in c["evidence"]}) for c in labelled]
    block = score_task(queries, lambda _q: papers, encoders, product_top_k=10, metric_fns=METRICS)
    block.update({"task": "retrieve the expert-cited abstracts for each claim from the full 5,183-abstract corpus",
                  "queries": len(queries),
                  "note": ("Formidable product systems rerank the top 100 of Formidable's BM25 and return 10, so "
                           "their recall@100 equals their recall@10; compare them at @10."),
                  "published_reference": PUBLISHED["scifact"]})
    return block, {"scifact": meta}


def run_trec_covid(cache_dir: Path, encoders: Encoders, limit: int | None) -> tuple[dict[str, Any], dict[str, Any]]:
    beir, beir_meta = EV.fetch(EV.SOURCES["trec_covid_beir"], cache_dir)
    raw, qrels_meta = EV.fetch(EV.SOURCES["trec_covid_qrels"], cache_dir)
    corpus, topics = EV.parse_beir_trec_covid(beir)
    qrels = EV.parse_trec_qrels(raw)
    ordered = sorted(topics, key=lambda t: int(t) if t.isdigit() else t)[: limit or None]
    pools: dict[str, list[dict[str, Any]]] = {}
    queries = []
    for topic in ordered:
        present = {d: g for d, g in qrels.get(topic, {}).items() if d in corpus}
        pools[topic] = [{"paper_id": d, "title": corpus[d]["title"], "abstract": corpus[d]["abstract"]}
                        for d in sorted(present)]
        queries.append((topic, topics[topic], present))
    block = score_task(queries, lambda t: pools[t], encoders, product_top_k=100, metric_fns=METRICS)
    block.update({"task": "rank each topic's NIST-judged pool of CORD-19 papers",
                  "setting": "judged-pool reranking, as in the expert-labelled validation; easier than full-corpus "
                             "search and not comparable to full-corpus leaderboards",
                  "topics": len(queries),
                  "published_reference": PUBLISHED["trec_covid"]})
    return block, {"trec_covid_beir": beir_meta, "trec_covid_qrels": qrels_meta}


def markdown(report: dict[str, Any]) -> str:
    lines = ["## Retrieval baselines (same queries, corpus and labels)", ""]
    for name, block in report["datasets"].items():
        if "error" in block:
            lines += [f"### {name}", "", f"Not scored: {block['error']}", ""]
            continue
        systems = block["systems"]
        product = PRODUCT_BEST if PRODUCT_BEST in systems else PRODUCT_FALLBACK
        lines += [f"### {name}", "",
                  f"Differences are paired-bootstrap 95% intervals of nDCG@10 against `{product}` and `bm25`.", "",
                  "| System | nDCG@10 | P@10 | R@10 | MRR@10 | R@100 | vs Formidable product | vs bm25 |",
                  "|---|---|---|---|---|---|---|---|"]

        def fmt(ci: dict[str, float] | None) -> str:
            return f"{ci['mean_difference']:+.4f} [{ci['ci_low']:+.4f}, {ci['ci_high']:+.4f}]" if ci else ""
        for system, s in sorted(systems.items(), key=lambda kv: -kv[1]["ndcg@10"]):
            lines.append(f"| {system} | {s['ndcg@10']:.4f} | {s['p@10']:.4f} | {s['recall@10']:.4f} | "
                         f"{s['mrr@10']:.4f} | {s['recall@100']:.4f} | {fmt(s.get(f'ndcg@10_vs_{product}'))} | "
                         f"{fmt(s.get('ndcg@10_vs_bm25'))} |")
        for ref in block.get("published_reference", []):
            lines.append(f"\nPublished context ({ref['status']}): {ref['system']} nDCG@10 {ref['ndcg@10']}.")
        lines.append("")
    lines.append("Commercial tools (" + ", ".join(c["system"] for c in report["competitors"])
                 + "): not comparable, no score reported.")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--datasets", default="scifact,trec_covid")
    parser.add_argument("--encoders", default=",".join(ENCODERS), help="subset of " + ", ".join(ENCODERS))
    parser.add_argument("--cache-dir", type=Path, default=ROOT / ".cache" / "expert_datasets")
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "retrieval_baselines")
    parser.add_argument("--limit", type=int, default=None, help="smoke-test limit on queries per dataset")
    args = parser.parse_args(argv)
    wanted = [e.strip() for e in args.encoders.split(",") if e.strip()]
    unknown = sorted(set(wanted) - set(ENCODERS))
    if unknown:
        parser.error(f"unknown encoders: {', '.join(unknown)}")
    encoders = Encoders(wanted)
    report: dict[str, Any] = {"schema": SCHEMA, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                              "git_commit": EV._git_commit(), "seed": SEED, "limit": args.limit,
                              "max_seq_length": MAX_SEQ_LENGTH, "sources": {}, "datasets": {},
                              "competitors": COMPETITORS}
    runners = {"scifact": run_scifact, "trec_covid": run_trec_covid}
    status = 0
    for name in [d.strip() for d in args.datasets.split(",") if d.strip()]:
        try:
            block, sources = runners[name](args.cache_dir, encoders, args.limit)
            report["datasets"][name] = block
            report["sources"].update(sources)
        except EV.DataIntegrityError as exc:
            report["datasets"][name] = {"error": f"data integrity: {exc}"}
            status = 2
        except OSError as exc:
            report["datasets"][name] = {"error": f"download failed: {type(exc).__name__}: {str(exc)[:200]}"}
    report["models"] = encoders.status
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True))
    summary = markdown(report)
    (args.out / "summary.md").write_text(summary)
    print(summary)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
