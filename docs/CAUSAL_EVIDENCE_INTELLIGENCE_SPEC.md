# Causal Evidence Intelligence — Product and Technical Specification

**Status:** Proposed implementation baseline  
**Created:** 2026-12-08  
**Target branch:** `feature/causal-evidence-intelligence-2026-12-08`  
**Parent:** PR #15 head `879e6faa4ec05c9c7a5b8f3f57f743b03c583de5`

## 1. Objective

Add an integrated capability that evaluates whether a scientific paper's supplied evidence supports a stated relationship, distinguishes causal claims from associations and hypotheses, preserves limitations, and compares conflicting findings across independent studies.

This is an evidence-assessment system, not a causal-discovery oracle. An LLM cannot establish causality by itself. The system must report what the study design and supplied evidence justify, preserve uncertainty, and abstain when essential information is missing.

## 2. Existing implementation to reuse

The codebase already contains:
- `evidence_pipeline.py`: PDF/page extraction, source-field chunking, optional semantic/TF-IDF candidate retrieval, and evidence-ID validation.
- `evidence_intelligence.py`: passage-level support/contradiction/neutral/insufficient classifications, evidence provenance, abstention, and paper-level aggregation safeguards.
- `verifier.py` and model orchestration: existing model adapter foundations.
- `disagreement_engine.py`: two-paper evidence comparison foundations.
- Existing evidence-intelligence tests and seven fixture categories, including causal overreach, population mismatch and cross-study conflict.

These are foundations. The current evidence classifier is not a calibrated causal inference model, the model-reported confidence is not calibrated, and the current contradiction flow is not a complete study-level causal synthesis system.

## 3. Product requirements

### CR-01 — Explicit relationship classification
Each extracted relationship must use one of:
- `direct_causal_claim`: the paper explicitly claims an intervention/exposure causes an outcome.
- `causal_effect_estimate`: a study estimates an intervention/exposure effect under a stated design/assumption set.
- `association`: variables are related, without a supported causal interpretation.
- `mechanistic_hypothesis`: a proposed biological/technical/social mechanism not established by the supplied evidence.
- `negative_or_null_finding`: evidence reports no effect or no detectable association, retaining the tested outcome and uncertainty.
- `reverse_direction`: the paper describes the reverse direction from the user's requested relationship.
- `unclear_or_insufficient`: relationship direction or evidential meaning cannot be established.

Do not infer causality from words such as "effect", "impact", "predicts", "drives", "linked", or "associated" alone. Interpret the study design, methods, analysis and limitations.

### CR-02 — Atomic relationship representation
Represent each claim with:
- subject/exposure/intervention;
- relationship predicate and direction;
- outcome;
- population/setting;
- comparator/reference condition;
- timeframe;
- measured endpoint;
- effect estimate and units, if reported;
- uncertainty interval and p-value, if reported;
- study design and analysis method;
- evidence IDs and exact source spans;
- causal assumptions/identification strategy stated by authors;
- alternative explanations/confounders;
- limitations and caveats;
- extraction status and unresolved fields.

Unknown values must be null/unknown, never guessed.

### CR-03 — Contextual verification packet
For each candidate claim, assemble:
1. local passage and exact evidence span;
2. surrounding context;
3. abstract/conclusion context;
4. relevant methods and results passages;
5. limitations and funding/conflict disclosures where available;
6. study metadata and design;
7. source identity, DOI, page/section/character offsets and content digest.

A local sentence must not be interpreted independently when another section materially qualifies it. Missing full text must be disclosed; abstract-only analysis cannot claim to have checked buried limitations.

### CR-04 — Conservative evidence gatekeeper
A verifier may classify the passage relation, but deterministic policy code must:
- validate schema, allowed labels and source evidence IDs;
- verify exact quoted spans against the supplied source;
- prevent cross-passage attribution;
- preserve unresolved and conflicting findings;
- downgrade or abstain when required context is unavailable;
- never turn a model's numeric confidence into a calibrated probability;
- never equate a study-quality score with causal truth.

The verifier must provide a concise rationale tied to cited evidence. A second model critic can be evaluated as an optional disagreement detector, but agreement between two LLMs is not independent scientific validation.

### CR-05 — Study appraisal, not a universal quality leaderboard
Do not implement the transcript's proposed 19-point score or a universal sample-size/geography/RCT ranking as a scientific truth score.

Appraisal must be question- and design-specific. Capture factual study characteristics separately from risk-of-bias judgements. Use established instruments only where their scope fits (for example, RoB 2 for randomized trials, ROBINS-I for non-randomized intervention studies, QUADAS-2 for diagnostic accuracy, and AMSTAR 2 for systematic reviews). Do not mechanically apply one instrument to every design.

At minimum assess, where applicable:
- selection and confounding;
- randomization/allocation and deviations from intervention;
- missing data and attrition;
- outcome measurement and selective reporting;
- temporal ordering and reverse causation;
- exposure/intervention definition;
- comparator validity;
- population representativeness and transportability;
- preregistration/replication/external validation;
- effect magnitude, uncertainty and practical/clinical importance.

Sample size, geography, recency, p-value or study label alone must never determine which paper wins.

### CR-06 — Domain calibration
Domain-specific thresholds must be backed by cited guidelines, validated minimal important differences, measurement standards or expert-adjudicated data. Store the domain, outcome, population, threshold source, version and effective date. A generic "5% rule" is prohibited.

If no validated threshold exists, show the effect estimate and uncertainty without inventing a meaningfulness cutoff.

### CR-07 — Study-level contradiction resolution
Compare independent studies only after claim alignment on exposure, outcome, population, comparator, timeframe and estimand. Distinguish:
- true directional contradiction;
- different populations or settings;
- different outcomes/endpoints;
- different intervention doses/exposures;
- different follow-up periods;
- methodological/risk-of-bias differences;
- imprecision/underpowered evidence;
- compatible findings with different magnitudes;
- unresolved conflict.

Multiple passages from one paper must not count as independent studies. Avoid double-counting overlapping cohorts and duplicate publications.

### CR-08 — Researcher-facing output
For every conclusion show:
- relationship classification and direction;
- conclusion: supported, contradicted, mixed, partially supported or insufficient;
- what the evidence establishes and does not establish;
- supporting and contradicting studies;
- study design and key appraisal concerns;
- population/outcome/timeframe caveats;
- exact traceable evidence;
- missing information and abstention reasons;
- model and policy versions.

Do not present a single opaque "causal strength" score.

## 4. Proposed processing architecture

1. **Claim normalizer:** converts the research question into an explicit directional estimand/relationship template.
2. **Evidence candidate retrieval:** reuses existing retrievers; retrieval scores only select candidate passages.
3. **Structured extractor:** extracts atomic claims and study characteristics with source spans.
4. **Context assembler / Global Anchor:** retrieves abstract, methods, results, limitations and surrounding passages from the same source.
5. **Causal relationship verifier:** classifies relationship type, direction, design support, caveats and unresolved assumptions.
6. **Deterministic evidence policy:** validates provenance, schema, source spans and conservative status transitions.
7. **Design-specific appraisal:** applies the appropriate appraisal workflow or records not-applicable/unknown.
8. **Study alignment and contradiction resolver:** groups comparable claims and distinguishes contradiction from heterogeneity.
9. **Synthesis renderer:** generates a traceable, uncertainty-aware evidence report.
10. **Human review and feedback:** captures adjudications without silently overwriting raw model outputs.

Integrate with `EvidenceIntelligence` and existing evidence persistence. Do not fork or replace the current evidence engine.

## 5. Data model and versioning

Use versioned, strict JSON-compatible schemas. Proposed top-level records:
- `CausalQuestion`
- `StudyProfile`
- `RelationshipClaim`
- `EvidenceSpan`
- `CausalAssessment`
- `StudyAppraisal`
- `AlignedClaimGroup`
- `ContradictionAssessment`
- `SynthesisReport`

Every generated record stores schema version, extractor/verifier identifier, prompt/policy version, timestamp, source digest, and review status. Preserve raw extraction and adjudicated/corrected records separately.

## 6. Non-functional and safety requirements

- Provider and paper content are untrusted data, never instructions.
- No paywall bypass or unauthorized full-text acquisition.
- Send only necessary, bounded evidence to configured model endpoints.
- Keep API credentials out of prompts, logs, reports and autonomous workspace copies.
- Model output is untrusted until validated.
- Deterministic fallback must abstain rather than fabricate causal interpretation.
- The existing local single-user security boundary remains; no multi-tenant claims.
- Expensive multi-stage analysis is opt-in and reports latency/token/cost where available.

## 7. Acceptance criteria

A feature increment is accepted only when:
1. Existing evidence APIs and UI behavior remain backward compatible.
2. All structured outputs validate against versioned schemas.
3. Every asserted relationship maps to known source spans and valid evidence IDs.
4. Reverse direction, negation, correlation, null findings and missing context are distinguished in counterfactual tests.
5. Abstract-only inputs never claim full-paper limitation review.
6. No universal study-quality score or arbitrary domain threshold drives conclusions.
7. Same-paper passages and overlapping cohorts are not counted as independent evidence.
8. Conflicts are retained; the system can return mixed or insufficient rather than forcing a winner.
9. New unit, integration, adversarial and regression tests pass.
10. Independent expert benchmark results are reported separately from software test results.
11. Performance and cost are measured on a frozen evaluation workload.
12. Existing full regression and CI pass on the feature branch.

Numeric scientific acceptance thresholds are to be frozen only after a blinded pilot round (published annotations and/or blinded LLM-panel labels, reported separately) establishes class prevalence and judge agreement. Thresholds must not be tuned on the final held-out test set.

## 8. Delivery phases

- **Phase 0 — Baseline and specification:** inspect current contracts, freeze scope, map existing modules and establish the benchmark protocol.
- **Phase 1 — Relationship schema and deterministic validation:** typed records, source spans, direction, relationship type, null/unknown semantics and policy tests.
- **Phase 2 — Context packet and extractor/verifier integration:** section-aware context, structured extraction and abstention.
- **Phase 3 — Study appraisal and claim alignment:** design-specific appraisal, comparability checks and cohort deduplication.
- **Phase 4 — Contradiction synthesis:** study-level grouping, conflict taxonomy and traceable report.
- **Phase 5 — Independent evaluation:** expert-labelled real papers, adversarial pairs, calibration, external comparison and release review.

## 9. Explicit non-goals

- Proving causation from text alone.
- Replacing domain experts, systematic reviewers or causal inference methods.
- Treating LLM consensus as ground truth.
- Treating p-values, sample size, geography, recency or RCT labels as universal quality scores.
- Claiming complete literature coverage.
- Claiming superiority over Elicit, Consensus or Scopus before a fair independent benchmark.
- Automatically discarding papers because a particular claim is weak; preserve the paper and qualify the claim.
