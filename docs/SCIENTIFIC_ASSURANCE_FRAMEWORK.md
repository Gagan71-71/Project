# Formidable Scientific Assurance Framework

**Version:** 1.0  
**Implementation branch:** `feature/formidable-scientific-assurance-2026-12-11`  
**Parent candidate:** `fc9e8637004fa17dda70f569dcfc3cb05c9c5e05`  
**Status:** Software controls implemented; scientific performance remains unvalidated.

## Purpose

Formidable must not turn text extraction, model agreement, retrieval scores or a graph projection into scientific truth. This framework implements seven linked controls around the existing New Research, uploaded-PDF, evidence bundle, causal Gatekeeper and study-synthesis workflows.

## 1. Evidence integrity

- Every claim is checked against a supplied evidence ID and exact quotation.
- Uploaded-PDF eligibility requires DOI/source identity equality, exact quote, source SHA-256, matching page and section, and character offsets that slice back to the exact quote. Missing or inconsistent locators abstain. The uploader-supplied DOI is not externally verified; independent reviewers must confirm document identity.
- A quote is not accepted when its evidence ID is unknown, source hash mismatches or page locator conflicts.
- Evidence integrity proves provenance to the supplied bytes/text, not semantic correctness.
- Abstract-only material remains explicitly scoped as abstract-only. It cannot assert methods, results-table or full-text limitation review.

The existing causal ingestion and evidence-bundle schemas remain canonical; the new assurance policy is an additional deterministic gate, not a parallel extractor.

## 2. Causal discrimination

The policy separates causal/effect labels from association, null, hypothesis, reverse-direction and insufficient labels. It also respects contextual Gatekeeper hedging, negation and reverse-direction flags.

A claim can become **eligible for human scientific review**, never automatically scientifically confirmed. Gatekeeper is a contextual model review, not independent expert validation. No single evidence-tier or study-quality score is used as a universal causal strength metric.

Causal inference from observational data requires explicit estimands and assumptions; adjustment methods do not remove confounding automatically. See Hoffman et al. (2024/2025) and the 2025 observational causal inference primer.

## 3. Cross-study reasoning

Before comparing findings, Formidable records and aligns:
- estimand;
- population;
- exposure/intervention;
- comparator;
- outcome;
- outcome measurement;
- timeframe;
- analysis method.

Unknown fields remain unknown. Material differences block a direct-conflict label. Shared cohort IDs indicate dependence; distinct IDs are only a recorded independence signal, not proof that samples do not overlap. Existing study-level synthesis retains within-study disagreement and never treats passages as independent studies.

Pairwise confidence-interval checks remain explicitly approximate and are not a formal meta-analysis. A difference in statistical significance is not itself a difference in effects.

## 4. Abstention and decision transparency

The deterministic policy emits explicit abstention states for:
- association;
- null finding;
- hypothesis;
- hedged claim;
- negated claim;
- reverse direction;
- pending Gatekeeper;
- insufficient context;
- invalid provenance;
- abstract-only scope.

The policy never fabricates a scientific verdict. It explains the reason and preserves source references. The causal graph is a provenance-preserving projection, not causal discovery or proof.

## 5. Reproducibility

A content-addressed manifest captures:
- research question and ordered paper identities;
- abstract/document and passage hashes;
- evidence IDs, page and section locators;
- model/provider identifiers (without credentials);
- prompt hashes;
- analysis parameters;
- software versions, code revision and random seed when supplied.

The manifest hash is deterministic over inputs and configuration. Generated time is retained for audit but excluded from the content hash. The manifest documents replay conditions; it cannot guarantee bit-identical output from mutable hosted models or providers.

## 6. Autonomous engineering

The current CI suite remains responsible for focused causal and debugger tests, Python 3.11/3.12/3.13 regression, Streamlit integration, browser E2E, static/security checks and package/wheel smoke. The synthetic failure class is non-retryable and non-repairable.

The workflow responder is active for its configured source workflow only. Scheduled QA and event-triggered QA are software controls; they do not replace human approval before merge/deploy. Optional repair-agent execution is separately gated by configuration and credentials.

## 7. Independent scientific benchmarking

The new benchmark controls provide:
- deterministic DOI-grouped train/development/test split assignments;
- a DOI leakage audit;
- independent reviewer-label aggregation;
- unresolved-disagreement tracking and third-reviewer adjudication;
- Cohen's kappa when the data contain exactly two paired reviewers;
- per-class precision/recall/F1, macro-F1, accuracy and confusion matrix;
- false causal-upgrade rate, grounding error rates and optional Brier/ECE calibration.

Metrics are computed only from rows explicitly marked adjudicated. Synthetic fixtures remain tagged as synthetic and cannot be reported as scientific accuracy. Confidence calibration is omitted unless a consistently interpreted probability is supplied.

The held-out test set must be frozen before tuning. Numeric scientific thresholds are set after a blinded pilot establishes class prevalence and reviewer agreement, not tuned on the final test set. Comparative model-output evaluation is conducted through independent, blinded LLM adjudication using ChatGPT, Claude and Gemini. New human-labelled or human-adjudicated acceptance cases are not required for the current programme. Existing published benchmark annotations may be retained for conventional benchmark metrics, with their original provenance and split definitions preserved. Real-paper cases are labelled by the blinded LLM panel (`docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`; `LLM_JUDGED`) with disagreements documented. The reviewer-adjudication controls listed above remain available but are not a required gate.

## Literature and standards informing the design

1. **Cochrane Handbook, Chapter 14 — Completing Summary of Findings tables and grading certainty.** Requires transparent, outcome-specific certainty judgements and documents risk of bias, inconsistency, indirectness, imprecision and publication bias.  
   https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-14
2. **WHO, Guidance on evidence generation on new regimens for tuberculosis treatment (2025), GRADE discussion.** Describes certainty domains and risk-of-bias considerations, including confounding, selection, missing data, outcome measurement and selective reporting.  
   https://tbksp.who.int/sites/default/files/2025-04/9789240103627-eng.pdf
3. **ROBINS-I.** A design-specific framework for risk of bias in non-randomized studies of interventions; not a universal score for every study type.  
   https://www.bmj.com/content/355/bmj.i4919
4. **Cochrane RoB 2.** Risk-of-bias assessment for randomized trials.  
   https://www.cochrane.org/learn/courses-and-resources/cochrane-methodology/risk-bias/about-risk-bias-2-rob-2
5. **Hoffman et al. (2024; published in volume 25, 2025), A step-by-step guide to causal study design using real-world data.** Emphasizes causal question/estimand, directed acyclic graphs, bias, design, analysis and robustness.  
   https://link.springer.com/article/10.1007/s10742-024-00333-6
6. **Conducting descriptive epidemiology and causal inference studies using observational data: a 10-point primer (2025).** Highlights explicit assumptions, exchangeability, confounding and target-trial concepts.  
   https://pmc.ncbi.nlm.nih.gov/articles/PMC12009273/
7. **Data extraction and comparison for complex systematic reviews (2023).** Recommends independent extraction, frequent discrepancy comparison and documented adjudication.  
   https://link.springer.com/article/10.1186/s13643-023-02322-1
8. **Core GRADE 4 (2025).** Explains risk-of-bias and certainty judgements for non-randomized studies and why residual confounding matters.  
   https://www.bmj.com/content/389/bmj-2024-083864

## Acceptance boundaries

### Software acceptance
- Unit tests for evidence integrity, hash/locator mismatch, policy abstention, reviewer agreement, DOI leakage, appraisal validation, synthesis alignment and manifest tampering.
- AppTest navigation and manifest/benchmark workflows.
- Existing exact-head full regression, app, browser, static/security and package gates.

### Scientific acceptance
- Frozen DOI-held-out real-paper test set.
- Independent expert adjudication and reviewer-agreement report.
- Real-paper evidence/citation validation.
- Per-class accuracy, false causal-upgrade rate, calibration/uncertainty and domain breakdown.
- Error analysis and documented limitations.

**Current status:** implementation and synthetic/software tests are in progress on the feature branch. No real-paper scientific accuracy claim is made by this document.


## Independent reviewer and DOI integrity hardening — 2026-12-11

- DOI-held-out splits reject malformed DOI strings in addition to missing DOI values and audit canonical DOI leakage.
- Each primary reviewer must explicitly attest qualified-expert status, independence and conflict-of-interest disclosure. A disagreement can be resolved only by a distinct third reviewer who supplies the same attestations.
- Scientific acceptance eligibility requires real-adjudicated cases, valid frozen test-split DOI membership, at least two reviewers per case, recorded qualification, independence attestation and conflict-of-interest disclosure.
- Distinct reviewer IDs alone are not treated as proof of independence or expertise; the attestation is a protocol record, not external identity verification.


## Final scientific acceptance controls — 2026-12-11

Scientific acceptance eligibility now requires a real-adjudicated case set; every DOI in the frozen test split; at least two reviewers with recorded qualification, independence and conflict-of-interest disclosure attestations; a reviewer-agreement report; exact quote/evidence-ID/source-hash/page validation against supplied source passages; and complete confidence values for calibration. Distinct reviewer IDs are not proof of independence or expertise; attestations are recorded declarations, not external identity verification. Multi-reviewer agreement reports pairwise Cohen's kappa/observed agreement where overlap permits.


## Source-to-DOI identity binding — 2026-12-11

Benchmark evidence validation now also requires the source passage DOI to match the case DOI. A quote/hash match from a different paper cannot satisfy source-grounding acceptance. The DOI is checked alongside evidence ID, exact quotation, SHA-256 and page locator.


## 2026-12-11 — DOI-bound PDF provenance hardening

Uploaded-PDF eligibility requires valid, matching DOI identity on claim and source evidence, exact quote and source SHA-256, a matching positive page number, matching non-unknown section, and exact character offsets that slice to the quote. Missing or inconsistent provenance abstains. The uploaded-PDF UI's DOI is uploader-supplied metadata, not external verification; independent reviewers must confirm document identity. Abstract-only analysis remains separately scoped and does not imply page/offset or full-text review. New regressions cover missing/malformed/mismatched DOI, page, section and offsets. Exact-head CI is pending; no pass is claimed.


## 2026-12-11 — Evidence Integrity research and first implementation slice

- Audited the uploaded pipeline, both code versions, 100-row benchmark, paywall queue and report. The proposed universal score is rejected: the CSV target is constructed from substantially the same inputs/formula, producing Spearman 0.9964378851 with the score; this is circular synthetic agreement, not expert scientific validity.
- H-index and FWCI are bibliometric context only; sample size is contextual and design-dependent; a single p-value near .05 is not a p-hacking diagnosis. No universal evidence weight is emitted.
- Added a deterministic multidimensional profile with design-specific appraisal-framework recommendations, total/analysed/effective sample-size context, effect/CI validation, source-backed post-publication status, and domain-level reviewer risk-of-bias fields. Added a corpus size-distribution diagnostic that never reweights studies.
- Added Scientific Assurance UI access to the profile. Added 12 tests including 100 adversarial synthetic records. Local isolated run: 12 passed. Synthetic results are software evidence only, not scientific acceptance.
- Rejected uploaded v2 behaviour that forwards Elsevier/Wiley TDM tokens to Crossref/OpenAlex. Publisher credentials must be isolated to authorized endpoints. Paywall sample rows contain synthetic metadata and must not be represented as real contact/license information.
- Open research gaps: expert-labelled appraisal benchmark; framework-specific signalling questions; verified retraction feed; safe provider-specific metadata client; multi-hop primary-source attribution; semantic synthesis benchmark; PDF table/chart end-to-end extraction benchmark; frozen search snapshots; reviewer calibration.
- Branch: research/evidence-integrity-appraisal-v1-2026-12-11; exact-head CI and full integration validation remain pending. No merge/deployment or scientific accuracy claim.


## 2026-12-11 — Evidence Integrity validation refinement

The profile now keeps events and cluster count separate from total/analysed/effective sample size, flags attrition/exclusions without a universal cutoff, and maps relevant observational exposure studies to ROBINS-E. Post-publication status requires a DOI-matched source and timestamp for a complete input attestation; the attestation is explicitly not independent verification and does not automatically exclude the paper. Regression suite: 15 local passes including 100 synthetic records; no scientific accuracy claim.


## Appraisal framework and bibliometric interpretation — 2026-12-11

Tool selection is design- and question-specific: RoB 2 is result-specific for randomized trials and has a cluster-randomized variant; ROBINS-I is for non-randomized interventions; ROBINS-E is for non-randomized exposures; QUADAS-2 for diagnostic accuracy; PROBAST for prediction models. AMSTAR 2 (methodological quality) and ROBIS (risk of bias) are complementary, not interchangeable, for systematic reviews. Record the exact tool version/date; ROBINS-I v2 guidance has been revised and remains subject to change. H-index is author-career context, not study validity. FWCI is normalized citation attention, not internal validity, and should be interpreted cautiously for an individual paper or small set because outliers can dominate. Updated local software suite: 16 passing tests, including 100 synthetic records; no scientific accuracy claim.


## Question-specific appraisal routing — 2026-12-11

ROBINS-E is recommended only for follow-up cohort studies evaluating exposure effects. For a cohort study, require explicit question_type: exposure_effect selects the ROBINS-E follow-up cohort variant; intervention_effect selects ROBINS-I; absent/other question type abstains from automatic framework selection. Do not automatically assign ROBINS-E to case-control studies; manual tool selection is required because the case-control variant is not assumed available. This is only a framework recommendation, not a completed signalling-question appraisal. Local profile suite: 18 passing tests, including 100 adversarial synthetic records; no scientific accuracy claim.


## Dataset-level source and transformation provenance — 2026-12-12

Dataset provenance is a separate layer from paper/claim provenance. The new
`src/sycophancy_search/dataset_provenance.py` module provides a content-addressed
manifest for source snapshots, transformation events, record-level lineage and
the final dataset hash. It records source URI/provider, retrieval method and
timezone-aware timestamp, original filename/media type/size/hash, explicit
license-status and access-scope fields, code revision, parameter hash, input and
output hashes, record counts, exclusions and per-record source locators.

The verifier fails closed on missing or duplicate identifiers, malformed hashes,
credential-bearing source URLs, missing timezones, disconnected transformation
inputs, unlinked record lineage, inconsistent record counts and a final hash that
does not match the last transformation output. Secret-like metadata keys are
excluded from serialized manifests.

A valid manifest establishes integrity and traceability of the supplied records;
it does not establish source authenticity, license correctness, completeness of
operator disclosure, representativeness or scientific validity. Unknown license
and access states must remain explicitly unknown. This is additive to the
existing DOI-bound PDF and claim/evidence provenance path; it does not replace it.

See `docs/RESEARCH_INPUT_AUDIT_AND_DATASET_PROVENANCE.md` for the audit of the
uploaded Evidence Integrity and causal-engine research assets and the explicit
adoption/rejection decisions. The new dataset-provenance tests require fresh
exact-head CI; no pass is claimed before that run completes.

## 2026-12-12 — operational DOI-held-out adjudication dataset workflow

The new `benchmark/prepare_scientific_adjudication_dataset.py` provides three explicit stages:

1. `freeze`: DOI-grouped train/development/test assignment with a content-addressed, non-overwritable manifest.
2. `packet`: test-only reviewer packet export after checking split-manifest integrity, DOI identity, exact quote, source hash, page, section and character offsets. Model prediction, model confidence and system identity are excluded from the packet.
3. `evaluate`: validates two primary reviewer submissions, qualification/independence/COI attestations, distinct third-reviewer adjudication, held-out DOI membership, source provenance, reviewer agreement and confidence calibration. Unresolved or unreviewed test cases block scientific acceptance.

Templates and instructions live in `benchmark/scientific_assurance_dataset/`. They are empty intentionally; no real paper, label, reviewer or credential has been fabricated. Reviewer declarations are attestations and require external verification by the research owner.

A scoring defect was also corrected: cases resolved by a distinct third reviewer (`adjudicated_by_third_reviewer`) are now included in adjudicated metrics rather than silently excluded.
