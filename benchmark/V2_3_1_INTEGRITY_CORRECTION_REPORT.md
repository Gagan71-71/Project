# v2.3.1 Integrity Correction Report

## Scope
This maintenance release addresses defects identified from the user's 23 November 2026 live audit of 240 records across the Engine, Consensus and Scopus exports.

## Findings from the supplied live audit
- Consensus: all 50 records were quarantined because the integrity benchmark did not map the enriched export's `Consensus URL` field into the audit record. The enriched CSV contains that field. A DOI resolver URL is also used as a fallback when a DOI is present.
- Engine: 16 records were quarantined with blocked/rate-limited landing-page checks. These remain inconclusive; they are not reclassified as fake.
- Scopus: four records were rejected by the earlier strict checks. Some registry titles are shortened forms of the supplied titles; this release improves title comparison and routes conflicts across identifiers to manual review.
- The earlier live audit output is retained as historical evidence; it is not overwritten or represented as a v2.3.1 live rerun.

## Changes
1. Consensus `Consensus URL` mapping added, with canonical DOI resolver fallback for verified DOI records.
2. Title normalization now handles punctuation and typographic quotes and compares token containment to tolerate legitimate shortened registry titles/subtitle omissions.
3. If one identifier verifies while another conflicts, the record is assigned `manual_review`, not automatic rejection.
4. URL checking performs bounded retries for transient 429/5xx responses and network exceptions. Persistent blocks remain quarantined.
5. Audit output now includes decision reasons, link-attempt evidence and verified-identifier counts.
6. Pandas inputs use string dtype before filling missing values, avoiding the observed mixed-dtype `fillna` warnings.
7. ReportLab and pandas are declared in package dependencies.

## Decision semantics
- `publish`: supported identifier evidence agrees with the supplied title and the configured landing-link check passes. This is not legal permission to reuse content and is not a topical relevance judgment.
- `reject`: authoritative checks provide no corroborating identifier and establish invalid format, not-found or title mismatch.
- `quarantine`: verification is inconclusive due to missing evidence, access blocks or network/registry errors.
- `manual_review`: different identifiers provide conflicting evidence; a reviewer must reconcile them.

## Validation performed in this build environment
- `pytest -q`: 38 passed.
- `compileall`: passed.
- Synthetic stress test: 100 corpora × 100 records = 10,000 records scored; 0 failures.
- Offline integrity inventory: completed for 240 bundled records; all are `not_tested` in offline mode by design.
- Wheel build: successful (`sycophancy_ai_research_search-2.3.1-py3-none-any.whl`).

## Not claimed
- The live registry/HTTP benchmark has NOT been rerun for v2.3.1 in this build environment. Network restrictions prevent asserting corrected live counts.
- The historical v2.3 live counts are not v2.3.1 results.
- Licence permissions are not established by identifier verification. The previous licence audit found no explicit licence evidence in the exports; `UNKNOWN_HOLD` remains appropriate until evidence is retrieved and assessed.
- No claim is made that the research engine outperforms Consensus or Scopus on independently labelled live retrieval results.

## Rerun on macOS
From the extracted project directory with `.venv` active:

```bash
python -m pip install -e .
python -m pytest -q
python benchmark/integrity_benchmark.py
python benchmark/integrity_benchmark.py --live
```

The live run queries registries and checks URLs. Run it once, allow it to finish, and share `benchmark/three_way_integrity_audit.csv` and `benchmark/three_way_integrity_summary.csv` for review. Rate limits and publisher blocks must remain inconclusive, not fake-paper findings.
