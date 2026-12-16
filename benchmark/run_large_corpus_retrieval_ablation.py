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
from sycophancy_search.model_diagnostics import sanitize_text

TOPIC_FILE = ROOT / "benchmark/topic_suite/topic_suite_100_v1.csv"
PROVIDERS = ["OpenAlex", "Crossref", "Semantic Scholar", "arXiv", "Europe PMC"]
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


# Frozen, pre-registered suites and their exact sizes. Only these may be run.
# research_acceptance_pilot_v1 holds the five biomedical cohort queries of
# docs/RESEARCH_ACCEPTANCE_BENCHMARK_25.md, verbatim and in protocol order.
PILOT_TOPIC_FILE = ROOT / "benchmark/topic_suite/research_acceptance_pilot_v1.csv"
FROZEN_TOPIC_SUITES = {TOPIC_FILE.name: 100, PILOT_TOPIC_FILE.name: 5}


def read_topics(limit: int, offset: int = 0, topic_file: Path = TOPIC_FILE) -> list[dict[str, str]]:
    topic_file = Path(topic_file)
    expected = FROZEN_TOPIC_SUITES.get(topic_file.name)
    if expected is None or topic_file.resolve().parent != TOPIC_FILE.resolve().parent:
        raise ValueError(f"Not a frozen topic suite: {topic_file.name}")
    with topic_file.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) != expected:
        raise ValueError(f"Expected {expected} frozen topics, found {len(rows)}")
    if len({row["topic_id"] for row in rows}) != expected:
        raise ValueError("Topic IDs are not unique")
    if offset < 0 or limit < 1 or offset + limit > len(rows):
        raise ValueError(f"Topic offset/limit must select a range inside the frozen {expected}-topic suite")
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
    """Load each public model exactly once; failures are explicit, never silent fallbacks.

    A missing torch/sentence-transformers install marks every requested model
    as failed (each dependent ranking system is then invalid) instead of
    aborting the run or silently scoring with zeros. Error text is sanitised so
    reports never carry home directories, cache paths or tokens.
    """
    embeddings, rerankers, status = {}, {}, {"embeddings": {}, "rerankers": {}}
    try:
        import torch
        from sentence_transformers import SentenceTransformer, CrossEncoder
        torch.set_num_threads(max(1, min(4, os.cpu_count() or 1)))
    except Exception as exc:
        error = model_error(exc)
        for key, spec in EMBEDDING_SPECS.items():
            status["embeddings"][key] = {"model": spec["model"], "status": "failed",
                                         "stage": "import", "error": error, "load_seconds": 0.0}
        for key, model_name in RERANKER_SPECS.items():
            status["rerankers"][key] = {"model": model_name, "status": "failed",
                                        "stage": "import", "error": error, "load_seconds": 0.0}
        return embeddings, rerankers, status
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
                "model": spec["model"], "status": "failed", "stage": "load",
                "error": model_error(exc),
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
                "model": model_name, "status": "failed", "stage": "load",
                "error": model_error(exc),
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
    # zip() would silently leave a partial shortlist unscored; fail instead.
    if values.size != len(shortlist):
        raise ValueError(f"reranker model returned {values.size} scores for {len(shortlist)} pairs")
    if not np.all(np.isfinite(values)):
        raise ValueError("reranker model returned NaN or infinite scores")
    # Sentence-Transformers may return probabilities or raw logits depending on
    # model/configuration. Do not apply sigmoid twice to probabilities.
    if values.size and (float(values.min()) < 0.0 or float(values.max()) > 1.0):
        values = 1.0 / (1.0 + np.exp(-np.clip(values, -20.0, 20.0)))
    for index, value in zip(shortlist, values):
        scores[index] = float(value)
    return scores


def model_error(exc: BaseException) -> str:
    """Exception type plus a short, path/secret-free message."""
    return f"{type(exc).__name__}: {sanitize_text(exc, 200)}"


def requested_system_names() -> list[str]:
    """Every ranking system the frozen design asks for, loaded or not."""
    names = ["bm25_strict"]
    names.extend(f"{key}_dense" for key in EMBEDDING_SPECS)
    names.extend(f"{e}_plus_{r}" for e in EMBEDDING_SPECS for r in RERANKER_SPECS)
    return names


def systems_using(embedding_key: str | None = None, reranker_key: str | None = None) -> list[str]:
    """Systems whose scores depend on the given embedding and/or reranker model."""
    out = []
    for e in EMBEDDING_SPECS:
        if embedding_key is not None and e != embedding_key:
            continue
        if reranker_key is None:
            out.append(f"{e}_dense")
        for r in RERANKER_SPECS:
            if reranker_key is not None and r != reranker_key:
                continue
            out.append(f"{e}_plus_{r}")
    return out


def invalid_systems_from_model_status(model_status: dict[str, Any]) -> dict[str, list[str]]:
    """Fail closed: any system whose model did not load is invalid for the run."""
    invalid: dict[str, list[str]] = defaultdict(list)
    for key in EMBEDDING_SPECS:
        entry = model_status.get("embeddings", {}).get(key) or {"status": "missing"}
        if entry.get("status") != "loaded":
            reason = f"embedding model {key} {entry.get('status', 'missing')}: {entry.get('error', 'not loaded')}"
            for name in systems_using(embedding_key=key):
                invalid[name].append(reason)
    for key in RERANKER_SPECS:
        entry = model_status.get("rerankers", {}).get(key) or {"status": "missing"}
        if entry.get("status") != "loaded":
            reason = f"reranker model {key} {entry.get('status', 'missing')}: {entry.get('error', 'not loaded')}"
            for name in systems_using(reranker_key=key):
                invalid[name].append(reason)
    return dict(invalid)


def _validated_scores(values: Any, expected: int, label: str) -> list[float]:
    scores = [float(v) for v in list(values)]
    if len(scores) != expected:
        raise ValueError(f"{label} returned {len(scores)} scores for {expected} candidates")
    if not all(math.isfinite(v) for v in scores):
        raise ValueError(f"{label} returned NaN or infinite scores")
    return scores


def checked_embed_scores(model: Any, spec: dict[str, str], query: str,
                         papers: list[dict[str, Any]]) -> tuple[list[float] | None, str | None]:
    """Embedding scores, or (None, reason) when inference fails or is malformed."""
    try:
        return _validated_scores(embed_scores(model, spec, query, papers), len(papers), "embedding model"), None
    except Exception as exc:
        return None, model_error(exc)


def checked_rerank_scores(model: Any, query: str, papers: list[dict[str, Any]],
                          shortlist: list[int]) -> tuple[list[float] | None, str | None]:
    """Reranker scores, or (None, reason) on failure, short output or non-finite values."""
    try:
        return _validated_scores(rerank_scores(model, query, papers, shortlist), len(papers), "reranker"), None
    except Exception as exc:
        return None, model_error(exc)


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


CANDIDATES_FILE = "candidates.jsonl"
CANDIDATE_SCHEMA = "stored_topic_candidates_v1"



def candidate_record(topic: dict[str, str], retrieval: dict[str, Any], *, run_id: str,
                     suite_sha256: str, per_provider: int, providers: list[str]) -> dict[str, Any]:
    """One topic's provider results, exactly as every ranker will see them.

    The record is round-tripped through JSON, so a live run ranks the same
    bytes that a later rank-only run loads: fetch once, store, then rank.
    """
    record = {
        "schema": CANDIDATE_SCHEMA,
        "fetch_run_id": run_id,
        "topic_id": topic["topic_id"],
        "query": topic["query"],
        "topic_suite_sha256": suite_sha256,
        "per_provider": per_provider,
        "providers": list(providers),
        "papers": retrieval.get("papers", []),
        "errors": retrieval.get("errors", []),
        "retrieval_counts": retrieval.get("retrieval_counts", {}),
        "provider_summary": retrieval.get("provider_summary", []),
        "capability_status": retrieval.get("capability_status", {}),
    }
    return json.loads(json.dumps(record, default=str, sort_keys=True))


def load_stored_candidates(path: Path, topics: list[dict[str, str]],
                           suite_sha256: str) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Load stored candidates for exactly the selected topics, or refuse.

    Refuses a file from another topic suite, a record whose query differs from
    the frozen suite, conflicting duplicates, mixed retrieval settings and any
    selected topic that was never fetched, so a rank-only run cannot silently
    rank a different or partial candidate pool.
    """
    raw = path.read_bytes()
    records: dict[str, dict[str, Any]] = {}
    for number, line in enumerate(raw.decode("utf-8").splitlines(), 1):
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict) or record.get("schema") != CANDIDATE_SCHEMA:
            raise SystemExit(f"{path}:{number}: not a {CANDIDATE_SCHEMA} record")
        if record.get("topic_suite_sha256") != suite_sha256:
            raise SystemExit(f"{path}:{number}: candidates were fetched for a different topic suite")
        topic_id = str(record.get("topic_id", ""))
        if topic_id in records and records[topic_id] != record:
            raise SystemExit(f"{path}:{number}: conflicting stored candidates for {topic_id}")
        records[topic_id] = record
    settings = {(r.get("per_provider"), tuple(r.get("providers") or ())) for r in records.values()}
    if len(settings) > 1:
        raise SystemExit(f"{path}: stored candidates mix retrieval settings {sorted(settings)}")
    selected: dict[str, dict[str, Any]] = {}
    for topic in topics:
        record = records.get(topic["topic_id"])
        if record is None:
            raise SystemExit(f"{path}: no stored candidates for {topic['topic_id']}; fetch it first")
        if record.get("query") != topic["query"]:
            raise SystemExit(f"{path}: stored query for {topic['topic_id']} differs from the frozen suite")
        if not isinstance(record.get("papers"), list):
            raise SystemExit(f"{path}: stored papers for {topic['topic_id']} are not a list")
        selected[topic["topic_id"]] = record
    per_provider, providers = next(iter(settings)) if settings else (None, ())
    meta = {
        "file_sha256": hashlib.sha256(raw).hexdigest(),
        "fetch_run_ids": sorted({str(r.get("fetch_run_id")) for r in selected.values()}),
        "per_provider": per_provider,
        "providers": list(providers),
    }
    return selected, meta


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--topic-offset", type=int, default=0,
                        help="0-based start in the frozen suite, for sharded runs")
    parser.add_argument("--per-provider", type=int, default=100)
    parser.add_argument("--out", type=Path, default=ROOT / "benchmark/large_scale_v1/real_corpus_ablation")
    parser.add_argument("--providers", nargs="+", default=PROVIDERS)
    parser.add_argument("--topic-suite", type=Path, default=TOPIC_FILE,
                        help="Frozen topic-suite CSV (topic_suite_100_v1.csv or research_acceptance_pilot_v1.csv)")
    parser.add_argument("--pool-per-system", type=int, default=20)
    parser.add_argument("--top-k", type=int, default=50)
    parser.add_argument("--from-candidates", type=Path, default=None,
                        help="Rank stored candidates.jsonl from an earlier fetch; no provider traffic")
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
    topics = read_topics(args.limit, args.topic_offset, args.topic_suite)
    suite_sha256 = hashlib.sha256(Path(args.topic_suite).read_bytes()).hexdigest()
    stored: dict[str, dict[str, Any]] | None = None
    stored_meta: dict[str, Any] = {}
    if args.from_candidates is not None:
        stored, stored_meta = load_stored_candidates(args.from_candidates, topics, suite_sha256)
        # The stored fetch defines the retrieval settings of this ranking run.
        args.per_provider = int(stored_meta["per_provider"])
        args.providers = list(stored_meta["providers"])
        if args.per_provider < 10 or not args.providers:
            raise SystemExit("Stored candidates must come from a fetch of at least 10 records/provider")
    try:
        # Fail before model downloads or 300 futile provider calls if the operator
        # has not configured the repository's required public egress proxy.
        # A rank-only run makes no provider calls, so it needs no proxy.
        egress_proxy_url = None if stored is not None else configured_public_egress_proxy()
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

    requested_systems = requested_system_names()
    # Fail closed per system: a model that never loaded (or later fails during
    # inference) invalidates every system that depends on it. Such systems emit
    # no rankings and no comparison numbers; BM25 and other systems continue.
    invalid_systems: dict[str, list[str]] = defaultdict(list)
    for name, reasons in invalid_systems_from_model_status(model_status).items():
        invalid_systems[name].extend(reasons)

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
    pool_contributors: dict[tuple[str, str], set[str]] = defaultdict(set)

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
        if stored is not None:
            retrieval = stored[topic["topic_id"]]
        else:
            retrieval = candidate_record(topic, run_search(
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
            ), run_id=run_id, suite_sha256=suite_sha256, per_provider=args.per_provider,
                providers=args.providers)
            # Stored as soon as it is fetched, so a later ranking failure or a
            # lost proxy never costs the provider calls already made.
            with (out / CANDIDATES_FILE).open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(retrieval, sort_keys=True) + "\n")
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

        topic_system_failures: dict[str, str] = {}

        def fail_systems(names: list[str], reason: str) -> None:
            for name in names:
                if name in requested_systems:
                    topic_system_failures.setdefault(name, reason)
                    invalid_systems[name].append(f"{topic['topic_id']}: {reason}")
                    variant_results.pop(name, None)

        for embedding_key, model in embeddings.items():
            if f"{embedding_key}_dense" in invalid_systems and all(
                    name in invalid_systems for name in systems_using(embedding_key=embedding_key)):
                continue
            spec = EMBEDDING_SPECS[embedding_key]
            t0 = time.perf_counter()
            semantic, failure = checked_embed_scores(model, spec, query, papers)
            if semantic is None:
                fail_systems(systems_using(embedding_key=embedding_key),
                             f"embedding inference failed ({embedding_key}): {failure}")
                continue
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
                combined_name = f"{embedding_key}_plus_{reranker_key}"
                if combined_name in invalid_systems:
                    continue
                t0 = time.perf_counter()
                cross, failure = checked_rerank_scores(reranker_model, query, papers, shortlist)
                if cross is None:
                    fail_systems(systems_using(reranker_key=reranker_key),
                                 f"reranker inference failed ({reranker_key}): {failure}")
                    continue
                variant_results[combined_name] = ranked_variant(
                    papers, query, semantic=semantic, rerank=cross, top_k=args.top_k
                )
                variant_elapsed[combined_name] = time.perf_counter() - t0

        for name in list(variant_results):
            if name in invalid_systems:
                variant_results.pop(name)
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
                pool_contributors[key].add(system_name)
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
            "system_failures": topic_system_failures,
            "elapsed_seconds": round(time.perf_counter() - topic_started, 3),
        })
        write_csv(out / "topic_manifest.csv", topic_manifest)

    # A system that failed on any topic is invalid for the whole paired run:
    # drop its rows so no downstream scorer can compare it on a partial pool.
    rankings = [row for row in rankings if row["system"] not in invalid_systems]
    blind_candidates = {key: row for key, row in blind_candidates.items()
                        if any(name not in invalid_systems for name in pool_contributors.get(key, {"bm25_strict"}))}
    system_names = [name for name in requested_systems if name not in invalid_systems]
    write_csv(out / "rankings.csv", rankings)
    # Order by the opaque blind id within each topic so row order cannot reveal
    # which system surfaced a record (insertion order would list BM25 first).
    write_csv(out / "blind_adjudication_pool.csv", sorted(
        blind_candidates.values(), key=lambda row: (row["topic_id"], row["blind_paper_id"])))

    system_summary = {}
    for system_name in requested_systems:
        if system_name in invalid_systems:
            system_summary[system_name] = {
                "valid": False,
                "status": "INVALID_MODEL_UNAVAILABLE",
                "topics_ranked": 0,
                "mean_ranking_latency_seconds": None,
                "median_ranking_latency_seconds": None,
                "mean_top10_jaccard_vs_bm25": None,
                "invalid_reasons": list(dict.fromkeys(invalid_systems[system_name]))[:20],
                "note": "Model failed to load or run; no rankings or comparison are reported for this system.",
            }
            continue
        latencies = system_latencies.get(system_name, [])
        overlaps = system_top10_overlap.get(system_name, [])
        system_summary[system_name] = {
            "valid": True,
            "status": "VALID",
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
        "egress_preflight": ({"configured": True, "proxy_value_exposed": False} if stored is None
                             else {"configured": None, "skipped": "rank-only run from stored candidates"}),
        "providers": args.providers,
        "retrieval_source": "live_providers" if stored is None else "stored_candidates",
        "stored_candidates": ({"file": CANDIDATES_FILE,
                               "sha256": hashlib.sha256((out / CANDIDATES_FILE).read_bytes()).hexdigest()
                               if (out / CANDIDATES_FILE).exists() else None}
                              if stored is None else
                              {"file_sha256": stored_meta["file_sha256"],
                               "fetch_run_ids": stored_meta["fetch_run_ids"]}),
        "network_policy": ("Provider traffic uses the existing allowlisted egress guard and requires SYCO_PUBLIC_EGRESS_PROXY; no direct-network bypass is permitted."
                           if stored is None else
                           "No provider traffic: candidates were loaded from a stored fetch made through the egress guard."),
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
        "invalid_systems": {name: list(dict.fromkeys(reasons))[:20]
                            for name, reasons in sorted(invalid_systems.items())},
        "model_comparison_status": "COMPLETE" if not invalid_systems else "PARTIAL_MODEL_FAILURE",
        "runtime_seconds": round(time.perf_counter() - started_all, 2),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "retrieval_design": {
            "frozen_topic_suite": Path(args.topic_suite).name,
            "frozen_topic_suite_sha256": suite_sha256,
            "same_candidate_pool_for_all_rankers": True,
            "candidate_pool": "One exact-query retrieval per topic, shared by every ranking variant.",
            "retrieval": " + ".join(args.providers) + "; citation expansion and query expansion disabled for paired comparison.",
            "ranking_variants": system_names,
            "requested_ranking_variants": requested_systems,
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
            **({"stored_candidates": CANDIDATES_FILE} if stored is None else {}),
        },
    }
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)
    if report["status"] != "AWAITING_BLIND_HUMAN_ADJUDICATION":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
