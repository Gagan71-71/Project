# Sycophancy AI Research Engine v2.0 — Validation Report

**Build:** 2.0.0  
**Validation date:** 2026-11-22  
**Mode:** offline deterministic tests; optional model integrations not activated.

## Implemented

- Corpus-level BM25: inverse document frequency is computed from document frequency across the candidate set; length normalization uses corpus average document length.
- Multi-branch query expansion from relevant-paper content terms, capped per iteration.
- Optional sentence-transformer embeddings and cross-encoder shortlist reranking. Both are lazy-loaded and fall back safely when unavailable.
- Optional OpenAI-compatible LLM relevance verification for up to 20 top candidates, with label, confidence, rationale, evidence phrase and model recorded. Disabled without API credentials.
- OpenAlex backward-reference and forward-citing-paper expansion.
- Citation velocity and metadata completeness signals; no invented journal-impact metric.
- Run-level capability status and explicit bounded-convergence disclaimer.

## Automated tests

- `pytest -q`: **17 passed**.
- Existing stress test: **100 corpora × 100 records = 10,000 records scored; 0 failures**.
- Python compilation: passed in final packaging check.
- Provider integration: existing mocked provider tests pass.
- Live OpenAlex request: **not executable in this environment**; outbound DNS/network connection failed. Therefore live retrieval, recall, provider rate limits and citation-expansion behavior remain unverified here.
- Embedding, cross-encoder and LLM calls were not activated because their dependencies/model downloads and credentials are not present. Their fallback paths are tested indirectly; do not interpret this as live model validation.

## Candidate-pool reranking check

This uses the previously manually screened exports. It is **reranking of the supplied candidate pools**, not an independent retrieval comparison and not evidence that v2 outperforms Consensus or Scopus as products.

| Candidate pool | N | Direct P@10 | Direct P@20 | Direct P@50 | Inclusive relevance P@50 | nDCG@10 | nDCG@50 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Scopus pool, v2 reranked | 133 | 1.000 | 0.850 | 0.780 | 1.000 | 1.000 | 0.957 |
| Consensus pool, v2 reranked | 50 | 1.000 | 1.000 | 0.980 | 1.000 | 1.000 | 1.000 |

### Interpretation and limitations

- The Scopus export has titles and bibliographic metadata but no abstracts in the file used for this reranking. It is therefore a title/metadata ranking test.
- The Consensus export has paper titles and short key takeaways; the labels are based on the prior title/takeaway screening.
- The candidate-pool sizes differ (133 vs 50); scores should not be treated as a head-to-head product benchmark.
- These metrics are ranking diagnostics on existing candidates. They do not measure search recall, corpus coverage, or the accuracy of newly retrieved records.
- The strong top-10 results reflect a small, already topic-focused candidate set and should not be generalized to the full literature.

## Remaining work before research-grade claims

1. Run live provider retrieval with configured API/network access and archive request/query provenance.
2. Install and test semantic/cross-encoder models on a fixed, manually adjudicated gold set.
3. Run the LLM verifier against a blinded sample and measure precision/recall against human labels.
4. Add forward/backward citation expansion live tests and rate-limit/retry tests.
5. Evaluate recall@K against a broader independently constructed gold set, not just vendor exports.

## Reproduction

```bash
pip install -e ".[app]"
pytest -q
python tests/stress_test_100x100.py
```

Optional semantic stack:

```bash
pip install -e ".[semantic]"
```

Optional LLM verification requires `OPENAI_API_KEY`; configure `OPENAI_BASE_URL` and `RELEVANCE_MODEL` when using a compatible endpoint.
