# AST-aware RAG + LightGBM: isolated 500-query experiment

This experiment is intentionally separate from production retrieval. It compares:

1. TF-IDF lexical retrieval baseline.
2. AST-aware structural scoring.
3. Lexical-only LightGBM LambdaRank ablation.
4. AST-derived features plus a LightGBM LambdaRank reranker.

## Run

```bash
python -m pip install scikit-learn lightgbm numpy
python experiments/ast_rag_lightgbm_500/run_benchmark.py --queries 500
```

The benchmark creates 500 deterministic synthetic query scenarios per seed, each with 10 candidate code units (5,000 candidate rows). It runs six seeds and uses a 70/30 **task-family holdout**: entire task families are excluded from training and reserved for testing. All candidates from a query remain in one partition, and the same target function family cannot appear as a positive target in both partitions. The ranker is trained only on training-query groups; all reported quality metrics are computed on held-out families.

The CI workflow is hosted on the repository default branch and runs against this feature branch. It uploads the JSON benchmark report as an Actions artifact.

## Promotion gate

The experiment runs six seeds and requires a component to pass in at least 80% of them. AST retrieval must improve held-out nDCG@5 by at least 0.03 over TF-IDF. AST+LightGBM must additionally improve by at least 0.02 over the lexical-only LightGBM ablation. Every run must preserve counterevidence coverage, achieve at least 99% AST parse success, and have zero task-family overlap. See `RESULTS_2026-12-11.md` for the measured outcome.

## Interpretation limits

The generator deliberately includes support, contradiction, adjacent-context and hard-negative examples. This tests whether structural features and reranking can exploit known code relationships. It is not a representative sample of the real repository or scholarly literature. Synthetic performance is not grounds for production deployment. A positive result earns only a real-corpus pilot with blinded human relevance labels; a negative result ends this implementation path unless a different use case is demonstrated.
