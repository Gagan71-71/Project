# v2.5.1-dev — Breadth-controlled retrieval and tiered relevance

## Added / strengthened
- Two topic-anchored query variants per research dimension.
- Dedicated 11-dimension sycophancy taxonomy; generic 11-dimension framework for other research topics.
- Explicit tiered result ordering: direct/core, adjacent/supporting, screened-out.
- Citation counts cannot override relevance tiers; discovery provenance does not add relevance points.
- UI separates core, supporting and screened-out results.
- Existing OpenAlex backward/forward citation discovery and optional local semantic/cross-encoder scoring are surfaced as independent retrieval capabilities.
- Formal retrieval and ranking policy added.

## Validation
- 54 unit tests passed.
- 100 x 100 synthetic stress test: 10,000 records scored; zero failures.
- Python compileall passed.

## Important boundary
This is a development build. The synthetic stress test validates deterministic tier ordering and domain separation; it does not prove live recall, scholarly completeness, or superiority to Consensus/Scopus. Live provider and multi-topic benchmark runs remain the next validation stage.


## v2.5.2-dev — Universal intent and Top-100 refinement

- Added cross-domain intent clustering and technical-depth labels.
- Added MMR-style novelty/diversity selection within strict relevance tiers.
- Preserved raw relevance scores; novelty and intent are navigation signals only.
- Expanded the ranked output and UI control from Top 50 to Top 100.
- Added a separate Top-100 CSV export while preserving the full corpus export.
- Added deterministic tests for cross-domain intent, depth labels, tier preservation, and Top-K limits.
