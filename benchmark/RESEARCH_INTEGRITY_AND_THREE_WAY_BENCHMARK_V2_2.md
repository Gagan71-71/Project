# Sycophancy AI Research Engine v2.2 — Research Integrity & Benchmark Report

**Build:** 2.2.0  
**Date:** 2026-11-23  
**Datasets:** Engine 57, Consensus 50 (enriched CSV + RIS), Scopus 133

## What changed

1. Added a dedicated Research Integrity & Provenance layer, separate from relevance.
2. Supports identifier validation for DOI, arXiv ID, PMID, PMCID, OpenAlex Work ID and Semantic Scholar paper ID.
3. DOI checks route through Crossref and DataCite metadata; arXiv checks use the arXiv Atom API; PMID/PMCID use NCBI E-utilities; OpenAlex and Semantic Scholar IDs use their record APIs.
4. Checks identifier syntax, authoritative registry existence, registered-title match and source-link reachability.
5. Publication gate is fail-closed: publish only when at least one supported identifier is verified, title matches, and a landing URL is reachable.
6. Identifier/title mismatch is rejected. Network failure, rate limiting and access blocking are quarantined as inconclusive, never described as fake.
7. No identifier or URL is synthesized to fill a blank field.
8. Preserves source identifiers and returns per-identifier evidence in the audit.

Official registry references: Crossref REST API documentation (<https://www.crossref.org/documentation/retrieve-metadata/rest-api/>), DataCite REST API (<https://support.datacite.org/docs/rest-api>), and Crossref's guidance on DOI registration agencies and response codes.

## Three-way common relevance benchmark

The same strict relevance model was run on the three supplied exports:

| platform    |   records |   mean_common_relevance_score |   direct_count |   adjacent_count |   irrelevant_count |   doi_present |   url_present |
|:------------|----------:|------------------------------:|---------------:|-----------------:|-------------------:|--------------:|--------------:|
| Engine v2.2 |        57 |                         65.54 |             54 |                0 |                  3 |            56 |            57 |
| Consensus   |        50 |                         61.73 |             46 |                2 |                  2 |            50 |            50 |
| Scopus      |       133 |                         25.75 |             35 |                3 |                 95 |           125 |           133 |

These common-model scores are not probabilities and do not measure platform accuracy. Metadata differs by source: Engine includes abstracts for 43/57 records, Consensus includes 45/50 takeaways, and Scopus is title/metadata-only in the supplied export. Existing human/title labels are available only for Consensus and Scopus, with different screening bases. Engine has no independent gold labels.

## Authenticity benchmark status

The integrity benchmark inventory ran for all 240 records. It intentionally reports `not_tested` because the current build environment cannot establish live external registry and HTTP outcomes. It does not claim any link is valid or invalid. See:
- `three_way_integrity_audit.csv`
- `three_way_integrity_summary.csv`

Run actual registry and HTTP checks from a network-enabled machine:

```bash
python benchmark/integrity_benchmark.py --live
```

The resulting audit distinguishes `publish`, `reject`, `quarantine` and `not_tested`. A publisher bot block is quarantine, not a fake-paper finding.

## Test results

- Unit tests: **31 passed**.
- Synthetic stress test: **100 corpora × 100 papers = 10,000 records; 0 failures**.
- Python compilation: **passed**.
- Three-way benchmark script: **completed for all 240 supplied records**.
- Integrity inventory: **completed for all 240 records**.
- Live registry/URL verification: **not completed in this environment**.
- Optional embedding, cross-encoder and LLM inference: **not included in this validation**.

## Important acceptance semantics

`publish` requires a verified identifier, matching registered title and reachable source URL. `reject` is reserved for authoritative not-found, invalid-format or title-mismatch evidence. `quarantine` is used for missing evidence, access blocks, rate limits and network failures. This design reduces false accusations of fabrication while preventing unverified records from being published.
