"""Paired real-corpus retrieval ablation across 100 research topics.

Retrieves each topic's candidate pool once, then evaluates every ranking variant
against the identical documents. No relevance labels are invented: a blinded
pooled judgement sheet is exported for independent human annotation.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import platform
import statistics
import sys
import re
import socket
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sycophancy_search.engine import run_search, _candidate_search_text, identity
from sycophancy_search.ranker import score_papers
from sycophancy_search.universal_intelligence import diversify_rank
from sycophancy_search.secure_egress import configured_public_egress_proxy, SecureEgressError

TOPIC_FILE = ROOT / "benchmark/topic_suite/topic_suite_100_v1.csv"
PROVIDERS = ["OpenAlex", "Crossref", "Semantic Scholar"]
EMBEDDING_SPECS = {
    "minilm": {
        "model": "sentence-transformers/all-MiniLM-L6-v2",
        "query_prefix": "",
        "document_prefix": "",
    },
    "bge_base": {
        "model": "BAAI/bge-base-en-v1.5",
        "query_prefix": "Represent this sentence for searching relevant passages: ",
        "document_prefix": "",
    },
    "e5_base": {
        "model": "intfloat/e5-base-v2",
        "query_prefix": "query: ",
        "document_prefix": "passage: ",
    },
}
RERANKER_SPECS = {
    "ms_marco": "cross-encoder/ms-marco-MiniLM-L-6-v2",
    "bge_reranker": "BAAI/bge-reranker-base",
}


def read_topics(limit: int, offset: int = 0) -> list[dict[str, str]]:
    with TOPIC_FILE.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) != 100:
        raise ValueError(f"Expected 100 frozen topics, found {len(rows)}")
    if len({row["topic_id"] for row in rows}) != 100:
        raise ValueError("Topic IDs are not unique")
    if offset < 0 or limit < 1 or offset + limit > len(rows):
        raise ValueError("Topic offset/limit must select a range inside the frozen 100-topic suite")
    return rows[offset:offset + limit]


def proxy_reachable(proxy_url: str, attempts: int = 3, wait_seconds: float = 10.0,
                    timeout: float = 5.0) -> bool:
    """TCP check that the egress proxy still accepts connections.

    Run 48880445895 lost the proxy host mid-run; every later topic then spent
    ~326 s in provider timeouts that were logged as provider errors. Checking
    the proxy first lets the run stop with an explicit PROXY_UNREACHABLE status
    instead of mislabelling an infrastructure outage as provider failure.
    """
    parts = urlsplit(proxy_url)
    if not parts.hostname:
        return False
    port = parts.port or (443 if parts.scheme == "https" else 80)
    for attempt in range(attempts):
        try:
            with socket.create_connection((parts.hostname, port), timeout=timeout):
                return True
        except OSError:
            if attempt + 1 < attempts:
                time.sleep(wait_seconds)
    return False


def cached_revision(model_name: str) -> str | None:
    """Commit hash of the locally cached Hugging Face snapshot, if any.

    Sentence-Transformers does not reliably expose _commit_hash, which left
    every revision as null. The hub cache records the resolved commit in
    refs/main, so record that for reproducibility.
    """
    try:
        from huggingface_hub import constants
        ref = Path(constants.HF_HUB_CACHE) / ("models--" + model_name.replace("/", "--")) / "refs" / "main"
        value = ref.read_text(encoding="utf-8").strip()
        return value if re.fullmatch(r"[0-9a-f]{40}", value) else None
    except Exception:
        return None


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value
                for key, value in row.items()
            })


def stable_blind_id(topic_id: str, paper: dict[str, Any]) -> str:
    return hashlib.sha256(
        f"{topic_id}|{identity(paper)}".encode("utf-8")
    ).hexdigest()[:20]


def load_models() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Load each public model exactly once; failures are explicit, never silent fallbacks."""
    import torch
    from sentence_transformers import SentenceTransformer, CrossEncoder

    torch.set_num_threads(max(1, min(4, os.cpu_count() or 1)))
    embeddings, rerankers, status = {}, {}, {"embeddings": {}, "rerankers": {}}
    for key, spec in EMBEDDING_SPECS.items():
        started = time.perf_counter()
        try:
            model = SentenceTransformer(spec["model"], device="cpu")
            embeddings[key] = model
            config = getattr(getattr(model, "_first_module", lambda: None)(), "auto_model", None)
            config = getattr(config, "config", None)
            status["embeddings"][key] = {
                "model": spec["model"], "status": "loaded",
                "revision": getattr(config, "_commit_hash", None) or cached_revision(spec["model"]),
                "load_seconds": round(time.perf_counter() - started, 2),
            }
        except Exception as exc:
            status["embeddings"][key] = {
                "model": spec["model"], "status": "failed",
                "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                "load_seconds": round(time.perf_counter() - started, 2),
            }
    for key, model_name in RERANKER_SPECS.items():
        started = time.perf_counter()
        try:
            model = CrossEncoder(model_name, max_length=512, device="cpu")
            rerankers[key] = model
            status["rerankers"][key] = {
                "model": model_name, "status": "loaded",
                "revision": (getattr(getattr(getattr(model, "model", None), "config", None), "_commit_hash", None)
                             or cached_revision(model_name)),
                "load_seconds": round(time.perf_counter() - started, 2),
            }
        except Exception as exc:
            status["rerankers"][key] = {
                "model": model_name, "status": "failed",
                "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                "load_seconds": round(time.perf_counter() - started, 2),
            }
    return embeddings, rerankers, status


def embed_scores(model: Any, spec: dict[str, str], query: str,
                 papers: list[dict[str, Any]]) -> list[float]:
    import numpy as np
    if not papers:
        return []

    query_text = spec["query_prefix"] + query
    document_texts = [
        spec["document_prefix"] + _candidate_search_text(paper)
        for paper in papers
    ]
    query_vector = model.encode(
        [query_text], normalize_embeddings=True, convert_to_numpy=True,
        show_progress_bar=False,
    )[0]
    document_vectors = model.encode(
        document_texts, normalize_embeddings=True, convert_to_numpy=True,
        batch_size=64, show_progress_bar=False,
    )
    return np.asarray(document_vectors @ query_vector, dtype=float).tolist()


def rerank_scores(model: Any, query: str, papers: list[dict[str, Any]],
                  shortlist: list[int]) -> list[float]:
    import numpy as np

    scores = [0.0] * len(papers)
    if not shortlist:
        return scores
    pairs = [(query, _candidate_search_text(papers[index])[:4000]) for index in shortlist]
    values = np.asarray(model.predict(
        pairs, batch_size=32, show_progress_bar=False
    ), dtype=float).reshape(-1)
    # Sentence-Transformers may return probabilities or raw logits depending on
    # model/configuration. Do not apply sigmoid twice to probabilities.
    if values.size and (float(values.min()) < 0.0 or float(values.max()) > 1.0):
        values = 1.0 / (1.0 + np.exp(-np.clip(values, -20.0, 20.0)))
    for index, value in zip(shortlist, values):
        scores[index] = float(value)
    return scores


def ranked_variant(papers: list[dict[str, Any]], query: str,
                   semantic: list[float] | None = None,
                   rerank: list[float] | None = None,
                   top_k: int = 50) -> list[dict[str, Any]]:
    scored = score_papers(
        papers, query,
        semantic_scores=semantic if semantic is not None else [0.0] * len(papers),
        rerank_scores=rerank if rerank is not None else [0.0] * len(papers),
    )
    # Keep the product's non-negotiable relevance-tier ordering.
    scored.sort(key=lambda row: (
        int(row.get("rank_tier", 3)),
        -float(row.get("relevance_score", 0.0) or 0.0),
        -int(row.get("cited_by_count") or 0),
    ))
    return diversify_rank(scored, top_k=top_k)


def top10_jaccard(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> float:
    left = {identity(row) for row in a[:10]}
    right = {identity(row) for row in b[:10]}
    return len(left & right) / max(1, len(left | right))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--topic-offset", type=int, default=0,
                        help="0-based start in the frozen suite, for sharded runs")
    parser.add_argument("--per-provider", type=int, default=100)
    parser.add_argument("--out", type=Path, default=ROOT / "benchmark/large_scale_v1/real_corpus_ablation")
    parser.add_argument("--providers", nargs="+", default=PROVIDERS)
    parser.add_argument("--pool-per-system", type=int, default=20)
    parser.add_argument("--top-k", type=int, default=50)
    args = parser.parse_args()
    if not 1 <= args.limit <= 100:
        raise SystemExit("--limit must be between 1 and 100")
    if not 0 <= args.topic_offset <= 100 - args.limit:
        raise SystemExit("--topic-offset + --limit must stay within the 100-topic suite")
    if args.per_provider < 10 or args.pool_per_system < 5:
        raise SystemExit("Use at least 10 records/provider and 5 pooled records/system")

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = args.out / run_id
    out.mkdir(parents=True, exist_ok=True)
    started_all = time.perf_counter()
    topics = read_topics(args.limit, args.topic_offset)
    try:
        # Fail before model downloads or 300 futile provider calls if the operator
        # has not configured the repository's required public egress proxy.
        egress_proxy_url = configured_public_egress_proxy()
    except SecureEgressError as exc:
        report = {
            "experiment": "paired_real_corpus_retrieval_ablation_v1",
            "run_id": run_id,
            "status": "BLOCKED_EGRESS_CONFIGURATION",
            "topic_count": len(topics),
        "topic_offset": args.topic_offset,
        "topic_ids": [topic["topic_id"] for topic in topics],
            "topics_with_candidates": 0,
            "provider_errors_total": 0,
            "egress_preflight": {"configured": False, "reason": str(exc)},
            "required_environment_secret": "SYCO_PUBLIC_EGRESS_PROXY",
            "message": "Configure an approved public egress proxy as a GitHub Actions secret, then rerun. The benchmark does not bypass the application's outbound network guard.",
            "runtime_seconds": round(time.perf_counter() - started_all, 2),
        }
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2), flush=True)
        raise SystemExit(2)

    embeddings, rerankers, model_status = load_models()

    system_names = ["bm25_strict"]
    system_names.extend(f"{key}_dense" for key in embeddings)
    for embedding_key in embeddings:
        for reranker_key in rerankers:
            system_names.append(f"{embedding_key}_plus_{reranker_key}")

    rankings: list[dict[str, Any]] = []
    blind_candidates: dict[tuple[str, str], dict[str, Any]] = {}
    topic_manifest: list[dict[str, Any]] = []
    system_latencies: dict[str, list[float]] = defaultdict(list)
    system_top10_overlap: dict[str, list[float]] = defaultdict(list)
    topics_with_candidates = 0
    raw_candidate_total = 0
    unique_candidate_total = 0
    provider_error_total = 0
    proxy_unreachable_topic: str | None = None
    topics_attempted = 0

    for topic_index, topic in enumerate(topics, 1):
        query = topic["query"]
        if egress_proxy_url and not proxy_reachable(egress_proxy_url):
            proxy_unreachable_topic = topic["topic_id"]
            print(f"Egress proxy stopped accepting connections before {proxy_unreachable_topic}; "
                  "stopping (status PROXY_UNREACHABLE). Remaining topics were not attempted.", flush=True)
            break
        topics_attempted += 1
        topic_started = time.perf_counter()
        print(f"[{topic_index}/{len(topics)}] {topic['topic_id']} {query}", flush=True)
        retrieval = run_search(
            query=query,
            iterations=1,
            per_provider=args.per_provider,
            use_citations=False,
            providers=args.providers,
            output_dir=None,
            max_queries_per_iteration=1,
            use_embeddings=False,
            use_reranker=False,
            use_llm_verifier=False,
            verify_records=False,
            exact_query_only=True,
            use_research_dimensions=False,
            top_k=args.top_k,
        )
        papers = retrieval.get("papers", [])
        raw_candidate_total += int(retrieval.get("retrieval_counts", {}).get("provider_records_before_merge", 0))
        unique_candidate_total += len(papers)
        provider_error_total += len(retrieval.get("errors", []))
        if papers:
            topics_with_candidates += 1

        variant_results: dict[str, list[dict[str, Any]]] = {}
        variant_elapsed: dict[str, float] = {}

        t0 = time.perf_counter()
        variant_results["bm25_strict"] = ranked_variant(papers, query, top_k=args.top_k)
        variant_elapsed["bm25_strict"] = time.perf_counter() - t0

        for embedding_key, model in embeddings.items():
            spec = EMBEDDING_SPECS[embedding_key]
            t0 = time.perf_counter()
            semantic = embed_scores(model, spec, query, papers)
            dense_ranked = ranked_variant(papers, query, semantic=semantic, top_k=args.top_k)
            variant_name = f"{embedding_key}_dense"
            variant_results[variant_name] = dense_ranked
            variant_elapsed[variant_name] = time.perf_counter() - t0

            first_pass = score_papers(papers, query, semantic_scores=semantic)
            shortlist = sorted(
                range(len(first_pass)),
                key=lambda index: float(first_pass[index].get("relevance_score", 0.0) or 0.0),
                reverse=True,
            )[:min(30, len(first_pass))]

            for reranker_key, reranker_model in rerankers.items():
                t0 = time.perf_counter()
                cross = rerank_scores(reranker_model, query, papers, shortlist)
                combined_name = f"{embedding_key}_plus_{reranker_key}"
                variant_results[combined_name] = ranked_variant(
                    papers, query, semantic=semantic, rerank=cross, top_k=args.top_k
                )
                variant_elapsed[combined_name] = time.perf_counter() - t0

        baseline = variant_results["bm25_strict"]
        for system_name, ordered in variant_results.items():
            system_latencies[system_name].append(variant_elapsed.get(system_name, 0.0))
            if system_name != "bm25_strict":
                system_top10_overlap[system_name].append(top10_jaccard(baseline, ordered))
            for rank, paper in enumerate(ordered[:args.top_k], 1):
                paper_id = identity(paper)
                blind_id = stable_blind_id(topic["topic_id"], paper)
                rankings.append({
                    "topic_id": topic["topic_id"], "topic": query,
                    "system": system_name, "rank": rank,
                    "paper_id": paper_id, "blind_paper_id": blind_id,
                    "title": paper.get("title", ""), "doi": paper.get("doi", ""),
                    "year": paper.get("year", ""), "venue": paper.get("venue", ""),
                    "relevance_tier": paper.get("rank_tier", ""),
                    "relevance_score": paper.get("relevance_score", ""),
                    "bm25_score": paper.get("bm25_score", ""),
                    "semantic_score": paper.get("semantic_score", ""),
                    "reranker_score": paper.get("reranker_score", ""),
                    "source": paper.get("source", ""),
                    "sources": paper.get("sources", []),
                    "verification_status": paper.get("verification_status", ""),
                })
            # Pool the top N from every system. The blind sheet hides all system
            # identities, ranks and model scores from annotators.
            for paper in ordered[:args.pool_per_system]:
                key = (topic["topic_id"], identity(paper))
                if key not in blind_candidates:
                    blind_candidates[key] = {
                        "topic_id": topic["topic_id"],
                        "topic": query,
                        "blind_paper_id": stable_blind_id(topic["topic_id"], paper),
                        "title": paper.get("title", ""),
                        "doi": paper.get("doi", ""),
                        "year": paper.get("year", ""),
                        "venue": paper.get("venue", ""),
                        "abstract": paper.get("abstract", ""),
                        # Two independent reviewers, then a third person
                        # adjudicates disagreements. Labels: 0 irrelevant,
                        # 1 adjacent, 2 directly relevant. Counter-evidence:
                        # yes/no. Scored by score_large_corpus_adjudication.py.
                        "reviewer_a_label_0_1_2": "",
                        "reviewer_a_counterevidence_yes_no": "",
                        "reviewer_b_label_0_1_2": "",
                        "reviewer_b_counterevidence_yes_no": "",
                        "adjudicated_label_0_1_2": "",
                        "adjudicated_counterevidence_yes_no": "",
                        "reviewer_notes": "",
                    }

        provider_summary = retrieval.get("provider_summary", [])
        candidate_pool_hash = hashlib.sha256("\\n".join(sorted(identity(paper) for paper in papers)).encode("utf-8")).hexdigest()
        topic_manifest.append({
            "topic_id": topic["topic_id"], "query": query,
            "domain": topic.get("domain", ""),
            "status": "retrieved" if papers else ("provider_error" if retrieval.get("errors") else "empty"),
            "candidate_count": len(papers),
            "candidate_identity_unique": len({identity(paper) for paper in papers}) == len(papers),
            "candidate_pool_sha256": candidate_pool_hash,
            "provider_records_before_merge": retrieval.get("retrieval_counts", {}).get("provider_records_before_merge", 0),
            "provider_errors": retrieval.get("errors", []),
            "provider_error_count": len(retrieval.get("errors", [])),
            "provider_summary": provider_summary,
            "capability_status": retrieval.get("capability_status", {}),
            "variant_names": list(variant_results),
            "elapsed_seconds": round(time.perf_counter() - topic_started, 3),
        })
        write_csv(out / "topic_manifest.csv", topic_manifest)

    write_csv(out / "rankings.csv", rankings)
    # Order by the opaque blind id within each topic so row order cannot reveal
    # which system surfaced a record (insertion order would list BM25 first).
    write_csv(out / "blind_adjudication_pool.csv", sorted(
        blind_candidates.values(), key=lambda row: (row["topic_id"], row["blind_paper_id"])))

    system_summary = {}
    for system_name in system_names:
        latencies = system_latencies.get(system_name, [])
        overlaps = system_top10_overlap.get(system_name, [])
        system_summary[system_name] = {
            "topics_ranked": len(latencies),
            "mean_ranking_latency_seconds": round(statistics.mean(latencies), 3) if latencies else None,
            "median_ranking_latency_seconds": round(statistics.median(latencies), 3) if latencies else None,
            "mean_top10_jaccard_vs_bm25": round(statistics.mean(overlaps), 4) if overlaps else 1.0,
            "note": "Unsupervised rank movement only; not a relevance-quality metric.",
        }

    report = {
        "experiment": "paired_real_corpus_retrieval_ablation_v1",
        "run_id": run_id,
        "status": (
            "PROXY_UNREACHABLE"
            if proxy_unreachable_topic
            else "AWAITING_BLIND_HUMAN_ADJUDICATION"
            if topics_with_candidates >= math.ceil(0.80 * len(topics))
            else "INSUFFICIENT_PROVIDER_COVERAGE"
            if topics_with_candidates > 0
            else "PROVIDER_ACCESS_FAILED"
            if provider_error_total
            else "NO_PROVIDER_CANDIDATES"
        ),
        "topic_count": len(topics),
        "topic_offset": args.topic_offset,
        "topic_ids": [topic["topic_id"] for topic in topics],
        "topics_with_candidates": topics_with_candidates,
        "topics_attempted": topics_attempted,
        "proxy_unreachable_before_topic": proxy_unreachable_topic,
        "provider_errors_total": provider_error_total,
        "egress_preflight": {"configured": True, "proxy_value_exposed": False},
        "providers": args.providers,
        "network_policy": "Provider traffic uses the existing allowlisted egress guard and requires SYCO_PUBLIC_EGRESS_PROXY; no direct-network bypass is permitted.",
        "embedding_models_requested": {key: spec["model"] for key, spec in EMBEDDING_SPECS.items()},
        "reranker_models_requested": RERANKER_SPECS,
        "per_provider_requested": args.per_provider,
        "raw_provider_candidate_records": raw_candidate_total,
        "unique_topic_candidate_records": unique_candidate_total,
        "blind_pooled_candidate_count": len(blind_candidates),
        "ranking_rows": len(rankings),
        "pool_per_system": args.pool_per_system,
        "top_k": args.top_k,
        "models": model_status,
        "systems": system_summary,
        "runtime_seconds": round(time.perf_counter() - started_all, 2),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "retrieval_design": {
            "frozen_topic_suite_sha256": hashlib.sha256(TOPIC_FILE.read_bytes()).hexdigest(),
            "same_candidate_pool_for_all_rankers": True,
            "candidate_pool": "One exact-query retrieval per topic, shared by every ranking variant.",
            "retrieval": "OpenAlex + Crossref + Semantic Scholar; citation expansion and query expansion disabled for paired comparison.",
            "ranking_variants": system_names,
            "strict_tier_order": "direct, then adjacent, then irrelevant; model scores cannot promote across tiers.",
            "human_labels": "None generated. Blind pooled sheet requires independent annotation.",
        },
        "interpretation_limits": [
            "This is a live metadata/abstract retrieval benchmark, not full-text evidence validation.",
            "No P@K, Recall@K, nDCG or model superiority claim is emitted until blinded human labels are complete.",
            "Unjudged records are not treated as irrelevant.",
            "Pooled recall is limited to the judged candidate pool, not global literature recall.",
            "Provider outages, rate limits and incomplete topic coverage remain explicit in the manifest.",
            "Embedding and reranker scores are ranking signals, not calibrated probabilities or evidence-verdicts.",
        ],
        "artifacts": {
            "rankings": "rankings.csv",
            "blind_adjudication_pool": "blind_adjudication_pool.csv",
            "topic_manifest": "topic_manifest.csv",
        },
    }
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)
    if report["status"] != "AWAITING_BLIND_HUMAN_ADJUDICATION":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
