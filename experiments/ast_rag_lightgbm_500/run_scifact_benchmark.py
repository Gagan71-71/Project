"""Real-corpus retrieval comparison on BEIR SciFact.

SciFact is a scholarly claim/evidence retrieval benchmark associated with:
Wadden et al. (2020), "Fact or Fiction: Verifying Scientific Claims".
This evaluates lexical BM25 against a LightGBM learning-to-rank reranker.
AST code features are intentionally excluded: SciFact is prose, not source code.
No API keys or paid model APIs are used.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

import numpy as np
from lightgbm import LGBMRanker
from rank_bm25 import BM25Okapi
from beir import util
from beir.datasets.data_loader import GenericDataLoader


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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default=".cache/beir")
    parser.add_argument("--output", default="scifact_real_benchmark.json")
    parser.add_argument("--candidate-k", type=int, default=100)
    args = parser.parse_args()
    if args.candidate_k < 10:
        raise SystemExit("--candidate-k must be at least 10")

    started = time.perf_counter()
    dataset_dir = Path(args.data_dir) / "scifact"
    if not dataset_dir.exists():
        util.download_and_unzip(DATASET_URL, str(Path(args.data_dir)))
    corpus, queries, qrels_test = GenericDataLoader(data_folder=str(dataset_dir)).load(split="test")
    _, _, qrels_train = GenericDataLoader(data_folder=str(dataset_dir)).load(split="train")

    doc_ids = list(corpus)
    doc_texts = [
        (str(corpus[doc_id].get("title", "")) + " " +
         str(corpus[doc_id].get("text", ""))).strip()
        for doc_id in doc_ids
    ]
    tokenized_docs = [tokenize(text) for text in doc_texts]
    bm25 = BM25Okapi(tokenized_docs)
    doc_index = {doc_id: i for i, doc_id in enumerate(doc_ids)}

    def retrieve(qrels, training):
        feature_rows, labels, groups, ranked = [], [], [], {}
        for qid in sorted(qrels):
            query = queries[qid]
            tokens = tokenize(query)
            scores = bm25.get_scores(tokens)
            candidate_idx = np.argsort(scores)[::-1][:args.candidate_k]
            candidate_ids = [doc_ids[i] for i in candidate_idx]
            ranked[qid] = candidate_ids
            if training:
                group_size = 0
                for idx, doc_id in zip(candidate_idx, candidate_ids):
                    doc_tokens = tokenized_docs[idx]
                    qset, dset = set(tokens), set(doc_tokens)
                    bm25_score = float(scores[idx])
                    overlap = len(qset & dset) / max(1, len(qset))
                    jaccard = len(qset & dset) / max(1, len(qset | dset))
                    feature_rows.append([
                        bm25_score, overlap, jaccard, len(tokens), len(doc_tokens),
                        len(doc_texts[idx]),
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
        query = queries[qid]
        tokens = tokenize(query)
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
        reranked[qid] = [doc for _, doc in sorted(zip(predictions, candidate_ids), reverse=True)]

    report = {
        "benchmark": "BEIR SciFact",
        "paper": "Wadden et al. (2020), Fact or Fiction: Verifying Scientific Claims",
        "dataset_source": DATASET_URL,
        "test_queries": len(qrels_test),
        "candidate_k": args.candidate_k,
        "baseline_bm25": metrics(qrels_test, baseline),
        "lightgbm_reranker_over_bm25_candidates": metrics(qrels_test, reranked),
        "scope_note": (
            "Real scholarly prose retrieval. This tests lexical retrieval plus learned reranking; "
            "it does not validate AST code parsing or prove a RAG generation improvement."
        ),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
    }
    report["decision"] = (
        "RERANKER_IMPROVED" if report["lightgbm_reranker_over_bm25_candidates"]["ndcg@10"]
        > report["baseline_bm25"]["ndcg@10"] else "NO_PROVEN_IMPROVEMENT"
    )
    Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
