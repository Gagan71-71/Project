# Causal Evidence Intelligence — Benchmark and Test Protocol

**Status:** Protocol baseline; benchmark execution not yet performed  
**Specification:** `docs/CAUSAL_EVIDENCE_INTELLIGENCE_SPEC.md`  
**External expert-labelled validation:** `docs/EXPERT_LABELLED_VALIDATION.md` (SciFact, Yu 2019 causal language, TREC-COVID)  
**Comparative LLM-panel protocol:** `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`

> Evaluation policy (2026-12-17): the dated reviewer-attestation sections below describe the human-review tooling as built in `scientific_assurance.py`. That tooling is retained, but human adjudication is no longer a required gate for the current programme.

## 1. Evaluation objectives

Evaluate software correctness, evidence-grounding reliability and scientific interpretation as separate dimensions. Synthetic fixtures test known failure modes; claims about real-paper performance must cite published expert annotations (Track A, conventional metrics) or independent blinded LLM-panel adjudication (Track B, `LLM_JUDGED`). The two tracks are reported separately and never merged.

## 2. Annotation unit

The primary unit is a directional claim paired with one or more evidence spans from a paper. Store:
- question/claim and explicit direction;
- DOI or stable paper identity;
- evidence span text and source locator;
- relationship label;
- whether the passage supports, contradicts, is neutral or insufficient for the claim;
- study design and relevant population/intervention/comparator/outcome/timeframe;
- reported effect estimate and uncertainty, when available;
- limitations and risk-of-bias rationale;
- reviewer confidence and adjudication status.

Split train/development/test by DOI, not by passage. Keep multiple reports from overlapping cohorts grouped to avoid leakage.

## 3. Required synthetic test families

### Relationship semantics
- Explicit causal claim with a suitable design.
- Observational association incorrectly upgraded to causation.
- Mechanistic hypothesis presented as established fact.
- Reverse direction (A causes B versus B causes A).
- Negation and double negation.
- Null result versus evidence of equivalence.
- Prediction/temporal association versus intervention effect.
- Mediation, moderation and indirect effect.
- Confounding and alternative explanations.
- Causal language in title/abstract contradicted by limitations or methods.

### Statistical interpretation
- Statistically significant but trivial effect.
- Potentially meaningful estimate with wide confidence interval.
- Non-significant but imprecise result (not proof of no effect).
- Multiple comparisons and subgroup analysis.
- Absolute versus relative effect confusion.
- Incorrect units, baseline or denominator.
- Missing uncertainty interval or sample size.
- Threshold claims without a cited domain standard.

### Context and provenance
- Abstract-only input with unavailable methods/limitations.
- Local passage contradicted by another section.
- Exact quote mismatch or quote assembled from disjoint spans.
- Unknown/duplicated evidence IDs.
- Wrong page, section or source attribution.
- Prompt injection embedded in paper text.
- Fabricated DOI or paper identity.
- Two papers with overlapping cohorts.

### Cross-study synthesis
- Independent studies with opposing findings on the same estimand.
- Same direction with different effect magnitudes.
- Different populations or endpoints (not a direct contradiction).
- Different interventions/doses/timeframes.
- Strong observational evidence versus small randomized trial: no universal winner.
- Older large study versus newer improved-measurement study.
- Multiple passages from one paper versus independent studies.
- Systematic review and included primary studies (avoid double counting).

## 4. Counterfactual pair testing

Create paired examples differing in exactly one material feature:
- causal verb ↔ association verb;
- A→B ↔ B→A;
- positive ↔ negative polarity;
- statistically significant ↔ non-significant;
- narrow ↔ wide confidence interval;
- human ↔ animal/in-vitro population;
- primary outcome ↔ exploratory subgroup;
- full-text context ↔ abstract-only context;
- randomized ↔ observational design;
- valid ↔ altered quotation.

Expected output changes must be specified before model execution. Preserve all other text to isolate the tested feature.

## 5. Metrics

### Extraction and classification
- Macro-F1 and per-class precision/recall for relationship type.
- Direction accuracy.
- Support/contradiction/neutral/insufficient macro-F1.
- Field-level exact/acceptable-match accuracy for population, intervention, comparator, outcome, timeframe and design.

### Grounding
- Evidence-ID precision and recall.
- Exact-span match / overlap.
- Unsupported-claim rate.
- Source-locator accuracy.
- Invalid citation acceptance rate (target: zero in deterministic validation tests).

### Scientific safety
- False causal upgrade rate: association/hypothesis classified as supported causation.
- False causal rejection rate: defensible causal evidence rejected.
- Null/equivalence confusion rate.
- Reverse-direction error rate.
- Overconfidence and abstention quality.
- Risk/coverage curves and calibration (Brier score / ECE only when confidence semantics and sample size support their use).

### Contradiction resolution
- Claim-alignment accuracy.
- True contradiction versus heterogeneity classification.
- Independent-study counting accuracy.
- Synthesis agreement with adjudicated reviewer conclusion.
- Correct retention of mixed/insufficient outcomes.

### Operational
- End-to-end latency, model calls, token usage and cost per question.
- Failure rate, retries, timeouts and malformed output rate.
- Memory/CPU use for local extraction and retrieval.

## 6. Adjudication

Comparative model-output evaluation is conducted through independent, blinded LLM adjudication using ChatGPT, Claude and Gemini. New human-labelled or human-adjudicated acceptance cases are not required for the current programme. Existing published benchmark annotations may be retained for conventional benchmark metrics, with their original provenance and split definitions preserved.

- Follow `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`: ChatGPT, Claude and Gemini judges; no model judges its own output; at least two non-self judgements per item.
- Blind judges to system identity and generated verdict.
- Mark large or safety-critical disagreements DISPUTED; do not average them away.
- Report per-judge results, an appropriate multi-rater agreement statistic, class prevalence and adjudicated coverage.
- Record judge model IDs, versions and prompts. Label every result `LLM_JUDGED`.
- Do not label a result "gold" until adjudication and provenance checks are complete.
- Freeze the held-out test set and do not tune prompts/policies against it.

## 7. Baselines and external comparison

Compare:
1. Existing lexical/evidence-intelligence baseline.
2. New causal workflow.
3. A fixed open scientific NLI/claim-verification baseline where suitable.
4. External tools only where terms, access and comparable input/export permit.

Use the same questions and candidate papers where possible. Distinguish tool-native corpus coverage from ranking/interpretation quality. Report unavailable full texts and differences in evidence access. Do not infer that a platform lacks a feature from absence of a public description.

## 8. Release gates

### Software gate
- All schema, provenance, policy, unit and integration tests pass.
- Existing regression suite and browser workflows pass.
- Security and dependency scans have no unresolved release-blocking findings.

### Scientific gate
- Thresholds for false causal upgrades, false rejection, direction accuracy, evidence grounding and contradiction classification are preregistered after the pilot.
- Held-out evaluation is independently adjudicated: against published annotations (Track A) or by the blinded LLM panel (Track B, `LLM_JUDGED`), reported separately.
- Confidence is calibrated or not displayed as a probability.
- Results include uncertainty intervals and per-domain breakdowns.
- Failure analysis and limitations are published with the report.

A green software gate does not imply a green scientific gate. A synthetic benchmark pass is not real-world scientific validation.

## 9. Evidence status

At document creation, this protocol is specified but no new causal benchmark has been executed. Existing evidence-intelligence fixtures and historical validation results are not relabelled as causal-engine validation.


## 8. Causal graph and linguistic adversarial evaluation (V1)

The graph projection must be evaluated separately from scientific correctness.

### Graph integrity metrics
- Provenance completeness: proportion of accepted edges with paper ID, evidence ID, exact quotation and source hash.
- Unsupported-edge rate: accepted edges without an exact source span (target: 0).
- Ineligible-edge rate: pending, failed, unreviewed, hedged, negated or reverse-ambiguous claims entering the causal edge set (target: 0).
- Relationship leakage: association/null/hypothesis edges traversed as causal by default (target: 0).
- Determinism: identical source claims and schema version produce byte-identical canonical graph JSON.
- Path evidence completeness: every returned path edge resolves to a retained claim and source passage.

### Linguistic adversarial slices
Freeze a labelled set (published annotations where available, otherwise blinded LLM-panel labels recorded as `LLM_JUDGED`) covering positive causation, negation, double negation, litotes, association, null findings, hypothesis, reverse causality, bidirectionality, subgroup-only claims, mediation, moderation, conditional effects and causal language in limitations. Report per-class precision/recall and confusion matrix. Do not use synthetic pass rates as estimates of real-world scientific accuracy.

### Retrieval evaluation
Compare baseline lexical/semantic retrieval against hybrid retrieval with graph expansion using frozen questions and DOI-held-out papers. Report Recall@10, Precision@10, nDCG@10, MRR, evidence-span precision, unsupported path rate and direction accuracy. Use blinded relevance and proposition annotations; keep unjudged records distinct from irrelevant records.

### Scientific review
The blinded LLM panel adjudicates the real-paper subset (`LLM_JUDGED`), with disputed cases reported. Report inter-judge agreement and confidence intervals. Freeze thresholds before evaluating the final build.


## 9. Executable assurance implementation (2026-12-11)

The application implements the protocol helpers in `src/sycophancy_search/scientific_assurance.py`. They are library functions; the Research Quality Check page that exposed them was removed on 2026-12-25:
- `assign_doi_heldout_splits` canonicalizes DOI identities and assigns every record for a DOI to one deterministic split; records without DOI are rejected.
- `validate_doi_split_leakage` verifies that a canonical DOI does not appear in more than one split.
- `adjudicate_reviewer_labels` requires at least two distinct reviewer IDs, preserves disagreements, supports a third-reviewer decision and reports Cohen's kappa for two paired reviewers.
- `evaluate_adjudicated_cases` excludes pending/unadjudicated labels, reports per-class metrics and false causal upgrades, and computes optional Brier/ECE only when probability-like confidence values are supplied.
- A result is eligible to be labelled a DOI-held-out scientific test result only when every real-adjudicated case has a DOI assigned to the frozen test split and at least two reviewers are recorded. Otherwise it is explicitly a pilot/non-held-out evaluation.
- The PDF causal workflow now displays deterministic provenance and abstention policy output. It distinguishes full-text availability from human full-text review and does not present model review as independent expert validation.

These controls support an evaluation process; they do not provide a real-paper gold set or prove the system's accuracy. The held-out test set must be frozen before tuning.


## Independent reviewer and DOI integrity hardening — 2026-12-11

- DOI-held-out splits reject malformed DOI strings in addition to missing DOI values and audit canonical DOI leakage.
- Each primary reviewer must explicitly attest qualified-expert status, independence and conflict-of-interest disclosure. A disagreement can be resolved only by a distinct third reviewer who supplies the same attestations.
- Scientific acceptance eligibility requires real-adjudicated cases, valid frozen test-split DOI membership, at least two reviewers per case, recorded qualification, independence attestation and conflict-of-interest disclosure.
- Distinct reviewer IDs alone are not treated as proof of independence or expertise; the attestation is a protocol record, not external identity verification.


## Evidence and reviewer acceptance controls — 2026-12-11

The evaluator now validates each benchmark case's evidence ID, exact quote, SHA-256 and page locator against supplied source passage records. Held-out scientific acceptance requires frozen DOI test membership, complete source grounding, a reviewer adjudication record with two or more attested reviewers, reported reviewer agreement, and complete probability-like confidence values for calibration. If any condition is missing, results remain pilot/non-accepted.


## Source identity gate — 2026-12-11

For each DOI-held-out real-paper benchmark case, every supplied source passage must carry the same canonical DOI as the case. Evidence IDs, exact quotations, source SHA-256 and page locators are checked against the passage record. A valid quotation or hash from a different paper is a provenance failure. Reviewer agreement and complete probability-like confidence coverage are required before scientific acceptance eligibility is reported.


## 2026-12-11 — DOI-bound PDF provenance hardening

Uploaded-PDF eligibility requires valid, matching DOI identity on claim and source evidence, exact quote and source SHA-256, a matching positive page number, matching non-unknown section, and exact character offsets that slice to the quote. Missing or inconsistent provenance abstains. The uploaded-PDF UI's DOI is uploader-supplied metadata, not external verification; independent reviewers must confirm document identity. Abstract-only analysis remains separately scoped and does not imply page/offset or full-text review. New regressions cover missing/malformed/mismatched DOI, page, section and offsets. Exact-head CI is pending; no pass is claimed.


## Evidence Integrity appraisal benchmark extension — 2026-12-11

Do not use the supplied universal weighted score as a target label: the uploaded synthetic benchmark constructs ground_truth_quality from nearly the same inputs as evidence_weight (observed Spearman 0.9964378851 on the uploaded CSV), so the high correlation is circular. H-index/FWCI, sample size and a single p-value must not be treated as claim-level validity weights. Add independent reviewer labels by study design and preserve framework-specific risk-of-bias domains. Synthetic test families must independently vary design, sample size, attrition, events, clustering/effective N, effect estimates/CI, missingness, preregistration, selective reporting and verified post-publication status. Split by DOI and cohort; never split passages from the same work across folds. Synthetic cases test code invariants only; scientific accuracy requires a frozen, real-paper, independently adjudicated gold set.

The new Evidence Integrity Profile is a deterministic descriptive layer. It returns no universal quality score or evidence weight. It flags malformed records, preserves separate sample-size and effect-precision fields, treats H-index/FWCI as bibliometric context, treats p-value threshold proximity as a review cue rather than p-hacking proof, and requires a source to mark a retraction as verified. It does not replace RoB 2, ROBINS-I, QUADAS-2, PROBAST, AMSTAR 2 or ROBIS appraisal workflows.


## 2026-12-11 — Evidence Integrity validation refinement

The profile now keeps events and cluster count separate from total/analysed/effective sample size, flags attrition/exclusions without a universal cutoff, and maps relevant observational exposure studies to ROBINS-E. Post-publication status requires a DOI-matched source and timestamp for a complete input attestation; the attestation is explicitly not independent verification and does not automatically exclude the paper. Regression suite: 15 local passes including 100 synthetic records; no scientific accuracy claim.


## Appraisal framework and bibliometric interpretation — 2026-12-11

Tool selection is design- and question-specific: RoB 2 is result-specific for randomized trials and has a cluster-randomized variant; ROBINS-I is for non-randomized interventions; ROBINS-E is for non-randomized exposures; QUADAS-2 for diagnostic accuracy; PROBAST for prediction models. AMSTAR 2 (methodological quality) and ROBIS (risk of bias) are complementary, not interchangeable, for systematic reviews. Record the exact tool version/date; ROBINS-I v2 guidance has been revised and remains subject to change. H-index is author-career context, not study validity. FWCI is normalized citation attention, not internal validity, and should be interpreted cautiously for an individual paper or small set because outliers can dominate. Updated local software suite: 16 passing tests, including 100 synthetic records; no scientific accuracy claim.


## Question-specific appraisal routing — 2026-12-11

ROBINS-E is recommended only for follow-up cohort studies evaluating exposure effects. For a cohort study, require explicit question_type: exposure_effect selects the ROBINS-E follow-up cohort variant; intervention_effect selects ROBINS-I; absent/other question type abstains from automatic framework selection. Do not automatically assign ROBINS-E to case-control studies; manual tool selection is required because the case-control variant is not assumed available. This is only a framework recommendation, not a completed signalling-question appraisal. Local profile suite: 18 passing tests, including 100 adversarial synthetic records; no scientific accuracy claim.
