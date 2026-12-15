# RAG-AST + LightGBM evaluation

## What is being evaluated

The existing `run_benchmark.py` is a **synthetic code-retrieval experiment**. It compares TF-IDF, a hand-built AST-aware score, a lexical-only LightGBM ranker, and an AST-feature LightGBM ranker. It does not currently implement a retrieval-augmented generation pipeline or semantic RAG schema alignment. Its synthetic templates and 20 task families are useful for controlled regression checks, but are not evidence of production superiority.

## Added regression suite

Run:

```bash
python -m pip install numpy scikit-learn lightgbm pytest rank-bm25
pytest -q
```

The suite covers AST parsing success/failure, extracted syntax features, support/counterevidence source variants, graded nDCG behavior, empty evaluation, candidate-group cardinality, and feature/label separation. It also covers the real benchmark's tokenization and metric edge cases.

## Real research-paper benchmark

`run_scifact_benchmark.py` evaluates BM25 against a LightGBM LambdaRank reranker using the real BEIR SciFact scientific-claim/evidence corpus. SciFact is associated with:

Wadden et al. (2020), **Fact or Fiction: Verifying Scientific Claims** (EMNLP 2020).  
Paper: https://arxiv.org/abs/2004.14974  
Dataset provider: BEIR, SciFact benchmark archive.

Run:

```bash
python -m pip install numpy lightgbm rank-bm25
python run_scifact_benchmark.py --output scifact_real_benchmark.json
```

The script downloads and safely extracts the public BEIR archive using the Python standard library. The comparison uses the same BM25 candidate pool for baseline and reranker and reports nDCG@10, Recall@10, and MRR@10. Training uses train qrels; evaluation uses held-out test qrels. No paid API, API key, or heavyweight BEIR runtime dependency is required.

**Important scope boundary:** SciFact contains scholarly prose, not source code. It can test lexical retrieval and learned reranking on a real research-paper benchmark, but cannot validate AST code parsing. The AST component must separately be evaluated on a real code-retrieval corpus with independently judged code evidence. This benchmark also does not evaluate answer-generation faithfulness.

## Decision policy

Do not promote a component because a synthetic score is high. Keep it only when:
- unit and regression tests pass;
- its metric improves over a matched baseline on held-out data;
- the improvement is repeatable across seeds or folds;
- counterevidence coverage and other safety/quality metrics do not regress;
- real-corpus evaluation confirms the gain for the relevant modality.

A result of `NO_PROVEN_IMPROVEMENT` is a valid experimental outcome and must not be converted into a pass.
