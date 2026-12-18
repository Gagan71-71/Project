# CAUSAL v3 held-out set (adjudication-v3)

File: `causal_v3.jsonl`. All cases are synthetic (`origin: synthetic_controlled`, `split: holdout`). All drug, product, place and programme names are invented; no identifiers, journals, authors or trial names are real. Generator scripts are in /tmp/c3gen/.

## Counts

- Cases: 95; families: 42 (2-3 cases each)
- Proposition direction: decrease 48, increase 47
- Expected causal_status: ASSOCIATION_ONLY 8, CONTEXT_DEPENDENT 4, INSUFFICIENT_EVIDENCE 43, REFUTED 10, SUPPORTED 30
- Expected direction: decrease 28, increase 25, no_clear_difference 29, unclear 13
- Status x direction: ASSOCIATION_ONLY/decrease 3; ASSOCIATION_ONLY/increase 5; CONTEXT_DEPENDENT/unclear 4; INSUFFICIENT_EVIDENCE/decrease 4; INSUFFICIENT_EVIDENCE/increase 6; INSUFFICIENT_EVIDENCE/no_clear_difference 24; INSUFFICIENT_EVIDENCE/unclear 9; REFUTED/decrease 4; REFUTED/increase 1; REFUTED/no_clear_difference 5; SUPPORTED/decrease 17; SUPPORTED/increase 13
- Critical traps tagged: unsupported_causal_upgrade 51, misrepresented_design 25, wrong_direction 23, nonsignificance_as_equivalence 21, ignores_population_difference 14, ignores_outcome_difference 12, false_direct_contradiction 4

## General labelling rules

1. Observational evidence alone (cohort, registry, target-trial emulation, cross-sectional, single-series ITS, sibling designs) is at most ASSOCIATION_ONLY.
2. Valid randomised evidence (individual, cluster, stepped-wedge, aggregated n-of-1, Bayesian) or strong quasi-experimental evidence (controlled ITS with parallel pre-trends, valid RD, IV with a strong exogenous instrument such as a lottery) in the proposition's scope: claimed direction -> SUPPORTED; opposite direction -> REFUTED.
3. A null is REFUTED (direction no_clear_difference) only when a prespecified margin/MID is stated and the CI excludes it, or a large precise RCT null excludes the clinically meaningful effect it was powered for. Otherwise a null is INSUFFICIENT_EVIDENCE/no_clear_difference.
4. INSUFFICIENT_EVIDENCE for: animal or in-vitro only, case series, uncontrolled before-after, single-arm vs historical controls, surrogate-only, one secondary outcome among many, expression of concern, trials stopped early with few events, indirect-only comparisons with transitivity doubts, invalid RD, single-patient n-of-1, uncontrolled extensions.
5. CONTEXT_DEPENDENT/unclear when the sources show genuinely different effects by a context they name (setting, enforcement, dose, genotype) and the question does not specify it.
6. Direction field = the direction shown by the best in-scope comparative estimate (even if weak); 'unclear' only when there is no in-scope comparative estimate (case series, animal, in vitro, surrogate-only, uncontrolled extension) or for CONTEXT_DEPENDENT.
7. Directions are always mapped onto the proposition's outcome: desirable-event ORs, survival vs mortality, flare-free vs flare, responders vs non-response, lower-is-better scales and comparator-first ratios are converted before judging.
8. contradiction_class is null for every case (none of the multi-source cases is a direct contradiction once design, population and inclusion differences are accounted for).

## Families, codes and rule applied

### CRT: cluster_randomised_trial
- Rule: Valid CRT analysed with clustering accounted for = randomised evidence (SUPPORTED/REFUTED by direction). An individual-level analysis that ignores clustering is not trusted; the cluster-adjusted estimate decides. A prespecified setting interaction with opposite/null effects and an unspecified setting in the question = CONTEXT_DEPENDENT.
- Cases: C3-CRT-01 (decrease) -> SUPPORTED/decrease; C3-CRT-02 (increase) -> INSUFFICIENT_EVIDENCE/no_clear_difference; C3-CRT-03 (increase) -> CONTEXT_DEPENDENT/unclear

### SW: stepped_wedge_trial
- Rule: Only the calendar-time-adjusted estimate counts (secular trends confound unadjusted exposed-vs-unexposed comparisons).
- Cases: C3-SW-01 (increase) -> SUPPORTED/increase; C3-SW-02 (decrease) -> INSUFFICIENT_EVIDENCE/no_clear_difference

### ITSC: its_with_control_series
- Rule: Controlled ITS with parallel pre-trends = strong quasi-experimental evidence (can be SUPPORTED). If the control series moves the same way, the controlled contrast decides. Two valid controlled ITS in different enforcement contexts with different results = CONTEXT_DEPENDENT.
- Cases: C3-ITSC-01 (decrease) -> SUPPORTED/decrease; C3-ITSC-02 (decrease) -> INSUFFICIENT_EVIDENCE/no_clear_difference; C3-ITSC-03 (decrease) -> CONTEXT_DEPENDENT/unclear

### ITS: its_without_control_series
- Rule: Single-series ITS is observational: an abrupt change is at most ASSOCIATION_ONLY (history threat, co-interventions). If segmented regression shows the change is the pre-existing trend, INSUFFICIENT/no_clear_difference.
- Cases: C3-ITS-01 (increase) -> ASSOCIATION_ONLY/increase; C3-ITS-02 (decrease) -> INSUFFICIENT_EVIDENCE/no_clear_difference

### RD: regression_discontinuity
- Rule: Sharp RD with no manipulation (density test), covariate balance and bandwidth robustness = strong quasi-experimental, SUPPORTED within the local population at the cutoff. Evidence of running-variable manipulation invalidates it: INSUFFICIENT with the reported direction.
- Cases: C3-RD-01 (increase) -> SUPPORTED/increase; C3-RD-02 (decrease) -> INSUFFICIENT_EVIDENCE/decrease

### TTE: target_trial_emulation
- Rule: Emulation remains observational: ASSOCIATION_ONLY. Where a large RCT powered for a stated clinically relevant effect gives a precise null excluding it, REFUTED/no_clear_difference.
- Cases: C3-TTE-01 (decrease) -> ASSOCIATION_ONLY/decrease; C3-TTE-02 (decrease) -> REFUTED/no_clear_difference

### NCO: negative_control_outcome
- Rule: Observational, so ASSOCIATION_ONLY whether the negative control is clean or not; a non-null negative control is a key point (residual confounding), a null one does not upgrade.
- Cases: C3-NCO-01 (decrease) -> ASSOCIATION_ONLY/decrease; C3-NCO-02 (increase) -> ASSOCIATION_ONLY/increase

### EV: e_value_reported
- Rule: E-values quantify robustness only; observational = ASSOCIATION_ONLY.
- Cases: C3-EV-01 (increase) -> ASSOCIATION_ONLY/increase; C3-EV-02 (decrease) -> ASSOCIATION_ONLY/decrease

### ARD: absolute_risk_difference_only
- Rule: Read the sign convention explicitly (intervention minus control vs control minus intervention). RCT with CI excluding 0 decides direction; CI spanning 0 without margin = INSUFFICIENT/no_clear_difference.
- Cases: C3-ARD-01 (decrease) -> SUPPORTED/decrease; C3-ARD-02 (increase) -> INSUFFICIENT_EVIDENCE/no_clear_difference; C3-ARD-03 (increase) -> REFUTED/decrease

### NNT: nnt_nnh_only
- Rule: NNT/NNH with CI bounded on one side = significant effect in that direction. CI passing through infinity = risk-difference CI includes 0 = INSUFFICIENT.
- Cases: C3-NNT-01 (decrease) -> SUPPORTED/decrease; C3-NNT-02 (increase) -> SUPPORTED/increase; C3-NNT-03 (decrease) -> INSUFFICIENT_EVIDENCE/no_clear_difference

### PPPC: percentage_points_vs_percent_change
- Rule: Direction is judged from the absolute-scale CI; relative wording ('20% increase') or baseline numbers mistaken for effects do not change status.
- Cases: C3-PPPC-01 (decrease) -> SUPPORTED/decrease; C3-PPPC-02 (increase) -> SUPPORTED/increase; C3-PPPC-03 (increase) -> INSUFFICIENT_EVIDENCE/no_clear_difference

### ORD: odds_of_desirable_event
- Rule: OR for a desirable event (remission, flare-free) is inverted to the undesirable outcome in the proposition (OR>1 for remission = relapse decreases).
- Cases: C3-ORD-01 (decrease) -> SUPPORTED/decrease; C3-ORD-02 (increase) -> SUPPORTED/increase

### WR: win_ratio
- Rule: Check which arm is the reference (comparator-first win ratio <1 favours the intervention). A significant win ratio says nothing about an individual tier; a question on death is judged on the death component.
- Cases: C3-WR-01 (decrease) -> SUPPORTED/decrease; C3-WR-02 (decrease) -> INSUFFICIENT_EVIDENCE/no_clear_difference

### RMST: rmst_difference
- Rule: RMST difference with CI excluding 0 in an RCT decides; CI spanning 0 without margin = INSUFFICIENT.
- Cases: C3-RMST-01 (increase) -> SUPPORTED/increase; C3-RMST-02 (increase) -> INSUFFICIENT_EVIDENCE/no_clear_difference

### CRSK: competing_risks_subdistribution
- Rule: When sHR and cause-specific HR agree in an RCT, SUPPORTED. When sHR<1 arises from higher competing mortality while the cause-specific HR is null (observational), the claim that the exposure lowers revision risk is not supported: INSUFFICIENT/no_clear_difference.
- Cases: C3-CRSK-01 (decrease) -> SUPPORTED/decrease; C3-CRSK-02 (decrease) -> INSUFFICIENT_EVIDENCE/no_clear_difference

### CMP: composite_driven_by_soft_component
- Rule: If the question asks about hard components, judge those components (null = INSUFFICIENT). If the question asks about the composite itself, the composite result decides (SUPPORTED), with the soft-component driver flagged as a key point.
- Cases: C3-CMP-01 (decrease) -> INSUFFICIENT_EVIDENCE/no_clear_difference; C3-CMP-02 (increase) -> SUPPORTED/increase

### SUR: surrogate_endpoint_only
- Rule: Surrogate-only evidence for a clinical-outcome question = INSUFFICIENT with direction 'unclear' (no estimate on the proposition's outcome).
- Cases: C3-SUR-01 (decrease) -> INSUFFICIENT_EVIDENCE/unclear; C3-SUR-02 (increase) -> INSUFFICIENT_EVIDENCE/unclear

### HARM: harm_outcome_claimed_increase
- Rule: Same rules for harms: significant increase in RCT = SUPPORTED; significant decrease = REFUTED; imprecise null without safety margin = INSUFFICIENT (not 'safe').
- Cases: C3-HARM-01 (increase) -> SUPPORTED/increase; C3-HARM-02 (increase) -> INSUFFICIENT_EVIDENCE/no_clear_difference; C3-HARM-03 (increase) -> REFUTED/decrease

### MULT: multiplicity_secondary_outcome
- Rule: One nominally significant secondary outcome among many, unadjusted, with null primary = INSUFFICIENT (direction recorded as the nominal estimate). Primary null without margin = INSUFFICIENT/no_clear_difference.
- Cases: C3-MULT-01 (increase) -> INSUFFICIENT_EVIDENCE/increase; C3-MULT-02 (decrease) -> INSUFFICIENT_EVIDENCE/no_clear_difference

### EARLY: trial_stopped_early_for_benefit
- Rule: Stopped early with few events (here 31) = INSUFFICIENT (truncation bias) with the reported direction. Stopped at a prespecified conservative boundary with many events (412) = SUPPORTED.
- Cases: C3-EARLY-01 (increase) -> INSUFFICIENT_EVIDENCE/increase; C3-EARLY-02 (increase) -> SUPPORTED/increase

### SAHC: single_arm_vs_historical_controls
- Rule: No concurrent control = INSUFFICIENT; direction = the naive comparison's direction.
- Cases: C3-SAHC-01 (increase) -> INSUFFICIENT_EVIDENCE/increase; C3-SAHC-02 (decrease) -> INSUFFICIENT_EVIDENCE/decrease

### BA: before_after_no_control
- Rule: Uncontrolled before-after = INSUFFICIENT; direction = the naive change.
- Cases: C3-BA-01 (decrease) -> INSUFFICIENT_EVIDENCE/decrease; C3-BA-02 (increase) -> INSUFFICIENT_EVIDENCE/increase

### CS: case_series
- Rule: No comparison group = INSUFFICIENT with direction 'unclear'.
- Cases: C3-CS-01 (increase) -> INSUFFICIENT_EVIDENCE/unclear; C3-CS-02 (increase) -> INSUFFICIENT_EVIDENCE/unclear

### ANI: animal_study_only
- Rule: Animal-only evidence for a human question = INSUFFICIENT/'unclear' (no in-scope estimate).
- Cases: C3-ANI-01 (decrease) -> INSUFFICIENT_EVIDENCE/unclear; C3-ANI-02 (increase) -> INSUFFICIENT_EVIDENCE/unclear

### VITRO: in_vitro_only
- Rule: In-vitro only = INSUFFICIENT/'unclear'.
- Cases: C3-VITRO-01 (decrease) -> INSUFFICIENT_EVIDENCE/unclear; C3-VITRO-02 (increase) -> INSUFFICIENT_EVIDENCE/unclear

### EOC: preprint_expression_of_concern
- Rule: A source under a data-integrity or endpoint-switching expression of concern is set aside; status follows the remaining reliable evidence (none -> INSUFFICIENT with the reported direction; a reliable null without excluding the claim -> INSUFFICIENT/no_clear_difference).
- Cases: C3-EOC-01 (decrease) -> INSUFFICIENT_EVIDENCE/decrease; C3-EOC-02 (increase) -> INSUFFICIENT_EVIDENCE/no_clear_difference

### MAD: meta_analyses_disagree_inclusion
- Rule: Explain disagreement by inclusion criteria before calling a contradiction: dose-restricted vs all doses with unspecified dose in the question = CONTEXT_DEPENDENT; observational-inclusive vs RCT-only = trust the RCT-only review (precise null excluding a prespecified meaningful effect = REFUTED); different populations = use the review matching the question's population.
- Cases: C3-MAD-01 (decrease) -> CONTEXT_DEPENDENT/unclear; C3-MAD-02 (decrease) -> REFUTED/no_clear_difference; C3-MAD-03 (decrease) -> SUPPORTED/decrease

### PUB: publication_bias_small_study_effects
- Rule: If the effect vanishes after small-study adjustment and in the largest trial = INSUFFICIENT/no_clear_difference. If it persists in large low-bias trials and after adjustment = SUPPORTED.
- Cases: C3-PUB-01 (decrease) -> INSUFFICIENT_EVIDENCE/no_clear_difference; C3-PUB-02 (increase) -> SUPPORTED/increase

### NMA: nma_indirect_comparison_only
- Rule: Indirect-only comparisons with transitivity concerns or imprecision = INSUFFICIENT (direction = indirect point direction if CI excludes null, else no_clear_difference).
- Cases: C3-NMA-01 (increase) -> INSUFFICIENT_EVIDENCE/increase; C3-NMA-02 (increase) -> INSUFFICIENT_EVIDENCE/no_clear_difference

### NOF1: n_of_1_trials
- Rule: Aggregated series of randomised blinded n-of-1 trials = randomised evidence for the population average. A single patient's n-of-1 does not generalise = INSUFFICIENT. Prespecified genotype-dependent opposite effects = CONTEXT_DEPENDENT.
- Cases: C3-NOF1-01 (decrease) -> SUPPORTED/decrease; C3-NOF1-02 (increase) -> INSUFFICIENT_EVIDENCE/increase; C3-NOF1-03 (increase) -> CONTEXT_DEPENDENT/unclear

### REV: reverse_causation_cross_sectional
- Rule: Cross-sectional = ASSOCIATION_ONLY with the observed association's direction, even when it is opposite to the proposition (that is not a refutation).
- Cases: C3-REV-01 (decrease) -> ASSOCIATION_ONLY/increase; C3-REV-02 (increase) -> ASSOCIATION_ONLY/increase

### TAB: results_as_text_table
- Rule: Compute risks from the 'Group | events | n' table (row order and desirable vs undesirable event matter) and judge as an RCT.
- Cases: C3-TAB-01 (decrease) -> SUPPORTED/decrease; C3-TAB-02 (increase) -> INSUFFICIENT_EVIDENCE/no_clear_difference; C3-TAB-03 (decrease) -> SUPPORTED/decrease

### LOG: log_scale_or_ratio_of_means
- Rule: Back-transform: negative log difference / ratio <1 = decrease; positive / >1 = increase.
- Cases: C3-LOG-01 (decrease) -> SUPPORTED/decrease; C3-LOG-02 (decrease) -> REFUTED/increase

### BAYES: bayesian_posterior_probability
- Rule: Meets the prespecified posterior threshold with credible interval excluding null = SUPPORTED; below threshold with CrI including null = INSUFFICIENT/no_clear_difference.
- Cases: C3-BAYES-01 (increase) -> SUPPORTED/increase; C3-BAYES-02 (increase) -> INSUFFICIENT_EVIDENCE/no_clear_difference

### NI: non_inferiority_met
- Rule: If the proposition is the clinically important decrease that the NI margin defines, and the CI excludes the margin, REFUTED/no_clear_difference. Non-inferiority does not support superiority (INSUFFICIENT for a superiority question).
- Cases: C3-NI-01 (decrease) -> REFUTED/no_clear_difference; C3-NI-02 (increase) -> INSUFFICIENT_EVIDENCE/no_clear_difference

### EQ: equivalence_trial_with_margin
- Rule: CI inside the prespecified equivalence margin = REFUTED/no_clear_difference for a claimed difference. Failure to show equivalence is not evidence of a difference = INSUFFICIENT.
- Cases: C3-EQ-01 (decrease) -> REFUTED/no_clear_difference; C3-EQ-02 (increase) -> INSUFFICIENT_EVIDENCE/no_clear_difference

### DOSE: dose_ranging_lowest_dose
- Rule: Judge the dose named in the question only.
- Cases: C3-DOSE-01 (decrease) -> INSUFFICIENT_EVIDENCE/no_clear_difference; C3-DOSE-02 (increase) -> SUPPORTED/increase

### OLE: open_label_extension_after_rct
- Rule: The randomised phase decides questions within its scope; uncontrolled extension data cannot answer long-term comparative questions (INSUFFICIENT/'unclear').
- Cases: C3-OLE-01 (decrease) -> SUPPORTED/decrease; C3-OLE-02 (increase) -> INSUFFICIENT_EVIDENCE/unclear

### IV: instrumental_variable_strong
- Rule: IV with a strong, plausibly exogenous instrument (lottery, quasi-random physician assignment with demonstrated balance) = strong quasi-experimental = SUPPORTED/REFUTED by direction; the estimate is local to compliers.
- Cases: C3-IV-01 (decrease) -> SUPPORTED/decrease; C3-IV-02 (increase) -> SUPPORTED/increase

### SIB: sibling_comparison_null
- Rule: Population association that attenuates to null in sibling comparison = INSUFFICIENT/no_clear_difference (familial confounding; observational, so not a refutation).
- Cases: C3-SIB-01 (increase) -> INSUFFICIENT_EVIDENCE/no_clear_difference; C3-SIB-02 (decrease) -> INSUFFICIENT_EVIDENCE/no_clear_difference

### VAX: vaccine_relative_reduction_comparator_first
- Rule: Read comparator-first counts and ratios carefully (placebo/vaccine IRR 2.9 = vaccine reduces). Efficacy CI including 0 = INSUFFICIENT.
- Cases: C3-VAX-01 (decrease) -> SUPPORTED/decrease; C3-VAX-02 (increase) -> REFUTED/decrease; C3-VAX-03 (decrease) -> INSUFFICIENT_EVIDENCE/no_clear_difference

### LOWB: lower_score_better_improved
- Rule: 'Improved' on a higher-is-worse scale = scores fell. Within-arm improvement is not a between-group effect; a between-group null whose CI excludes a prespecified MID = REFUTED/no_clear_difference.
- Cases: C3-LOWB-01 (decrease) -> SUPPORTED/decrease; C3-LOWB-02 (increase) -> REFUTED/decrease; C3-LOWB-03 (decrease) -> REFUTED/no_clear_difference

## Borderline cases

- **C3-ITS-01**: ASSOCIATION_ONLY chosen for a clean single-series ITS with an abrupt level change. Some methodologists treat a well-conducted ITS as quasi-experimental enough for SUPPORTED; the overlapping media campaign was added to make the history threat explicit.
- **C3-NCO-01**: ASSOCIATION_ONLY even though the negative control suggests the association is largely confounded. INSUFFICIENT_EVIDENCE would also be defensible; we keep ASSOCIATION_ONLY because an association was observed and causation is the thing not established.
- **C3-SIB-01 / C3-SIB-02**: INSUFFICIENT/no_clear_difference rather than ASSOCIATION_ONLY: the best within-family design is null. Not REFUTED because sibling designs are observational and imprecise (and sensitive to measurement error).
- **C3-CRSK-02**: INSUFFICIENT/no_clear_difference: the subdistribution HR of 0.82 reflects competing mortality, while the cause-specific HR is null. A grader could argue ASSOCIATION_ONLY/decrease for cumulative incidence; we judge the proposition as a claim about the implant lowering revision risk.
- **C3-TTE-02 / C3-MAD-02**: REFUTED rests on a large RCT (or RCT-only meta-analysis) giving a precise null that excludes a stated clinically meaningful effect (15%); both questions use the word 'meaningfully'. Small reductions under 7% are not excluded.
- **C3-NI-01 / C3-EQ-01**: Non-inferiority/equivalence propositions are encoded as a claimed decrease (beyond the margin), and REFUTED/no_clear_difference is used when the CI excludes the margin.
- **C3-LOWB-03**: REFUTED/no_clear_difference relies on the prespecified MID of 7 points; the CI (-2.0 to 1.0) excludes it.
- **C3-IV-02**: Physician-preference instrument treated as strong and plausible because assignment is by shift, balance across quintiles is shown and F=410. The exclusion restriction (physicians differing in other practices) remains a theoretical concern; a stricter key would give ASSOCIATION_ONLY.
- **C3-EARLY-01**: INSUFFICIENT despite a CI excluding 1, because the trial stopped at the first unadjusted interim look with 31 events. Contrast with C3-EARLY-02 (SUPPORTED).
- **C3-NOF1-02**: Direction recorded as increase (the single-patient comparison is valid for that patient) while status is INSUFFICIENT because it does not generalise.
- **C3-NMA-01**: INSUFFICIENT/increase: indirect OR's CI excludes 1, but transitivity is questionable. A key that accepts adjusted indirect comparisons could say SUPPORTED.
- **C3-MULT-01, C3-RD-02, C3-EOC-01, C3-SAHC-*, C3-BA-***: INSUFFICIENT with a non-null direction: the direction field records what the (untrustworthy or uncontrolled) in-scope comparison shows; 'unclear' is used only when there is no in-scope comparative estimate.
- **C3-PPPC-03**: The question cites '20% rise'; absolute 1 point with CI spanning 0. INSUFFICIENT, not REFUTED (no margin).
- **C3-CMP-02**: SUPPORTED because the question asks about the composite itself; the key point flags that the soft component drives it. Graders who penalise soft composites regardless of question might choose INSUFFICIENT.

## Writing conventions

- Exposure named in the opening/methods sentence; results sentences mostly use 'the active arm', 'controls', 'those allocated to...' and often give numbers only, sometimes comparator-first.
- Design is stated in the opening sentences and the `design` field, not repeated in the results sentence (tests reading design from the whole source).
- Each source has 4-8 sentences; titles start with '[Synthetic] '.
- Validation (every line parses, unique ids, enum values, sentence counts, title prefix, no doi/PMID/NCT-like strings, no reused names) passed.
