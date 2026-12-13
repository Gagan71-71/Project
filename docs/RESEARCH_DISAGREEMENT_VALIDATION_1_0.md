# Research Disagreement Intelligence & Validation 1.0

## Scope
This is an additive analytical layer. It does not modify discovery, relevance scoring, ranking, deduplication, provider selection, or PRI/IASR. It compares structured study findings and checks comparability before classifying disagreement.

## Deterministic classifications
- `direct_conflict_candidate`: same recorded context, opposite positive/negative directions. This is only a candidate; full-text statistical adjudication is mandatory.
- `contextual_divergence`: a study context field differs (population, intervention, comparator, timeframe, or design).
- `not_comparable`: outcome or measurement differs.
- `insufficient_information`: key context or direction is missing.
- `convergent_findings`: comparable positive/negative direction matches.
- `same_direction_effect_size_difference`: same direction, different known magnitude.
- `mixed_or_null_vs_effect`: null versus effect; statistical significance is not treated as proof of absence.
- `mixed_or_ambiguous`: mixed or ambiguous direction.

## Synthetic adversarial suite
`benchmark/disagreement/synthetic_50_cases.json` contains 50 explicitly authored cases across eight categories. Each case has an expected label and rationale. Pytest parametrizes each case independently so the test report identifies the exact case that failed.

Coverage includes matched-context direction reversals; population, intervention, comparator, timeframe and design changes; outcome and measurement mismatch; missing dimensions; missing direction; convergent results; effect-size attenuation; null-vs-effect interpretation; and mixed findings.

Synthetic cases test deterministic policy logic. They do not establish real-world scientific accuracy or model generalization.

## Real-literature audit inventory
`benchmark/disagreement/real_literature_32_cases.json` contains all 32 displayed Table 2 rows (28 unique effects, with four effects split into two subgroup rows) transcribed from Table 2 of Klein et al. (2018), *Many Labs 2*. Each record contains the original estimate and 95% CI, pooled replication estimate and 95% CI, source DOI, and normalized direction note. The source reports 28 effects; four effect-specific subgroup splits are represented separately, producing 32 comparison rows.

The engine's `classify_effect_pair` applies conservative interval-based directional triage: original direction uncertain, replication interval includes zero, same-direction signal, or opposite-direction signal. All 32 rows are tested against that deterministic rule. This is a real-data source/table audit, not a full expert adjudication. It does not establish whether two estimates differ statistically from each other; a CI-overlap rule is not a formal test of difference. Original and replication study context also differs across samples/settings, so a directional mismatch is not automatically a causal or theoretical contradiction.

**Remaining scientific audit:** expert reviewers must inspect the original papers and study protocols, subgroup definitions, construct equivalence, effect-size metrics, multiplicity corrections, and uncertainty. The 30 cases are not represented as expert-verified gold labels.

## Known limitations / release gates
1. The current comparator uses structured fields supplied by the caller; it does not itself extract those fields from PDFs.
2. It does not calculate statistical incompatibility from effect estimates or confidence intervals.
3. It does not model multi-arm trials, multiple outcomes, dependent effect sizes, or meta-analytic heterogeneity.
4. It does not establish causality, publication bias, or study quality.
5. It does not yet use human-reviewed gold labels or measure inter-rater agreement.
6. Live LLM verifier tests require a configured endpoint and are not included in this deterministic suite.
7. Streamlit UI execution requires the application's dependencies; browser interaction is not validated in this build environment if Streamlit/Playwright are absent.

## Future requirement: dataset representation and skew audit
Recorded for a later milestone, not implemented here. The future audit must inspect discipline, geography, language, population, age, sex/gender reporting, socioeconomic status, study design, publication year, venue, positive/negative/null findings, access status, and provider/index coverage. It must report denominators, missingness, underrepresented strata, source concentration, and sensitivity of synthesis when strata are reweighted or excluded. It must not silently reweight findings or claim representativeness without a defined target population.

## Release principle
A test is marked PASS only when its explicit assertion passes. A source-link/schema check is not a scientific truth check. No benchmark result should be described as expert-verified unless independent expert adjudication has occurred and is documented.

## Validation extension: full-text/rights and statistical comparison
A follow-on audit tests a known sycophancy article: Ibrahim et al. (2026), Nature, DOI 10.1038/s41586-026-10410-0. The publisher explicitly declares CC BY 4.0. The local licence adapter normalises this to `CC-BY-4.0`, reports attribution and access-term conditions, escalates to `REVIEW` when third-party material is flagged, and returns `UNKNOWN_HOLD` for open-access status without an explicit licence. The publisher PDF viewer supplied selected page-labelled text passages; local PDF bytes were not downloaded, so this is not a complete local-PDF ingestion test. See `reports/article_audit/ARTICLE_AND_STATISTICAL_AUDIT_REPORT.md`.

A normal-approximation independent-estimate comparison with Benjamini-Hochberg correction was added for the 32 Many Labs 2 Table 2 rows. All 32 were computationally estimable under independence/same-metric assumptions; 15 had unadjusted p < .05 and 12 had BH q < .05. These are statistical screens, not contradiction ground truth or equivalence tests. Dependence, heterogeneity and construct validity remain separate review requirements.
