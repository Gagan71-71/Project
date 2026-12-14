# v2.4.0 — Hybrid Retrieval and Benchmarking Release

## Scope
This release expands scholarly discovery without changing the existing relevance rubric or claiming superiority over Consensus/Scopus.

## Provider coverage
- OpenAlex: scholarly works, abstracts, keywords, citation counts and reference links.
- Crossref: DOI-registered bibliographic metadata and abstracts where deposited.
- Semantic Scholar: paper search, abstracts, citation counts and external identifiers.
- arXiv: preprint discovery through the official Atom API.
- Europe PMC: biomedical/interdisciplinary literature and PubMed/PMC identifiers.

## Reliability additions
- SQLite response cache with configurable TTL (default 24 hours).
- Bounded retries for transient HTTP errors and connection failures.
- Honors Retry-After for rate limiting.
- OpenAlex/Crossref polite-pool email configuration.
- API keys remain optional: OPENALEX_API_KEY and SEMANTIC_SCHOLAR_API_KEY.

## Evaluation additions
`benchmark/prepare_equal_top50.py` creates:
- One top-50 CSV per platform.
- A deduplicated common pool of unique works.
- A blinded human-review CSV with no platform names, ranks, or model labels.
- A separate reviewer blinding key that must not be shared with reviewers.
- A manifest of source pool and exported top-50 counts.

Human labels are blank by design. Independent reviewers should label direct/adjacent/irrelevant before P@K and nDCG@K are calculated. Ranking quality and retrieval coverage must be reported separately.

## Validation performed in this build environment
- Unit/integration tests: 40 passed.
- Synthetic scoring stress test: run separately before release packaging.
- Equal top-50 preparation: completed on bundled prior exports; 50 records exported per platform and 131 unique works in the common pool.
- Package build: wheel and ZIP generated.

## Limitations
- No live API retrieval benchmark was performed during packaging.
- The added providers require internet access when used.
- arXiv and Europe PMC add coverage but their collections differ in scope.
- Optional sentence-transformer and cross-encoder models remain optional and may require model downloads.
- The current search engine's predicted relevance labels are not ground truth.
- API metadata, citation counts and open-access indicators do not grant permission to reuse publisher full text.
