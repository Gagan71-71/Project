# Evidence Integrity Research Review and Integration — 2026-12-11

## Executive decision

The uploaded Evidence Integrity Pipeline is a useful prototype and gap inventory, but its reported benchmark results are not evidence of scientific validity. Several benchmark labels are algebraically derived from the same features used by the proposed score; the 100-row synthesis check is a retention test rather than a synthesis-correctness test; the multimodal test uses separable synthetic feature vectors; and the paywall CSV contains fabricated metadata values. The implementation must not be integrated as a universal scalar evidence-weighting model or as an authoritative GBDT gate.

A safer first integration is now implemented as a deterministic, non-scalar Evidence Integrity Profile. It preserves study design, sample-size context, effect precision, bibliometric context, post-publication status and reviewer-entered risk-of-bias domains as separate fields. It does not compute a universal evidence score, and it does not allow H-index, FWCI, sample size or a single p-value to act as a quality multiplier.

## 1. Audit of supplied artifacts

### 1.1 Python pipeline versions

Both uploaded pipeline files implement evidence weighting from study tier, log-scaled sample size, FWCI, a near-0.05 p-value penalty and retraction flag; Crossref/OpenAlex enrichment for a paywall queue; a GBDT attribution gate; document-card extraction described as map-reduce; and a GBDT modality router.

Material defects and limitations:

1. **Circular synthetic ground truth.** In the supplied 100-record CSV, ground_truth_quality is generated from study tier, sample size, FWCI, retraction and p-value using nearly the same algebra as evidence_weight. Independent recomputation gives Spearman correlation 0.9964378851 between score and generated target. This measures agreement with the formula used to construct the target, not agreement with expert scientific appraisal. The report's 0.9240 is not reproduced by the uploaded CSV; the CSV yields approximately 0.9964.
2. **H-index conclusion is overstated.** The synthetic H-index values are randomly generated independently of the target. Their weak observed correlation in this one generated sample does not prove a general empirical invalidity theorem. The sound design conclusion is narrower: author-level H-index is not a claim-level internal-validity or study-quality measure and must not be a direct evidence weight.
3. **FWCI is not study validity.** Field-normalized citation impact can describe citation attention relative to a field/year baseline. Citation attention does not measure risk of bias, confounding, selective reporting, outcome measurement quality or causal identification. Retain it only as optional bibliometric context with provider, field/year and retrieval timestamp.
4. **Sample size is not a monotone quality weight.** Larger samples can narrow random error, but do not remove confounding, selection bias, measurement error, clustering, nonresponse, attrition or design defects. Total N, analysed N, events, clusters, effective N, power assumptions and confidence intervals have different meanings and must not be collapsed into one generic multiplier.
5. **The p-value penalty is not a p-hacking detector.** A p-value between 0.045 and 0.05 is not proof of manipulation. A single p-value cannot establish selective analysis, multiplicity or undisclosed outcome switching. The new profile only flags threshold proximity for reviewer inspection; it does not lower a score.
6. **Study tiers are underspecified.** A generic tier map hides the question, design and appraisal framework. Use design-appropriate instruments and preserve domain-level judgements rather than mapping every design onto a universal 1–4 tier.
7. **Retraction flag provenance is absent.** A bare boolean is not an auditable retraction determination. Record status, source, checked timestamp and DOI identity; distinguish unknown, correction, expression of concern and retracted. Unknown is not equivalent to clean.
8. **Paywall metadata semantics are incorrect.** The code assigns the first author as owner; Crossref author metadata does not establish rights ownership or provide a corresponding-author email. It can mislabel a publisher license as a universal content license. OpenAlex best-OA location is a candidate copy, not blanket permission to scrape or text-mine every copy. Preserve source-specific license and version, and treat missing metadata as unknown.
9. **Credential exposure risk.** The v2 implementation adds Elsevier and Wiley TDM tokens to HTTP headers sent to Crossref and OpenAlex requests. Publisher-specific credentials must never be forwarded to unrelated metadata providers. This behaviour is explicitly rejected and must not be copied into Formidable.
10. **Network handling is too broad.** Broad exception retry logic retries deterministic errors such as invalid DOI/404 and hides failure classes. Production clients need status-aware handling, Retry-After, bounded backoff with jitter for transient failures only, per-provider throttling, cache keys, timeout budgets and structured error records.
11. **The paywall CSV is synthetic.** Its DOI values use a synthetic namespace and author names/emails, publisher and license values are generated. It demonstrates queue shape only and must not be used as real paper or contact metadata.
12. **Attribution GBDT is not provenance proof.** The target label is deterministically generated from the same feature vector used for training. The test only demonstrates that a classifier can learn the fixture's rule. Implicit multi-hop citation chains, quotation drift, review-paper attribution and primary-source availability need separately annotated cases. Model output must remain a candidate relation requiring evidence.
13. **The synthesis test does not test synthesis.** The implementation emits one card per document if a quote and study ID exist. The 100 loops check that 30 cards are retained and that card 14 remains at index 14. There is no model-generated reduction, contradiction reconciliation, negation test or numeric consistency check. The reported 0.99 should not be interpreted as synthesis accuracy.
14. **The modality test tests routing only.** It trains and tests on generated, highly separable five-dimensional vectors. The v2 file does not execute the named specialist extractors or establish end-to-end table/chart/math accuracy. The report's 0.8797 extraction figure is not independently reproduced by the supplied script.
15. **Batch skew is descriptive, not a quality verdict.** Four 25-record log-normal batches being skewed says little about evidence validity. A batch threshold must not alter study weights or cause large observational samples to dominate or be suppressed automatically.

### 1.2 Reproducible CSV checks

The uploaded CSV contains 100 rows and 20 columns, with no missing values and no duplicate synthetic DOI values. It reports batch skew values 3.0854, 4.4145, 3.4072 and 1.3298. Its maximum sample size is 34,380 while the median is 153.5. This confirms a deliberately wide synthetic size distribution, not a representative scholarly corpus.

Computed from the uploaded CSV:
- Spearman(evidence_weight, ground_truth_quality) = 0.9964378851.
- Spearman(h_index, ground_truth_quality) = 0.0543251532.

The first statistic is circular by construction; the second is a property of the synthetic generator, not a general validation of H-index.

## 2. Research-grounded design decisions

### 2.1 Evidence appraisal

- Keep appraisal design- and question-specific. Examples of established instruments include RoB 2 for randomized trials, ROBINS-I for non-randomized intervention studies, QUADAS-2 for diagnostic accuracy, PROBAST for prediction models, and AMSTAR 2 / ROBIS for systematic reviews.
- Preserve domain-level reviewer judgements, rationale and evidence IDs. Do not average domains into a universal quality number.
- Keep study design, population, intervention/exposure, comparator, outcome, timeframe, analysis method and estimand visible.
- Keep total sample size, analysed sample size, events, cluster count and effective sample size separate. For cluster designs, design effect and intra-cluster correlation can materially change effective information; do not infer these when absent.
- Prefer effect estimates and uncertainty intervals to p-value-only summaries. Do not compare interval widths across incompatible effect scales or outcomes.
- Keep retraction/correction status source-backed and time-stamped. A missing record is unknown, not proof of no retraction.
- H-index and FWCI remain optional bibliometric context only; never use them to rank claim truth or internal validity.

### 2.2 Paywall and access triage

A separate paywall queue is useful for discovery coverage. It must not be mixed with the scientific evidence rank. Store DOI and canonical bibliographic identity; snippet text/source URL/retrieval time/relevance rationale; provider and provider record ID; publisher, journal, authorship and affiliation as reported metadata, not owner; OA status, version, repository/publisher location, URL and license exactly as reported by that location; corresponding-author contact only when explicitly supplied by a trustworthy source; and access/rights decision with source and timestamp. Default to unknown / verify rights when ambiguous.

Crossref provides deposited scholarly metadata, including license and post-publication update fields; it does not itself grant access to full text. OpenAlex distinguishes primary and best open-access locations and tracks copy version and license. Unpaywall's API remains DOI-based, but its search endpoint was retired on 18 September 2026 in the current documentation; use OpenAlex search for discovery. Do not bypass paywalls, scrape restricted copies or infer TDM permission from a metadata hit. Use authorized institutional/publisher access or lawful OA copies.

### 2.3 Citation and fact attribution

Use an explicit provenance graph rather than a GBDT as the authority:
- claim → passage in current paper;
- passage → cited work/reference marker;
- cited work → primary source candidate;
- claim → primary-source evidence only after primary-source passage verification.

Represent edge type as direct_quote, paraphrase, secondary_citation, review_summary, primary_source_verified, primary_source_unavailable, or ambiguous. Retain exact text and locator at each hop. If the primary source cannot be retrieved and checked, label the claim as secondary-attributed or unresolved. A classifier may prioritize candidate links but cannot promote provenance status on its own.

### 2.4 Long-context synthesis

The Lost-in-the-Middle study shows position-sensitive retrieval degradation in long contexts. Formidable should not assume that a larger context window or more retrieved documents fixes this. Use immutable per-paper evidence cards with exact quote/source ID/page/section/design/population/outcome/effect/limitations; deterministic partitioning with DOI/cohort-aware deduplication; extraction per paper before cross-paper synthesis; a reduce stage that may only reference existing card IDs and must retain polarity, negation, uncertainty, subgroup, denominator, units, timeframe and limitations; contradiction and missingness ledgers; and a final source-ID validation pass with abstention when a statement cannot be reconstructed from cards.

Evaluate evidence position (beginning/middle/end), distractor density, document count, duplicated cohorts, reversed directions, double negation, conditional claims, subgroup swaps, unit changes, numeric swaps and missing limitations. A card-retention test is not a synthesis accuracy test.

### 2.5 Tables, charts and mathematical content

Do not route solely by a learned GBDT on synthetic features. Use a layout-aware pipeline with page coordinates and specialist extraction. Detect page regions and table/figure boundaries; preserve table cell coordinates, row/column headers, merged cells, footnotes and units; retain chart axes, scales, legend, series, uncertainty bars and panel identity; preserve equations and symbol definitions; attach every extracted value to page, bounding box, extraction method and confidence; compare extracted values to rendered page images and flag low-resolution, rotated, multi-page or ambiguous layouts for human review.

Measure detection, structure, cell content, numerical accuracy, semantic equivalence and end-to-end correctness separately. The 2026 KDD table-extraction benchmark emphasizes heterogeneous PDF end-to-end evaluation and uncertainty; routing accuracy alone is insufficient.

### 2.6 Reproducible discovery

For each search persist exact query, query normalization, provider, API version, filters, date/time, pagination, sort, retrieval parameters, corpus snapshot, returned IDs, deduplication rules, access state and software revision. Semantic retrieval should be repeatable from a frozen corpus and fixed configuration where possible; live provider changes must be recorded as a new snapshot, not silently described as the same search.

## 3. Implemented first slice

The new module src/sycophancy_search/evidence_integrity_profile.py adds design-to-appraisal-framework recommendations; separate total/analysed/effective sample-size fields and attrition warnings; H-index/FWCI as contextual-only metadata; p-value threshold-proximity flag without p-hacking accusation or score penalty; effect estimate and confidence-interval validation; source-backed retraction/correction status with source identity and timestamp checks; input attestations are not independently verified and do not trigger automatic exclusion; preservation of domain-level risk-of-bias judgements; corpus sample-size distribution summary that never reweights studies; and explicit universal_quality_score: null and evidence_weight: null.

The Scientific Assurance page now exposes this profile and corpus sample-size summary. It is an appraisal aid, not a scientific verdict or automatic inclusion decision.

## 4. Synthetic validation

The new test file tests/test_evidence_integrity_profile.py includes 18 deterministic tests, including 100 adversarial generated records. It covers no universal score invariant; bibliometric/sample-size/p-value non-weighting; p-value threshold caution; malformed counts, confidence intervals and non-finite values; verified versus unverified retraction; unknown post-publication status; design-specific framework recommendations; domain-level risk-of-bias preservation; cluster effective sample-size warning; and sample-size distribution behaviour.

Local isolated execution: **18 passed**. This is software-behaviour evidence only. It is not a real-paper benchmark and does not validate scientific accuracy.

## 5. Remaining gaps (intentionally not claimed as solved)

1. Independent expert-labelled evidence appraisal benchmark across study designs.
2. Framework-specific signalling-question forms and reviewer workflow for RoB 2, ROBINS-I, QUADAS-2, PROBAST, AMSTAR 2 / ROBIS.
3. Verified, time-stamped retraction/correction provider integration and conflicting-record resolution.
4. Safe provider-specific metadata client with status-aware retries, caching, rate limits, credential isolation and license provenance.
5. Primary-source citation graph and multi-hop attribution benchmark.
6. Real model-based synthesis benchmark with negation, conditionals, numerical and cohort adversaries.
7. PDF table/chart extraction adapters, coordinate provenance, visual review and human-ground-truth evaluation.
8. Frozen corpus/search snapshots and reproducible retrieval evaluation.
9. Human review and calibration of any model-generated risk-of-bias or extraction suggestion.

## 6. Research references

- Liu et al., Lost in the Middle: How Language Models Use Long Contexts, TACL 2024, DOI 10.1162/tacl_a_00638. https://aclanthology.org/2024.tacl-1.9/
- Crossref REST API documentation: https://www.crossref.org/documentation/retrieve-metadata/rest-api/
- Crossref access, rate limits and concurrency: https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/
- OpenAlex locations, version/license metadata and best-OA selection: https://help.openalex.org/data/locations/
- Unpaywall REST API and retired search endpoint notice: https://unpaywall.org/products/api
- Soric et al., Benchmarking Table Extraction from Heterogeneous Scientific PDF Documents, KDD 2026, DOI 10.1145/3770855.3817462. https://doi.org/10.1145/3770855.3817462

## 7. Release boundary

This work is an additive research branch stacked on the DOI-provenance repair branch. It does not merge, deploy, replace existing causal policies or alter any scientific acceptance threshold. Keep it separate until exact-head CI, review and integration compatibility checks pass.


Validation mirror branch: feature/evidence-integrity-appraisal-v1-2026-12-11. This branch carries the same implementation tree and exists to exercise the repository's feature/** push QA trigger; the stacked research PR remains #56.


## Validation refinement — 2026-12-11

The profile now validates events and cluster counts separately, flags attrition/exclusions without imposing a universal 50% threshold, recommends ROBINS-E for relevant observational exposure studies, and requires DOI-matched source identity plus timestamp for a retraction source attestation. The output explicitly labels the attestation as user/input-supplied and does not automatically exclude a paper. Added regression coverage for event-count bounds, DOI-mismatched retraction records and malformed risk-of-bias values. Local isolated suite: 15 passed, including the 100-record adversarial invariant loop. Exact-head GitHub QA remains queued/in progress; no CI pass is claimed.


## CI regression incident and correction — 2026-12-11

At combined PR #57 head 49444d9bf844a625667dcadc3d31a845d0c2440a, pull_request run 48730690537 failed the static-analysis job's compileall step because the test fixture contained a literal backslash-n sequence on line 11. The debugger classifier job passed; the failure was a test syntax issue, not a demonstrated production defect. Corrected in commit 7a0ced3051206d4543d054a54dd16b5367f3affb. The earlier run is not retried or counted as a pass. Current exact-head CI must be inspected independently. Local isolated logic suite: 15 passed; this does not replace the full repo matrix.


## Appraisal-tool and bibliometric scope refinement — 2026-12-11

- Clarified that AMSTAR 2 (methodological quality) and ROBIS (risk of bias) are complementary, not interchangeable, for systematic reviews.
- Clarified that RoB 2 is result-specific and has a cluster-randomized variant; non-randomized interventions use ROBINS-I, while non-randomized exposure studies may use ROBINS-E. Tool version/date must be recorded because ROBINS-I v2 guidance is still subject to revision.
- FWCI is described as field/year/document-type normalized citation attention, not internal validity; use cautiously for individual papers/small sets because outliers can dominate. H-index remains author-career context only.
- Added a regression asserting these bibliometric limitations are explicit. Local isolated suite: 16 passed, including the 100-record synthetic invariant loop.


## Held-out benchmark fixture regression — 2026-12-11

At exact head 9782835bfd90292b82004289273bb0cdfb5d50a4, push run 48731081746, Python 3.13 full regression reported 897 passed, 28 skipped and one failure. The failing test's synthetic claim fixtures omitted section and exact character offsets required by the strict PDF provenance validator. The production validator was correct; the fixtures were repaired in commit 795c44576b60e08b207d7afc4d0e19a43e2c29b9 by adding matching section and quote offsets. No production validation rule was relaxed. New exact-head CI is required; no full matrix pass is claimed. At inspection, static/security, app integration (43 tests), focused causal/Gatekeeper (91 tests), debugger classifier and package/wheel gates had passed; Python 3.11/3.12 and browser E2E were still running.


## Question-specific appraisal routing refinement — 2026-12-11

The first framework map assigned ROBINS-E to all cohort and case-control records. Review against the official ROBINS-E scope showed that the currently available full tool is for follow-up cohort studies of exposure effects; case-control variants are not assumed available. The profile now requires question_type for cohort records: exposure_effect → ROBINS-E follow-up cohort variant; intervention_effect → ROBINS-I; absent/other question → no automatic framework recommendation and a warning. Case-control records remain manual tool selection. Two regression tests cover the boundary. Local isolated suite: 18 passed, including the 100-record synthetic invariant loop. This is recommendation routing only, not a full signalling-question appraisal.
