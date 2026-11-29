# v2.4.1 Release and Provider Diagnostics

## Scope

v2.4.1 is a focused reliability and observability release built on the supplied v2.4.0 source. It preserves the five configured scholarly providers, ranking, DOI/title verification, integrity checks, licence triage, and benchmark preparation workflow.

## Changes

- Adds per-provider execution diagnostics: whether a request was made, records returned, request count, HTTP status codes, cache hits, elapsed time, and captured errors.
- Adds aggregate provider summaries and retrieval-stage counts: provider records before merge, unique records after merge, verification checked/passed/rejected, and final records.
- Distinguishes executed search queries from generated expansion suggestions.
- Adds an **exact query only** control, enabled by default in the Streamlit interface. With this enabled, the engine searches only the supplied query and does not execute generated expansion branches. Citation expansion is also effectively not reached in a one-iteration exact-query run.
- Updates package and displayed engine version to 2.4.1.

## Important interpretation

A provider status of `zero_results` means the provider function completed without an exception and returned zero records. It does not mean the provider was not called. A provider status of `error` includes the captured exception. Cached responses are counted and identified separately. Crossref use for DOI verification is not counted as a Crossref literature-search result.

The diagnostics can explain provider-level outcomes in future runs. They cannot retroactively establish what happened in the earlier v2.4.0 run because that run did not persist these diagnostics.

## Validation performed in build environment

- Automated tests: **42 passed**.
- Python compilation: passed.
- Synthetic stress test: **10,000 records scored, 0 failures**.
- Wheel build: performed for this release.

## Not yet validated

- No fresh live API run was performed as part of this release build.
- The five external providers have not been confirmed reachable from the user's Mac in this release.
- Live provider counts, API quotas, rate limits, and result quality must be verified by running v2.4.1 locally.

## Recommended first run

- Research query: `Sycophancy in AI`
- Exact query only: enabled
- Discovery iterations: 1
- Citation expansion: disabled
- Embeddings and cross-encoder: disabled for baseline retrieval
- LLM relevance verifier: disabled for baseline retrieval
- DOI/title verification: enabled
- Records per provider/query: 50

Export `run.json`, `search_ledger.csv`, and `results.csv`. Inspect the Provider Coverage Diagnostics panel. The provider table differentiates successful zero-result responses from provider failures.
