# Causal track, adjudication-v6 holdout: notes

File: causal_v6.jsonl. It has 80 cases, ids C6-XXX-01. Every case has track "causal", contradiction_class null, origin synthetic_controlled and split holdout. I wrote them blind, from general research-methods knowledge only. Every drug, programme, device, place and study name is invented.

## Counts by status
| status | n | expected direction |
|---|---|---|
| SUPPORTED | 18 | decrease 12, increase 6 (always the claimed direction) |
| INSUFFICIENT_EVIDENCE | 22 | unclear 18, no_clear_difference 3, decrease 1 |
| ASSOCIATION_ONLY | 15 | increase 8, decrease 7 (always the claimed direction) |
| REFUTED | 14 | no_clear_difference 8 (precise nulls), increase 6 (opposite of a "decrease" claim) |
| CONTEXT_DEPENDENT | 11 | unclear 7, decrease 4 |

- Claimed direction (proposition.direction): decrease 57, increase 23.
- Expected direction overall: unclear 25, decrease 24, increase 20, no_clear_difference 11.
- In 42 of 80 cases the expected direction differs from the claim (opposite, null or unclear).
- Sources: 72 cases have 1 source and 8 have 2. Texts run from 80 to 155 words (mean 117).
- Traps: unsupported_causal_upgrade 38, ignores_population_difference 13, wrong_direction 8, misrepresented_design 5, ignores_outcome_difference 3, nonsignificance_as_equivalence 2. 22 cases have no trap.

## How I set expected.direction
- INSUFFICIENT_EVIDENCE: "unclear" where the evidence can't show a direction. "no_clear_difference" for an imprecise null or a null on the claimed outcome (C6-UPN-01, C6-OSW-01, C6-CSC-01). "decrease" for C6-ESB-01 only, a truncated trial whose estimate does point the claimed way.
- CONTEXT_DEPENDENT: the direction in the whole claimed population. That is the claimed direction where an overall estimate is reported and significant (SGP, SEV, SXR, AGE). It is "unclear" where no overall estimate is reported, or where it is borderline or not significant (SET, POP, PGX, TWN, DDH, RES, FIN).

## Families (80 distinct, one per case)
- SUPPORTED: parallel_rct_clean, cluster_rct, crossover_rct, factorial_rct, stepped_wedge, regression_discontinuity, natural_experiment_lottery, difference_in_differences, meta_analysis_rct, win_ratio_composite (ratio is placebo over drug, below 1), parallel_rct_nnt, bayesian_adaptive_trial, outcome_reported_as_absence (relapse-free survival), instrumental_variable_lottery, interrupted_time_series_controlled, pragmatic_open_label_objective, adaptive_platform_trial, replicated_rcts (2 sources, one written as a table-like list).
- INSUFFICIENT_EVIDENCE: unblinded_subjective_outcome, per_protocol_only, early_stopping_few_events, differential_attrition, broken_allocation_concealment, outcome_switching (trial plus a letter), multiplicity_secondary, surrogate_outcome, competing_risks, non_inferiority_margin_not_met, animal_only, mechanism_in_vitro, editorial_or_letter, conflicting_rcts_unresolved (2 sources), underpowered_imprecise_null, post_hoc_subgroup, small_pilot_trial, single_arm_historical_control, mendelian_randomisation_pleiotropy, weak_instrument, composite_soft_component, meta_analysis_small_study_effects.
- ASSOCIATION_ONLY: prospective_cohort, retrospective_cohort_confounding_by_indication, case_control, cross_sectional, ecological, healthy_user_bias, target_trial_emulation, sibling_comparison, meta_analysis_observational, cohort_dose_response, reverse_causation, causal_language_in_cohort, occupational_cohort, propensity_matched_cohort, nested_case_control.
- REFUTED: precise_null_rct, opposite_direction_rct, reference_group_reversal (ratios are placebo versus drug), non_inferiority_margin_met, mendelian_randomisation_null (MR plus RCT), meta_analysis_rct_null, cohort_contradicted_by_rct (2 sources), cluster_rct_null, regression_discontinuity_null, difference_in_differences_opposite, n_of_1_series, event_free_survival_reversed, number_needed_to_harm, factorial_rct_null.
- CONTEXT_DEPENDENT: prespecified_subgroup_interaction, setting_dependent_cluster (2 sources), population_dependent_trials (2 sources), pharmacogenetic_interaction, treatment_timing_window, baseline_severity_ipd, difference_in_differences_heterogeneity, sex_specific_replicated (2 sources), resistance_setting, age_stratified_efficacy, factorial_interaction.

## Validation
I generated the file and checked it with my own script (/tmp/w_c6/build_validate.py; the case data is in /tmp/w_c6/cases1-4.py). The run gave 0 errors. It checks:
- Keys are exact and in order at the top level and in proposition, sources and expected.
- Fixed field values are correct, and case_id matches the pattern C6-[A-Z]{3}-NN. Ids are unique (80/80).
- Vocabularies: claim direction, causal_status, expected direction and traps. contradiction_class is null throughout.
- Consistency: SUPPORTED and ASSOCIATION_ONLY match the claimed direction, and REFUTED never does.
- There are 2-4 key points and 1-3 sources per case, with source_ids numbered S1 upwards.
- Every title starts with "[Synthetic] ". Every source text is 60-220 words.
- No identifier-like strings in titles, designs, texts, questions, propositions or key points. The patterns cover DOI, PMID, NCT, ISRCTN, EudraCT, PMC, URLs, 5 or more bare digits, and letter-code-plus-digits.
- Every number in every key point appears as a whole token in that case's source text, with commas and decimals matched exactly. I tested this check on deliberately wrong inputs to confirm it flags them.
- The file is read back as JSON, one object per line.

I also checked arithmetic by hand while writing: percentages against counts, ratios against arm rates, points against their CIs, NNT/NNH, complier scaling and arm totals.
