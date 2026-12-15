# Real-corpus evaluation: SciFact and CodeSearchNet

## Purpose and scope

This experiment is separate from the production retrieval path. It compares current baselines against proposed rerankers using public real-data benchmarks and keeps each result as a CI artifact. No merge or deployment is implied by a passing experiment.

## 1. SciFact: scholarly-paper evidence retrieval

Research paper: Wadden et al. (2020), **Fact or Fiction: Verifying Scientific Claims**.  
Paper: https://arxiv.org/abs/2004.14974  
Benchmark: BEIR SciFact.

Run:

```bash
python -m pip install numpy lightgbm rank-bm25
python run_scifact_benchmark.py --source auto --output scifact_real_benchmark.json
```

The loader first tries the original BEIR archive and then a Hugging Face dataset-file mirror. A pre-downloaded BEIR-format dataset can be supplied with `--data-dir`; it must contain `scifact/corpus.jsonl`, `scifact/queries.jsonl`, and train/test qrels under `scifact/qrels/`.

Comparison: BM25 vs LightGBM LambdaRank reranking of the same BM25 candidate pool. Metrics: nDCG@10, Recall@10, MRR@10, candidate Recall@K and metric deltas. Training qrels and held-out test qrels are disjoint and checked. If neither provider is available, the result is `BLOCKED_DATASET_UNAVAILABLE / NOT_EVALUATED`; no synthetic substitution is made.

SciFact is prose evidence retrieval. It does not validate AST code retrieval or answer-generation faithfulness.

## 2. CodeSearchNet: real Python code retrieval

Research paper: Husain et al. (2019), **CodeSearchNet Challenge: Evaluating the State of Semantic Code Search**.  
Paper: https://arxiv.org/abs/1909.09436  
Dataset: CodeSearchNet, Python language, official train/test splits. The script reads the Parquet export of `code-search-net/code_search_net` (Hub branch `refs/convert/parquet`) with the generic Parquet loader, so no dataset loading script is run; the `claudios/code_search_net` Parquet mirror is a fallback, and the result records which source was used.

Run:

```bash
python -m pip install numpy scikit-learn lightgbm rank-bm25 "datasets==3.6.0" "huggingface_hub<1.0"
python run_codesearchnet_benchmark.py --train-limit 5000 --test-limit 1000 --candidate-k 100
```

The benchmark treats each function docstring as a search query and its paired Python function as the positive code result. It compares BM25 against a LightGBM reranker with lexical and Python AST features (function names, calls, attributes, parse validity, node count and depth). It reports candidate recall ceiling, nDCG@10, Recall@10, MRR@10 and deltas. AST profiles are computed once per document to avoid repeated parsing.

Docstrings are removed from each code document before indexing and AST feature extraction, because CodeSearchNet's code field contains the docstring that is used as the query; leaving it in would let BM25 match the query word for word. The official dataset train and test splits are kept separate; overlapping document IDs fail closed. This is a real code/docstring retrieval test, not a claim that generated code or RAG answers are faithful. It is Python-only and does not establish cross-language generalization.

## Regression tests

```bash
python -m pip install numpy scikit-learn lightgbm pytest rank-bm25 "datasets==3.6.0" "huggingface_hub<1.0"
pytest -q
```

Coverage includes AST parse success/failure, AST feature extraction, fixed feature shape, ranking metric edge cases, qrels parsing, split leakage, mirror layout, and archive path traversal.

## Promotion rule

A component is retained only when it improves a matched held-out baseline, does so repeatably, does not degrade retrieval coverage or counterevidence quality, and passes the modality-appropriate real corpus. A no-improvement result or unavailable dataset is not a pass. Do not promote based on the synthetic experiment alone.
