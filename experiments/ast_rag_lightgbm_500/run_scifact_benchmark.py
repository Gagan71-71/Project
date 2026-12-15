"""Real-corpus retrieval comparison on BEIR SciFact.

SciFact is a scholarly claim/evidence retrieval benchmark associated with:
Wadden et al. (2020), "Fact or Fiction: Verifying Scientific Claims".
This evaluates lexical BM25 against a LightGBM learning-to-rank reranker.
AST code features are intentionally excluded: SciFact is prose, not source code.
No API keys or paid model APIs are used.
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
            qid, docid = row["query-id"], row["corpus-id"]
            qrels.setdefault(qid, {})[docid] = int(row["score"])
    return qrels


def validate_qrels_splits(qrels_train, qrels_test, queries):
    overlap = set(qrels_train).intersection(qrels_test)
    if overlap:
        raise ValueError(f"Train/test qrels query leakage: {len(overlap)} overlapping query IDs")
    missing = (set(qrels_train) | set(qrels_test)) - set(queries)
    if missing:
        raise KeyError(f"Qrels contain {len(missing)} query IDs absent from queries.jsonl")


def load_scifact(data_dir: Path):
    dataset_dir = data_dir / "scifact"
    if not dataset_dir.exists():
        data_dir.mkdir(parents=True, exist_ok=True)
        archive = data_dir / "scifact.zip"
        urllib.request.urlretrieve(DATASET_URL, archive)
        with zipfile.ZipFile(archive) as zf:
            root = data_dir.resolve()
            for member in zf.infolist():
                destination = (data_dir / member.filename).resolve()
                if destination != root and root not in destination.parents:
                    raise ValueError(f"Unsafe path in SciFact archive: {member.filename}")
            zf.extractall(data_dir)
    corpus = _read_jsonl(dataset_dir / "corpus.jsonl")
    queries_raw = _read_jsonl(dataset_dir / "queries.jsonl")
    queries = {qid: item.get("text", "") for qid, item in queries_raw.items()}
    qrels_train = _read_qrels(dataset_dir / "qrels" / "train.tsv")
    qrels_test = _read_qrels(dataset_dir / "qrels" / "test.tsv")
    validate_qrels_splits(qrels_train, qrels_test, queries)
    return corpus, queries, qrels_train, qrels_test


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default=".cache/beir")
    parser.add_argument("--output", default="scifact_real_benchmark.json")
    parser.add_argument("--candidate-k", type=int, default=100)
    args = parser.parse_args()
    if args.candidate_k < 10:
        raise SystemExit("--candidate-k must be at least 10")

    started = time.perf_counter()
    try:
        corpus, queries, qrels_train, qrels_test = load_scifact(Path(args.data_dir))
    except (urllib.error.URLError, TimeoutError) as exc:
        report = {
            "status": "BLOCKED_DATASET_UNAVAILABLE",
            "decision": "NOT_EVALUATED",
            "benchmark": "BEIR SciFact",
            "paper": "Wadden et al. (2020), Fact or Fiction: Verifying Scientific Claims",
            "paper_url": "https://arxiv.org/abs/2004.14974",
            "dataset_source": DATASET_URL,
            "reason": f"Dataset provider could not be reached: {type(exc).__name__}",
            "elapsed_seconds": round(time.perf_counter() - started, 3),
        }
        Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        return

    doc_ids = list(corpus)
    doc_texts = [
        (str(corpus[doc_id].get("title", "")) + " " +
         str(corpus[doc_id].get("text", ""))).strip()
        for doc_id in doc_ids
    ]
    tokenized_docs = [tokenize(text) for text in doc_texts]
    bm25 = BM25Okapi(tokenized_docs)

    def retrieve(qrels, training):
        feature_rows, labels, groups, ranked = [], [], [], {}
        for qid in sorted(qrels):
            tokens = tokenize(queries[qid])
            scores = bm25.get_scores(tokens)
            candidate_idx = np.argsort(scores)[::-1][:args.candidate_k]
            candidate_ids = [doc_ids[i] for i in candidate_idx]
            ranked[qid] = candidate_ids
            if training:
                group_size = 0
                for idx, doc_id in zip(candidate_idx, candidate_ids):
                    doc_tokens = tokenized_docs[idx]
                    qset, dset = set(tokens), set(doc_tokens)
                    feature_rows.append([
                        float(scores[idx]),
                        len(qset & dset) / max(1, len(qset)),
                        len(qset & dset) / max(1, len(qset | dset)),
                        len(tokens), len(doc_tokens), len(doc_texts[idx]),
                    ])
                    labels.append(int(qrels[qid].get(doc_id, 0)))
                    group_size += 1
                groups.append(group_size)
        if training:
            return np.asarray(feature_rows, dtype=float), np.asarray(labels, dtype=int), groups
        return ranked

    x_train, y_train, train_groups = retrieve(qrels_train, True)
    if len(set(y_train.tolist())) < 2 or not train_groups:
        raise RuntimeError("Training qrels did not produce both relevant and non-relevant candidates")
    ranker = LGBMRanker(
        objective="lambdarank", metric="ndcg", n_estimators=150,
        learning_rate=0.04, num_leaves=15, min_child_samples=10,
        reg_lambda=2.0, random_state=42, verbosity=-1,
    )
    ranker.fit(x_train, y_train, group=train_groups)

    baseline = retrieve(qrels_test, False)
    reranked = {}
    for qid in sorted(qrels_test):
        tokens = tokenize(queries[qid])
        scores = bm25.get_scores(tokens)
        candidate_idx = np.argsort(scores)[::-1][:args.candidate_k]
        candidate_ids = [doc_ids[i] for i in candidate_idx]
        features = []
        for idx in candidate_idx:
            doc_tokens = tokenized_docs[idx]
            qset, dset = set(tokens), set(doc_tokens)
            features.append([
                float(scores[idx]),
                len(qset & dset) / max(1, len(qset)),
                len(qset & dset) / max(1, len(qset | dset)),
                len(tokens), len(doc_tokens), len(doc_texts[idx]),
            ])
        predictions = ranker.predict(np.asarray(features, dtype=float))
        reranked[qid] = [
            doc for _, doc in sorted(zip(predictions, candidate_ids), reverse=True)
        ]

    baseline_metrics = metrics(qrels_test, baseline)
    reranker_metrics = metrics(qrels_test, reranked)
    candidate_metrics = metrics(qrels_test, baseline, k=args.candidate_k)
    report = {
        "status": "COMPLETED",
        "benchmark": "BEIR SciFact",
        "paper": "Wadden et al. (2020), Fact or Fiction: Verifying Scientific Claims",
        "paper_url": "https://arxiv.org/abs/2004.14974",
        "dataset_source": DATASET_URL,
        "train_queries": len(qrels_train),
        "test_queries": len(qrels_test),
        "candidate_k": args.candidate_k,
        "bm25_candidate_recall_at_k": candidate_metrics[f"recall@{args.candidate_k}"],
        "baseline_bm25": baseline_metrics,
        "lightgbm_reranker_over_bm25_candidates": reranker_metrics,
        "delta_ndcg_at_10": round(reranker_metrics["ndcg@10"] - baseline_metrics["ndcg@10"], 6),
        "delta_recall_at_10": round(reranker_metrics["recall@10"] - baseline_metrics["recall@10"], 6),
        "delta_mrr_at_10": round(reranker_metrics["mrr@10"] - baseline_metrics["mrr@10"], 6),
        "scope_note": (
            "Real scholarly prose retrieval. This tests lexical retrieval plus learned reranking; "
            "candidate recall at K measures the BM25 retrieval ceiling. It does not validate AST "
            "code parsing or prove a RAG generation improvement."
        ),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
    }
    report["decision"] = (
        "RERANKER_IMPROVED" if reranker_metrics["ndcg@10"] > baseline_metrics["ndcg@10"]
        else "NO_PROVEN_IMPROVEMENT"
    )
    Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
