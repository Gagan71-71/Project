"""CodeSearchNet Python real-code retrieval benchmark.

Uses the public CodeSearchNet dataset via Hugging Face Datasets.
Train and test use the dataset's official splits. Each docstring is a search query;
its paired function is the positive code result. Compare BM25 with a LightGBM
reranker that adds Python AST-derived evidence features.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import textwrap
import time
from pathlib import Path

import numpy as np
from datasets import load_dataset
from lightgbm import LGBMRanker
from rank_bm25 import BM25Okapi

LANGUAGE = "python"
# Ordered Parquet sources for the CodeSearchNet Python subset. Each is read with the
# generic "parquet" builder, so no dataset loading script is downloaded or executed.
# 1. The official repository's Hub-generated Parquet export (refs/convert/parquet).
# 2. A public Parquet mirror with the same columns, used only if the first fails.
DATASET_SOURCES = (
    {
        "id": "code-search-net/code_search_net",
        "files": "hf://datasets/code-search-net/code_search_net@refs%2Fconvert%2Fparquet/"
                 + LANGUAGE + "/{split}/*.parquet",
    },
    {
        "id": "claudios/code_search_net",
        "files": "hf://datasets/claudios/code_search_net/" + LANGUAGE + "/{split}-*",
    },
)
DATASET_IDS = tuple(source["id"] for source in DATASET_SOURCES)
ACTIVE_DATASET_ID = DATASET_IDS[0]


def tokenize(text):
    return re.findall(r"[a-zA-Z_][a-zA-Z_0-9]*|[0-9]+", str(text).lower())


def first_text(row, keys):
    for key in keys:
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def strip_docstrings(code):
    """Remove docstrings from a function's source so the query text is not in the document.

    CodeSearchNet's code fields include the docstring that is used as the query; leaving it
    in would let BM25 match the query verbatim. Docstring lines are replaced with ``pass``
    at the same indentation so the remaining code still parses. Code that cannot be parsed
    is returned unchanged and later scored as an invalid AST.
    """
    lines = textwrap.dedent(code).splitlines(keepends=True)
    try:
        tree = ast.parse("".join(lines))
    except (SyntaxError, ValueError, TypeError):
        return code
    spans = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        body = getattr(node, "body", None)
        if not body:
            continue
        first = body[0]
        if not (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)):
            continue
        if not isinstance(node, ast.Module) and first.lineno <= node.lineno:
            continue  # one-line "def f(): 'doc'" form; leave it rather than cut the def line
        spans.append((first.lineno - 1, first.end_lineno, first.col_offset))
    if not spans:
        return code
    for start, end, col in sorted(spans, reverse=True):
        lines[start:end] = [" " * col + "pass\n"]
    return "".join(lines)


def row_to_pair(row):
    query = first_text(row, ("func_documentation_string", "docstring", "documentation", "description"))
    code = first_text(row, ("func_code_string", "code", "whole_func_string", "original_string"))
    if not query or not code:
        return None
    code = strip_docstrings(code)
    if not code.strip():
        return None
    repo = str(row.get("repository_name") or row.get("repo") or "")
    path = str(row.get("func_path_in_repository") or row.get("path") or "")
    identity = str(row.get("sha") or row.get("func_code_url") or row.get("url")
                   or hashlib.sha256(code.encode()).hexdigest())
    return {"id": identity, "query": query, "code": code, "repo": repo, "path": path}


def ast_profile(code):
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, TypeError):
        return {"valid": 0.0, "names": set(), "calls": set(), "attrs": set(),
                "functions": set(), "nodes": 0.0, "depth": 0.0}
    names, calls, attrs, functions = set(), set(), set(), set()
    max_depth = 0
    stack = [(tree, 0)]
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id.lower())
        elif isinstance(node, ast.Attribute):
            attrs.add(node.attr.lower())
        elif isinstance(node, ast.Call):
            func = node.func
            calls.add((func.attr if isinstance(func, ast.Attribute) else
                       func.id if isinstance(func, ast.Name) else type(func).__name__).lower())
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            functions.add(node.name.lower())
    while stack:
        node, depth = stack.pop()
        max_depth = max(max_depth, depth)
        stack.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
    return {"valid": 1.0, "names": names, "calls": calls, "attrs": attrs,
            "functions": functions, "nodes": float(sum(1 for _ in ast.walk(tree))),
            "depth": float(max_depth)}


def feature_vector(query, code, bm25_score, profile=None):
    q_tokens = set(tokenize(query))
    profile = profile if profile is not None else ast_profile(code)
    code_tokens = set(tokenize(code))
    lexical_overlap = len(q_tokens & code_tokens) / max(1, len(q_tokens))
    ast_terms = profile["names"] | profile["calls"] | profile["attrs"] | profile["functions"]
    ast_overlap = len(q_tokens & ast_terms) / max(1, len(q_tokens))
    return [
        float(bm25_score), lexical_overlap, ast_overlap,
        float(len(q_tokens & profile["functions"])),
        float(len(q_tokens & profile["calls"])),
        float(len(q_tokens & profile["attrs"])),
        profile["valid"], profile["nodes"], profile["depth"],
        float(len(q_tokens)), float(len(code_tokens)),
    ]


def ranking_metrics(qrels, ranked, k=10):
    ndcg, recall, mrr = [], [], []
    for qid, relevant in qrels.items():
        results = ranked.get(qid, [])[:k]
        gains = [1.0 if doc in relevant else 0.0 for doc in results]
        dcg = sum(g / np.log2(i + 2) for i, g in enumerate(gains))
        idcg = sum(1.0 / np.log2(i + 2) for i in range(min(len(relevant), k)))
        ndcg.append(dcg / idcg if idcg else 0.0)
        recall.append(len(set(results) & relevant) / max(1, len(relevant)))
        rank = next((i + 1 for i, doc in enumerate(results) if doc in relevant), None)
        mrr.append(1.0 / rank if rank else 0.0)
    return {"queries": len(qrels), "ndcg@10": float(np.mean(ndcg)) if ndcg else 0.0,
            "recall@10": float(np.mean(recall)) if recall else 0.0,
            "mrr@10": float(np.mean(mrr)) if mrr else 0.0}


def load_pairs(split, limit, seed):
    dataset = None
    source_errors = []
    selected_dataset_id = None
    for source in DATASET_SOURCES:
        try:
            dataset = load_dataset("parquet", data_files={split: source["files"].format(split=split)},
                                   split=split)
            selected_dataset_id = source["id"]
            break
        except Exception as exc:
            source_errors.append(f"{source['id']}: {type(exc).__name__}: {exc}")
    if dataset is None:
        raise RuntimeError("Unable to load CodeSearchNet from configured sources: " + " | ".join(source_errors))
    global ACTIVE_DATASET_ID
    ACTIVE_DATASET_ID = selected_dataset_id
    if limit and len(dataset) > limit:
        dataset = dataset.shuffle(seed=seed).select(range(limit))
    pairs, seen = [], set()
    for row in dataset:
        pair = row_to_pair(row)
        if pair and pair["id"] not in seen:
            seen.add(pair["id"])
            pairs.append(pair)
    if len(pairs) < 100:
        raise RuntimeError(f"Too few valid {split} pairs after filtering: {len(pairs)}")
    return pairs


def run_benchmark(train_pairs, test_pairs, candidate_k=100):
    train_ids = [p["id"] for p in train_pairs]
    test_ids = [p["id"] for p in test_pairs]
    if set(train_ids) & set(test_ids):
        raise ValueError("Train/test code-document IDs overlap")
    train_corpus = [tokenize(p["code"]) for p in train_pairs]
    test_corpus = [tokenize(p["code"]) for p in test_pairs]
    # Parse each corpus document once; avoid reparsing the same AST for every query.
    train_profiles = [ast_profile(p["code"]) for p in train_pairs]
    test_profiles = [ast_profile(p["code"]) for p in test_pairs]
    train_bm25, test_bm25 = BM25Okapi(train_corpus), BM25Okapi(test_corpus)

    x_train, y_train, groups = [], [], []
    for pair in train_pairs:
        scores = train_bm25.get_scores(tokenize(pair["query"]))
        indices = np.argsort(scores)[::-1][:candidate_k]
        for idx in indices:
            x_train.append(feature_vector(pair["query"], train_pairs[idx]["code"], scores[idx], train_profiles[idx]))
            y_train.append(int(train_pairs[idx]["id"] == pair["id"]))
        groups.append(len(indices))
    if sum(y_train) == 0 or sum(y_train) == len(y_train):
        raise RuntimeError("Training candidate groups contain no positive/negative contrast")
    ranker = LGBMRanker(
        objective="lambdarank", metric="ndcg", n_estimators=180,
        learning_rate=0.04, num_leaves=15, min_child_samples=10,
        reg_lambda=2.0, random_state=42, verbosity=-1,
    )
    ranker.fit(np.asarray(x_train), np.asarray(y_train), group=groups)

    qrels, baseline, reranked = {}, {}, {}
    candidate_recall = []
    for qid, pair in enumerate(test_pairs):
        scores = test_bm25.get_scores(tokenize(pair["query"]))
        indices = np.argsort(scores)[::-1][:candidate_k]
        ids = [test_pairs[i]["id"] for i in indices]
        qrels[str(qid)] = {pair["id"]}
        baseline[str(qid)] = ids
        candidate_recall.append(float(pair["id"] in ids))
        feats = [feature_vector(pair["query"], test_pairs[i]["code"], scores[i], test_profiles[i]) for i in indices]
        preds = ranker.predict(np.asarray(feats))
        reranked[str(qid)] = [doc for _, doc in sorted(zip(preds, ids), reverse=True)]

    base_metrics = ranking_metrics(qrels, baseline)
    rerank_metrics = ranking_metrics(qrels, reranked)
    return {
        "status": "COMPLETED", "benchmark": "CodeSearchNet Python",
        "dataset": ACTIVE_DATASET_ID, "language": LANGUAGE,
        "train_pairs": len(train_pairs), "test_queries": len(test_pairs),
        "candidate_k": candidate_k,
        "bm25_candidate_recall_at_k": float(np.mean(candidate_recall)),
        "baseline_bm25": base_metrics,
        "ast_feature_lightgbm_reranker": rerank_metrics,
        "delta_ndcg_at_10": round(rerank_metrics["ndcg@10"] - base_metrics["ndcg@10"], 6),
        "delta_recall_at_10": round(rerank_metrics["recall@10"] - base_metrics["recall@10"], 6),
        "delta_mrr_at_10": round(rerank_metrics["mrr@10"] - base_metrics["mrr@10"], 6),
        "decision": "AST_RERANKER_IMPROVED" if rerank_metrics["ndcg@10"] > base_metrics["ndcg@10"] else "NO_PROVEN_IMPROVEMENT",
        "query_leakage_guard": "docstrings removed from code documents before indexing and AST features",
        "scope_note": "Real Python code/docstring retrieval. This evaluates AST-feature reranking, not generated-answer faithfulness or cross-language generalization.",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="codesearchnet_python_result.json")
    parser.add_argument("--train-limit", type=int, default=5000)
    parser.add_argument("--test-limit", type=int, default=1000)
    parser.add_argument("--candidate-k", type=int, default=100)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.candidate_k < 10 or args.train_limit < args.candidate_k or args.test_limit < 100:
        raise SystemExit("Require candidate-k >= 10, train-limit >= candidate-k, test-limit >= 100")
    started = time.perf_counter()
    train = load_pairs("train", args.train_limit, args.seed)
    test = load_pairs("test", args.test_limit, args.seed)
    report = run_benchmark(train, test, args.candidate_k)
    report["elapsed_seconds"] = round(time.perf_counter() - started, 3)
    report["paper"] = "Husain et al. (2019), CodeSearchNet Challenge: Evaluating the State of Semantic Code Search"
    report["paper_url"] = "https://arxiv.org/abs/1909.09436"
    Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
