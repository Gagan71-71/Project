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

## Relevance evaluation status

The v2.0 candidate-pool table previously included ranking metrics calculated from vendor/prior title-and-takeaway screening labels. Those labels are not an independently blinded, adjudicated gold set. All P@K, Recall@K and nDCG values previously included in that section are withdrawn and must not be cited as retrieval quality, scientific accuracy or product superiority.

The current reporting path requires a checksum-bound manifest that attests at least two independent annotators, blinding to platform/rank/model scores, completed adjudication, a fixed 0/1/2 label scale and a versioned protocol. The manifest checks are structural and do not authenticate annotators or verify the process. No qualifying gold dataset is present in this repository; therefore no ranking metrics are currently reported.

Metadata completeness, model relevance scores and deterministic stress-test counts remain descriptive software outputs, not relevance ground truth.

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
