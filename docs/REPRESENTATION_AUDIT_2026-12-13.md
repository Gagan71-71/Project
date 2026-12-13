# P3 — Dataset representation and skew audit

**Branch:** `feature/representation-audit-2026-12-13` (base `integration/formidable-roadmap-2026-12-13` @ 3ee9c66)
**Module:** `src/sycophancy_search/representation_audit.py` (I extended it; there is no parallel module)
**Tests:** `tests/test_representation_audit_synthetic.py` (204 synthetic cases) and the existing `tests/test_representation_audit.py` (10 cases, unchanged and passing)

> All validation in this document uses **synthetic engineering data**. It shows that the code computes what it claims to compute. It does **not** show that any real corpus is or is not representative.

## 1. Research basis

| Topic | Practice adopted | Source |
|---|---|---|
| Small-n proportion intervals | Wilson score interval. The Wald interval behaves erratically for small n and for p near 0 or 1, and Brown, Cai & DasGupta recommend Wilson (or Jeffreys) in its place. Every share and missing rate in the audit carries a Wilson 95% interval. | Brown, Cai & DasGupta (2001), *Interval Estimation for a Binomial Proportion*, Statistical Science 16(2):101–133, [doi:10.1214/ss/1009213286](https://www.doi.org/10.1214/SS/1009213286); Wilson (1927), JASA 22:209–212 |
| Concentration | Herfindahl–Hirschman index (sum of squared shares), normalised HHI, effective number of strata (1/HHI), and top-1 and top-3 shares. The flag threshold of HHI ≥ 0.18 is borrowed from the 1,800-point threshold in the 2023 US Merger Guidelines. | [FTC/DOJ Merger Guidelines fact sheet, 2023](https://www.ftc.gov/system/files/ftc_gov/pdf/Merger-Guidelines-Fact-Sheet-07-17-2023.pdf) ("restore a threshold of a post-merger 1,800 HHI"); Rhoades (1993), Fed. Res. Bull. 79:188 |
| Equity / representation dimensions | Place of residence, language, sex/gender, socioeconomic status and age are audited as reported study characteristics. They are never inferred. | O'Neill et al. (2014), PROGRESS-Plus, J Clin Epidemiol 67:56–64; [Cochrane MR000028 on equity in systematic reviews](https://www.doi.org/10.1002/14651858.mr000028.pub3) |
| Sex/gender reporting | Separate categories: "sex and gender reported", "sex only", "gender only" and "sex/gender conflated". | Heidari et al. (2016), SAGER guidelines, Res Integr Peer Rev 1:2, doi:10.1186/s41073-016-0007-6 |
| Dataset documentation | Denominators, missingness and collection skew are reported explicitly, never silently. | Gebru et al. (2021), *Datasheets for Datasets*, CACM 64(12):86–92, doi:10.1145/3458723 |
| Geographic skew | Reporting the geography of samples follows the WEIRD-sample critique. | Henrich, Heine & Norenzayan (2010), Behav Brain Sci 33:61–83 |
| Publication-bias signal | The share of positive findings is reported only as a screening signal. Formal funnel-plot asymmetry tests need effect sizes and at least 10 studies, so they are out of scope here. The positive share has been rising across disciplines. | [Sterne et al. (2011) BMJ 343:d4002](https://research.birmingham.ac.uk/en/publications/recommendations-for-examining-and-interpreting-funnel-plot-asymme); Fanelli (2012), Scientometrics 90:891–904 |
| Reweighting | Post-stratification is computed only toward a target population the caller states. A Kish effective sample size and design effect are reported with it. Empty or unmatched cells are refused, not extrapolated. | Kish (1965), *Survey Sampling*; Little (1993), JASA 88:1001–1012 |

## 2. Design

The design uses only the standard library (no numpy import) and stays backward compatible: existing keys (`records`, `observed`, `missing`, `missing_rate`, `groups[*].small_group_suppressed`, the "No automatic reweighting" limitation) are unchanged.

* **Dimensions:** `STANDARD_DIMENSIONS` holds 13 dimensions: discipline, geography, language, population, age, sex_gender_reporting, socioeconomic_context, study_design, year, venue, access_status, provider and finding_direction. Each one lists the record fields it reads. For example, geography reads `country` and `countries`, year reads `publication_year` and `publication_date`, provider reads `source`, `sources` and `providers`, and access_status reads `is_oa`. If no dimensions are passed, all 13 are audited.
* **Normalisation (`normalize_category`):** values go through NFKC, invisible-format-character removal, accent folding, case folding and whitespace collapsing. Per-dimension alias tables then apply (US/USA/U.S. → United States; México → Mexico; 中文 → Chinese; RCT → randomized controlled trial; gold/green → open). For categories not in a table, the most frequent supplied spelling is shown, with ties broken lexicographically so the result does not depend on record order.
* **Explicit categories:** `not reported` (missing tokens such as N/A, NR, unknown, empty), `invalid value` (unparseable year, nested object, non-finite number), `multiple` (a list-valued field, or several providers) and `conflicting metadata` (fields or duplicates that disagree). The invariant is `observed + missing + invalid == denominator`, reported per dimension as `denominator_check`.
* **Flags:** a dimension is flagged only when it has at least `min_n_for_flags` observed records (default 20). Below that it reports `flag_status = "insufficient_sample"`. The flags are:
  * vs. caller `reference_shares`: underrepresented when the Wilson upper bound is below the reference share, overrepresented when the lower bound is above it, and `expected_category_absent` when a reference category has no records.
  * with no reference: `underrepresented_vs_parity_heuristic` (Wilson upper bound < half the parity share). This is labelled a heuristic.
  * `highly_concentrated` (HHI ≥ 0.18), `single_stratum`, and `high_missingness` (≥ 50% by default).
* **Duplicates:** these are detected by normalised DOI, then id, then title, and are always reported. They are collapsed only when `deduplicate=True`. When duplicates disagree the record becomes `conflicting metadata`, but a duplicate may fill a value that its twin is missing.
* **`provider_coverage`:** multi-label coverage per provider, with a Wilson interval, a unique contribution (records only that provider returned) and a `single_provider_dependence` flag.
* **`finding_direction_signal`:** counts of positive, negative, null and mixed findings, the positive share with its Wilson interval, and two signals: `positive_share_exceeds_threshold` (lower bound > 0.8) and `no_null_or_negative_findings_reported`.
* **`representation_sensitivity`:** leave-one-source-out (dropping provider P removes only the records P alone returned) or leave-one-stratum-out (the `not reported` stratum is included). Each run reports the share shift per category, any change in the modal category, flags added or removed, and a `conclusion_shift` flag. The output gives `most_influential_group` and an overall `robust` verdict.
* **`request_reweighting`:** this is refused unless the caller supplies both a target population and a method in `APPROVED_REWEIGHTING_METHODS = {post_stratification}`, and the target is valid: shares in [0, 1] summing to 1, no empty target cells, and no sample categories missing from the target. When accepted, it returns the weights, the Kish effective sample size and `applied: False`. Records and audit outputs are never modified. `audit_representation` always reports `reweighting.status = "not_performed"`.
* **`build_representation_audit`:** a composite of the dimension audit, provider coverage, the publication-bias signal and the sensitivity runs (by default finding_direction × provider).

## 3. Synthetic test coverage (204 cases, all passing)

| Test type | Cases | What it covers |
|---|---:|---|
| Unit | 53 | Alias, unicode, missing-token and invalid-value normalisation; year parsing and binning |
| Edge / boundary | 12 | Empty corpus, single record, all missing, one stratum, flags at and below the threshold, n = 0 Wilson, empty lists, empty dimension list, default dimensions |
| Adversarial | 16 | Mixed-case aliases, unicode countries, duplicates (counted, collapsed, contradictory, filling missing values), contradictory fields, year vs. date conflicts, multi-country and multi-provider records, extreme concentration (97%), non-dict records, "null" findings, no sensitive-attribute inference |
| Property / invariant | 61 | Strata + missing + invalid = denominator (20 seeds × 9 dimensions); invariance to record order (10 seeds, full composite); order-invariant deduplication (5); no reweighting without a target and an approved method (5 refusal variants); the audit never reweights (5); inputs are never mutated (5); Wilson bounds (6); observed shares sum to 1 (5) |
| Statistical correctness | 21 | Wilson values against the closed form (8, e.g. 0/10 → upper 0.277533; 5/10 → 0.236593–0.763407; 81/263); HHI, normalised HHI, effective number and top shares (5); post-stratification weights and Kish ESS = 6.4; reference-based and parity flags; missing-rate interval; positive-share signal |
| Sensitivity | 4 | Leave-one-source-out finds the dominant provider; a balanced corpus is robust; leave-one-stratum-out includes `not reported`; flag removal is reported |
| Determinism | 5 | Repeated runs give identical JSON with `allow_nan=False`; tie ordering is stable |
| Integration | 5 | Composite sections; `engine.merge_records` output feeds provider coverage; `research_intelligence_workflows.representation_report` stays compatible; provider-dependence flag; duplicate detection by title and id |
| Failure modes | 21 | Invalid parameters raise (12); invalid Wilson counts; non-list records; identical sensitivity dimensions; reweighting refusals for unsafe targets (4) |
| Gap regressions | 6 | One test per gap in §4 |

## 4. Gaps found → root cause → fix

Each gap below was first seen as a symptom in a synthetic probe run before the fix.

| # | Symptom | Root cause (why) | Fix | Regression test |
|---|---|---|---|---|
| 1 | A sensitivity run reported `observed = 1` for a corpus containing one positive and one null finding. The null finding was counted as missing. | The generic missing-token list contains `"null"`, and it was checked before the dimension's own vocabulary. For finding direction, "null" is a substantive result, so null results (the very publication-bias signal being audited) disappeared into "not reported". | The dimension's alias vocabulary now takes precedence over the generic missing tokens. | `test_gap1_null_finding_direction_not_swallowed_by_missing_tokens`, `test_adversarial_null_finding_is_not_treated_as_missing` |
| 2 | `np.int64(2021)` years and `np.bool_` access flags were classed as `invalid value`, and `wilson_interval(np.int64(..))` raised `TypeError`. | Type checks used `isinstance(x, int)`, but numpy scalars (common in pandas-derived records) are not Python ints. | `_unwrap_scalar` converts numpy and pandas scalars with `.item()` without importing numpy. | `test_gap2_numpy_scalars_are_valid_values` |
| 3 | `"US​"` and `"﻿USA"` became separate strata from `"US"`. | NFKC does not remove zero-width or BOM format characters (Unicode category Cf). | Category Cf characters are stripped from both grouping keys and display labels. | `test_gap3_zero_width_characters_do_not_split_categories` |
| 4 | `age: 65.0` and `age: 65` were counted as two strata. | Floats were stringified with `str(65.0)`, which gives "65.0". | Integral floats are cast to int before stringifying. | `test_gap4_integral_float_and_int_are_one_category` |
| 5 | A record with `country="US"` and `countries=["US","UK"]` was labelled `conflicting metadata`. | Any two fields whose value sets differed were treated as contradictory, even when one was a subset of a list field. | Such a record is `multiple` when one list-valued field already contains every reported value, and `conflicting` otherwise. | `test_gap5_scalar_contained_in_list_field_is_multiple_not_conflicting` |
| 6 | `reference_shares={"year": {"2020-2024": ...}}` raised "not a reportable category". | The year parser accepted only single years and dates, not the audit's own bin labels, so a reference could not be stated in the audit's own units. | Aligned bin labels such as `YYYY-YYYY` (hyphen or en dash) are accepted. Misaligned spans are invalid. | `test_gap6_year_bin_labels_accepted_as_reference_categories` |

## 5. Limitations (honest)

* The audit can only describe metadata that is supplied. Missing demographics are never inferred, so a corpus with heavy missingness yields an audit with wide intervals and few conclusions.
* The parity heuristic and the 0.18 HHI threshold are borrowed conventions, not field-specific norms. Without caller `reference_shares`, an "underrepresented" flag means "small relative to the other observed strata", not "below the target population".
* The Wilson intervals assume independent records. Clustered corpora (many papers from one lab, consortium or dataset) will have intervals that are too narrow.
* The publication-bias signal is a crude screening heuristic. It cannot tell publication bias from retrieval bias, extraction error or true effects, and it does not replace funnel-plot or selection-model methods, which need effect sizes.
* The alias tables are small and English-centric. Unknown spellings are grouped only by case, accent and whitespace folding, not by translation (for example, "Allemagne" ≠ "Germany"). The ISO-like two-letter aliases ("in", "es", "de") can collide with other meanings in free-text fields.
* Year conflicts are detected only across bins. 2020 and 2021 fall in the same 5-year bin, so they do not conflict.
* Provider coverage, the publication-bias signal and the sensitivity runs use the records as supplied, even when `deduplicate=True` (this is stated in `supplementary_basis`).
* Only post-stratification is approved for reweighting. Raking and calibration toward multiple margins are not implemented, and the module never applies weights.
* All validation is synthetic. No real corpus has been audited for this document, and no accuracy or representativeness claim follows from it.

## 6. Defect fixes 2026-12-13

These fixes address DEFECT-8, DEFECT-9 and DEFECT-10 from `docs/INDEPENDENT_REVIEW_2026-12-13.md`. Their strict xfail markers in `tests/test_product_strength_cross_feature.py` are removed, and those tests now pass as written. New regressions are in `tests/test_representation_audit_defect_fixes.py`: 201 synthetic cases covering both directions. All fixtures are synthetic engineering data.

### DEFECT-8: "NA" (Namibia) counted as "not reported"

* **Root cause.**
  * Gap 1 was fixed by letting a dimension's alias table take precedence over the generic `_MISSING_TOKENS`, which made missing-token handling dimension-aware *in principle*.
  * The geography table only listed a handful of countries, so no collision was ever declared there.
  * The missing-token list was written as dimension-free "obvious" placeholders (`na`, `nr`). Nobody had cross-checked it against the code lists the dimensions actually use (ISO 3166-1 for geography, ISO 639 for language).
* **Fix.**
  * Geography: `NA`/`NAM` → Namibia and `NR`/`NRU` → Nauru. In geography the country code wins, so missing geography must be written `N/A`, `n.a.`, `not reported`, `unknown`, and so on.
  * Language: `no`/`nb`/`nn`/`nor`/`nob`/`nno`/`norsk` → Norwegian. These were not missing tokens, but would otherwise have formed a bare "no" stratum.
* **Decisions recorded in `MISSING_TOKEN_DECISIONS`:**
  * Language `na` (ISO 639-1 Nauruan) stays missing, because bare NA in a language column overwhelmingly means "not available".
  * `none`, `nil` and `nan` stay missing in every dimension, because they are serialisations of None/NaN.
  * Finding-direction `none` stays missing rather than being guessed as a null finding.
  * NA/NR outside geography stay missing.
* **Guard.** A test asserts that every alias/missing-token collision in any dimension is exactly the documented set, so a future alias cannot silently shadow (or unshadow) a missing token. A new limitation line states the NA/NR rule.
* **Tests:**
  * `test_d8_*`: codes recognised in any case and with whitespace, and genuine missing tokens still missing.
  * NA/NR stay missing in 8 other dimensions.
  * Norwegian codes are recognised, and language missing tokens are unchanged.
  * Audit counts, list-valued `countries`, reference-share absence flags, the reweighting target, and the limitation text.

### DEFECT-9: null and negative wording triggered `no_null_or_negative_findings_reported`

* **Root cause.**
  * Finding direction was normalised only by an exact-match alias table. Any unlisted phrasing ("null result", "no association", "negative result") became its own category.
  * `finding_direction_signal` counted only the canonical keys `negative` and `null`, and asserted "none reported" whenever those were zero. It ignored the other categories it could not interpret.
  * In short, the design failed open: unrecognised wording was treated as evidence of absence.
* **Fix.**
  * **Phrase classifier.** `classify_finding_direction_phrase` adds anchored whole-value phrase patterns, checked after the alias table, in this order: null (including negations such as "no positive effect", "not statistically significant", "failed to reach significance"), then negative, positive, mixed, and finally an explicit `ambiguous` category. `ambiguous` covers wording that names an effect without a direction, such as "significant", "an association was found", "trend toward significance" or "non-inferior".
  * **Unmatched wording.** Wording that matches no pattern keeps its own category. Neither `ambiguous` nor unmatched wording is ever counted as positive.
  * **Signal logic.** `no_null_or_negative_findings_reported` now fires only when no record has a negative or null value *and* every reported value is one of the four canonical directions. If any other value is present, the signal is `unclassified_finding_directions_present`.
  * **Non-positive counting.** A record counts as non-positive if any of its values is null or negative, so `["positive", "null"]` counts.
  * **New output fields:** `non_positive_records` and `unclassified_categories`.
* **Tests:**
  * `test_d9_*`: 27 null phrasings, 14 negative, 13 positive (which must stay positive), 8 mixed and 12 ambiguous, plus unrecognised wording.
  * Signal behaviour in both directions: wording blocks the signal; all-canonical positive or mixed still fires it.
  * List values, the positive share excluding ambiguous findings, and "none" staying missing.

### DEFECT-10: audit duplicate rule disagreed with systematic-review dedup

* **Root cause.**
  * The representation audit was built as a standalone module with its own `_identity`: lower-case DOI plus prefix strip, then id, then title only.
  * It was never reconciled with `systematic_review.deduplicate_records`, which already handles `%2F` decoding, trailing punctuation, title+year merging, DOI-less twins, and flagging (rather than merging) same-title/different-year pairs.
  * The result was two sources of truth, so an audit record count could differ from the PRISMA "records screened" for the same corpus.
* **Fix.**
  * **SR as the single identity source.** The audit now calls `systematic_review.deduplicate_records` (unchanged; `systematic_review.py` is not modified) and collapses exactly the clusters SR auto-merges.
  * **Uncertain pairs.** SR's uncertain pairs are reported in `duplicates.uncertain_duplicates` with `status: reported_not_collapsed`, together with SR's `identity_conflicts` and a `method` string.
  * **JSON-safe copies.** Records are passed to SR as JSON-safe copies: NaN/inf → None, sets sorted, other objects → repr. Pandas-style rows therefore cannot crash SR, and a NaN DOI is not an identity.
  * **Non-mapping records** are singletons.
  * **One deliberate, narrow extension.** Records with neither a DOI nor a title are outside SR's bibliographic identity rules, since SR merges them only when they are byte-identical. For those records alone, an exact supplied `record_id`/`id` also merges them. This keeps existing behaviour for id-only corpora and cannot contradict any SR merge or uncertain pair.
  * **Single SR run.** The dedup runs once per `audit_representation` call and is shared by `find_duplicates` and the collapse.
* **Tests:**
  * `test_d10_*`: pairwise parity with SR on 11 pairs, covering record count, redundant count and uncertain count. The pairs include trailing-dot, `%2F`, `doi:`/`www.doi.org` prefixes, DOI-less twins, different DOIs, same DOI with a conflicting title, punctuation-variant titles, and missing years.
  * The uncertain pair is reported and not collapsed.
  * Random-corpus parity with SR plus order invariance, using 6 seeds.
  * NaN and set values, NaN DOIs, and non-mapping records.
  * The id fallback applies only to unidentified records, and an id cannot override an SR year disagreement.
  * Inputs are not mutated, and the limitation text is present.
