"""Real SciFact BM25 vs LightGBM benchmark with provider fallback.

Primary source: BEIR SciFact archive. Mirror: Hugging Face dataset repository.
The benchmark is explicitly marked NOT_EVALUATED if neither source is available.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
from lightgbm import LGBMRanker
from rank_bm25 import BM25Okapi

DATASET_URL = "https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/scifact.zip"
HF_MIRROR = "https://huggingface.co/datasets/BeIR/scifact/resolve/main/"
REQUIRED_FILES = ("corpus.jsonl", "queries.jsonl", "qrels/train.tsv", "qrels/test.tsv")


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def metrics(qrels, ranked, k=10):
    ndcg, recall, reciprocal_rank = [], [], []
    for qid, rels in qrels.items():
        relevant = {doc for doc, grade in rels.items() if grade > 0}
        results = ranked.get(qid, [])
        gains = [2 ** max(0, rels.get(doc, 0)) - 1 for doc in results[:k]]
        ideal = sorted((2 ** grade - 1 for grade in rels.values()), reverse=True)[:k]
        dcg = sum(gain / np.log2(i + 2) for i, gain in enumerate(gains))
        idcg = sum(gain / np.log2(i + 2) for i, gain in enumerate(ideal))
        ndcg.append(float(dcg / idcg) if idcg else 0.0)
        recall.append(len(relevant.intersection(results[:k])) / max(1, len(relevant)))
        rank = next((i + 1 for i, doc in enumerate(results[:k]) if doc in relevant), None)
        reciprocal_rank.append(1.0 / rank if rank else 0.0)
    return {
        "queries": len(qrels),
        f"ndcg@{k}": float(np.mean(ndcg)) if ndcg else 0.0,
        f"recall@{k}": float(np.mean(recall)) if recall else 0.0,
        f"mrr@{k}": float(np.mean(reciprocal_rank)) if reciprocal_rank else 0.0,
    }


def _read_jsonl(path: Path):
    records = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                item = json.loads(line)
                records[str(item["_id"])] = item
    return records


def _read_qrels(path: Path):
    qrels = {}
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        required = {"query-id", "corpus-id", "score"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise ValueError(f"Unexpected qrels header in {path}: {reader.fieldnames}")
        for row in reader:
            qrels.setdefault(row["query-id"], {})[row["corpus-id"]] = int(row["score"])
    return qrels


def validate_qrels_splits(qrels_train, qrels_test, queries):
    overlap = set(qrels_train).intersection(qrels_test)
    if overlap:
        raise ValueError(f"Train/test qrels query leakage: {len(overlap)} overlapping query IDs")
    missing = (set(qrels_train) | set(qrels_test)) - set(queries)
    if missing:
        raise KeyError(f"Qrels contain {len(missing)} query IDs absent from queries.jsonl")


def _safe_extract(archive: Path, destination: Path):
    root = destination.resolve()
    with zipfile.ZipFile(archive) as zf:
        for member in zf.infolist():
            target = (destination / member.filename).resolve()
            if target != root and root not in target.parents:
                raise ValueError(f"Unsafe path in SciFact archive: {member.filename}")
        zf.extractall(destination)


def _valid_layout(dataset_dir: Path):
    return all((dataset_dir / name).is_file() for name in REQUIRED_FILES)


def _download_hf_mirror(dataset_dir: Path):
    dataset_dir.mkdir(parents=True, exist_ok=True)
    failures = []
    for name in REQUIRED_FILES:
        url = HF_MIRROR + name
        target = dataset_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            urllib.request.urlretrieve(url, target)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            failures.append(f"{name}: {type(exc).__name__}")
    if not _valid_layout(dataset_dir):
        raise urllib.error.URLError("Hugging Face SciFact mirror incomplete: " + "; ".join(failures))


def load_scifact(data_dir: Path, source="auto"):
    dataset_dir = data_dir / "scifact"
    if not _valid_layout(dataset_dir):
        data_dir.mkdir(parents=True, exist_ok=True)
        failures = []
        if source in ("auto", "beir"):
            archive = data_dir / "scifact.zip"
            try:
                urllib.request.urlretrieve(DATASET_URL, archive)
                _safe_extract(archive, data_dir)
            except (urllib.error.URLError, TimeoutError, OSError, zipfile.BadZipFile) as exc:
                failures.append(f"BEIR primary: {type(exc).__name__}")
        if not _valid_layout(dataset_dir) and source in ("auto", "huggingface"):
            try:
                _download_hf_mirror(dataset_dir)
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                failures.append(f"Hugging Face mirror: {type(exc).__name__}")
        if not _valid_layout(dataset_dir):
            raise urllib.error.URLError("No complete SciFact source available; " + "; ".join(failures))

    corpus = _read_jsonl(dataset_dir / "corpus.jsonl")
    queries_raw = _read_jsonl(dataset_dir / "queries.jsonl")
    queries = {qid: item.get("text", "") for qid, item in queries_raw.items()}
    qrels_train = _read_qrels(dataset_dir / "qrels" / "train.tsv")
    qrels_test = _read_qrels(dataset_dir / "qrels" / "test.tsv")
    validate_qrels_splits(qrels_train, qrels_test, queries)
    return corpus, queries, qrels_train, qrels_test


def run_benchmark(corpus, queries, qrels_train, qrels_test, candidate_k=100):
    doc_ids = list(corpus)
    doc_texts = [
        (str(corpus[d].get("title", "")) + " " + str(corpus[d].get("text", ""))).strip()
        for d in doc_ids
    ]
    tokenized_docs = [tokenize(text) for text in doc_texts]
    bm25 = BM25Okapi(tokenized_docs)

    def candidates(qrels, training):
        feature_rows, labels, groups, ranked = [], [], [], {}
        for qid in sorted(qrels):
            tokens = tokenize(queries[qid])
            scores = bm25.get_scores(tokens)
            indices = np.argsort(scores)[::-1][:candidate_k]
            ids = [doc_ids[i] for i in indices]
            ranked[qid] = ids
            if training:
                for idx, doc_id in zip(indices, ids):
                    qt, dt = set(tokens), set(tokenized_docs[idx])
                    feature_rows.append([
                        float(scores[idx]), len(qt & dt) / max(1, len(qt)),
                        len(qt & dt) / max(1, len(qt | dt)), len(tokens),
                        len(tokenized_docs[idx]), len(doc_texts[idx]),
                    ])
                    labels.append(int(qrels[qid].get(doc_id, 0)))
                groups.append(len(indices))
        if training:
            return np.asarray(feature_rows, dtype=float), np.asarray(labels), groups
        return ranked

    x_train, y_train, groups = candidates(qrels_train, True)
    if not groups or len(set(y_train.tolist())) < 2:
        raise RuntimeError("Training candidates do not contain at least two relevance grades")
    ranker = LGBMRanker(
        objective="lambdarank", metric="ndcg", n_estimators=150,
        learning_rate=0.04, num_leaves=15, min_child_samples=10,
        reg_lambda=2.0, random_state=42, verbosity=-1,
    )
    ranker.fit(x_train, y_train, group=groups)
    baseline = candidates(qrels_test, False)
    reranked = {}
    for qid in sorted(qrels_test):
        tokens = tokenize(queries[qid])
        scores = bm25.get_scores(tokens)
        indices = np.argsort(scores)[::-1][:candidate_k]
        ids, features = [doc_ids[i] for i in indices], []
        for idx in indices:
            qt, dt = set(tokens), set(tokenized_docs[idx])
            features.append([
                float(scores[idx]), len(qt & dt) / max(1, len(qt)),
                len(qt & dt) / max(1, len(qt | dt)), len(tokens),
                len(tokenized_docs[idx]), len(doc_texts[idx]),
            ])
        pred = ranker.predict(np.asarray(features, dtype=float))
        reranked[qid] = [d for _, d in sorted(zip(pred, ids), reverse=True)]
    bm25_metrics = metrics(qrels_test, baseline)
    ranker_metrics = metrics(qrels_test, reranked)
    # Report both conventional @10 metrics and the requested top-five-paper view.
    bm25_metrics_at_5 = metrics(qrels_test, baseline, k=5)
    ranker_metrics_at_5 = metrics(qrels_test, reranked, k=5)
    ceiling = metrics(qrels_test, baseline, k=candidate_k)
    return {
        "status": "COMPLETED",
        "benchmark": "BEIR SciFact",
        "paper": "Wadden et al. (2020), Fact or Fiction: Verifying Scientific Claims",
        "paper_url": "https://arxiv.org/abs/2004.14974",
        "train_queries": len(qrels_train), "test_queries": len(qrels_test),
        "candidate_k": candidate_k,
        "bm25_candidate_recall_at_k": ceiling[f"recall@{candidate_k}"],
        "baseline_bm25": bm25_metrics,
        "lightgbm_reranker_over_bm25_candidates": ranker_metrics,
        "top_5_papers": {
            "baseline_bm25": bm25_metrics_at_5,
            "lightgbm_reranker_over_bm25_candidates": ranker_metrics_at_5,
            "delta_ndcg_at_5": round(ranker_metrics_at_5["ndcg@5"] - bm25_metrics_at_5["ndcg@5"], 6),
            "delta_recall_at_5": round(ranker_metrics_at_5["recall@5"] - bm25_metrics_at_5["recall@5"], 6),
            "delta_mrr_at_5": round(ranker_metrics_at_5["mrr@5"] - bm25_metrics_at_5["mrr@5"], 6),
            "decision": "RERANKER_IMPROVED" if ranker_metrics_at_5["ndcg@5"] > bm25_metrics_at_5["ndcg@5"] else "NO_PROVEN_IMPROVEMENT",
        },
        "delta_ndcg_at_10": round(ranker_metrics["ndcg@10"] - bm25_metrics["ndcg@10"], 6),
        "delta_recall_at_10": round(ranker_metrics["recall@10"] - bm25_metrics["recall@10"], 6),
        "delta_mrr_at_10": round(ranker_metrics["mrr@10"] - bm25_metrics["mrr@10"], 6),
        "decision": "RERANKER_IMPROVED" if ranker_metrics["ndcg@10"] > bm25_metrics["ndcg@10"] else "NO_PROVEN_IMPROVEMENT",
        "scope_note": "Scientific prose retrieval only; this does not validate AST code retrieval or RAG answer faithfulness.",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default=".cache/beir")
    parser.add_argument("--output", default="scifact_real_benchmark.json")
    parser.add_argument("--candidate-k", type=int, default=100)
    parser.add_argument("--source", choices=("auto", "beir", "huggingface"), default="auto")
    args = parser.parse_args()
    if args.candidate_k < 10:
        raise SystemExit("--candidate-k must be at least 10")
    started = time.perf_counter()
    try:
        corpus, queries, train, test = load_scifact(Path(args.data_dir), args.source)
        report = run_benchmark(corpus, queries, train, test, args.candidate_k)
    except (urllib.error.URLError, TimeoutError) as exc:
        report = {
            "status": "BLOCKED_DATASET_UNAVAILABLE", "decision": "NOT_EVALUATED",
            "benchmark": "BEIR SciFact", "paper": "Wadden et al. (2020), Fact or Fiction: Verifying Scientific Claims",
            "paper_url": "https://arxiv.org/abs/2004.14974",
            "reason": f"Both configured dataset sources unavailable: {type(exc).__name__}: {exc}",
        }
    report["elapsed_seconds"] = round(time.perf_counter() - started, 3)
    Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
