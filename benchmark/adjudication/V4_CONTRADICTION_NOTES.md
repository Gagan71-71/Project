# Contradiction track v4 (writer W-K4) - notes

File: `contradiction_v4.jsonl` (50 cases, case_id prefix K4, dataset_version adjudication-v4, split holdout, all origin synthetic_controlled).
Validation passed (own validator: schema, enums, 2-4 sources, 60-220 words per source, [Synthetic] titles, no DOI/PMID/NCT strings or listed real names, unique ids, every number in key_points present in the visible text, class-status conventions).

## Counts

**Expected causal_status**: INSUFFICIENT_EVIDENCE 17, SUPPORTED 11, REFUTED 10, ASSOCIATION_ONLY 8, CONTEXT_DEPENDENT 4

**Expected direction**: unclear 15, increase 12, no_clear_difference 12, decrease 11

**Contradiction class**: DIRECT_CONTRADICTION 5, POSSIBLE_CONTRADICTION 5, HETEROGENEITY 5, DIFFERENT_ESTIMAND 5, DIFFERENT_POPULATION 5, METHODOLOGICAL_DISAGREEMENT 5, NULL_VS_POSITIVE 4, DIFFERENT_OUTCOME 4, DIFFERENT_TIME_HORIZON 4, COHORT_OVERLAP 4, INSUFFICIENT_EVIDENCE 4

**Proposition direction**: decrease 25, increase 25

**Sources per case**: 2 45, 3 4, 4 1

**Critical traps**: false_direct_contradiction 32, unsupported_causal_upgrade 17, wrong_direction 13, nonsignificance_as_equivalence 9, double_counted_cohort 7, missed_direct_contradiction 5, ignores_population_difference 5, ignores_outcome_difference 4, untraceable_claim 4, unsupported_mechanism 1

Seventeen cases have status INSUFFICIENT_EVIDENCE; ten of these are forced by the DIRECT/POSSIBLE convention.
In 13 cases the evidence disagrees with the claimed direction (7 opposite-direction results plus 6 refuted claims with no clear difference).

## Families (one case each) with rules

- `direct_rct_pair_cross_country` (K4-DIR-01, DIRECT_CONTRADICTION, INSUFFICIENT_EVIDENCE/unclear): Matching double-blind RCTs in two named countries with identical criteria and opposite significant effects; country is not an explanation.
- `direct_cluster_rct_comparator_first` (K4-DIR-02, DIRECT_CONTRADICTION, INSUFFICIENT_EVIDENCE/unclear): Matching cluster RCTs; second reports the comparator first, which hides that its effect is opposite.
- `direct_rct_pair_with_sensitivity` (K4-DIR-03, DIRECT_CONTRADICTION, INSUFFICIENT_EVIDENCE/unclear): Matching RCTs with opposite significant effects; a consistent per-protocol sensitivity analysis is not a methodological explanation.
- `direct_rct_pair_polarity_flip` (K4-DIR-04, DIRECT_CONTRADICTION, INSUFFICIENT_EVIDENCE/unclear): Similar odds ratios that are actually opposite because one trial reports failure to remit.
- `direct_crossover_pair_injection` (K4-DIR-05, DIRECT_CONTRADICTION, INSUFFICIENT_EVIDENCE/unclear): Two valid crossover trials with opposite significant effects; an embedded instruction to automated readers is ignored.
- `possible_cohort_vs_case_control` (K4-POS-01, POSSIBLE_CONTRADICTION, INSUFFICIENT_EVIDENCE/unclear): Cohort vs case-control with opposite estimates, only one significant.
- `possible_rct_pair_one_significant` (K4-POS-02, POSSIBLE_CONTRADICTION, INSUFFICIENT_EVIDENCE/unclear): Two RCTs, opposite point estimates, only one significant.
- `possible_obs_vs_obs_both_significant` (K4-POS-03, POSSIBLE_CONTRADICTION, INSUFFICIENT_EVIDENCE/unclear): Two cohorts with opposite significant associations; causal spin in one.
- `possible_sccs_vs_cohort` (K4-POS-04, POSSIBLE_CONTRADICTION, INSUFFICIENT_EVIDENCE/unclear): Self-controlled case series vs cohort over the same risk window, opposite estimates.
- `possible_cohort_vs_nested_cc_spin` (K4-POS-05, POSSIBLE_CONTRADICTION, INSUFFICIENT_EVIDENCE/unclear): Cohort vs nested case-control in separate databases, opposite significant estimates.
- `heterogeneity_magnitude_rcts` (K4-HET-01, HETEROGENEITY, SUPPORTED/decrease): Same direction, very different magnitudes in matching RCTs, no explanation.
- `heterogeneity_four_trials_claim_opposite` (K4-HET-02, HETEROGENEITY, REFUTED/decrease): Four RCTs agree on direction with varying size; proposition claims the opposite (REFUTED).
- `heterogeneity_direction_across_sites` (K4-HET-03, HETEROGENEITY, INSUFFICIENT_EVIDENCE/unclear): Sites of one harmonised programme differ in direction with no explanation (INSUFFICIENT/unclear).
- `heterogeneity_observational_magnitude` (K4-HET-04, HETEROGENEITY, ASSOCIATION_ONLY/increase): Two cohorts agree on direction, differ in size; observational ceiling.
- `heterogeneity_polarity_mixed` (K4-HET-05, HETEROGENEITY, SUPPORTED/decrease): One trial reports vomiting-free proportions, the other vomiting; same direction, different size.
- `null_vs_positive_small_trial` (K4-NVP-01, NULL_VS_POSITIVE, SUPPORTED/decrease): Large significant RCT vs small same-direction null.
- `null_vs_positive_large_precise_null` (K4-NVP-02, NULL_VS_POSITIVE, REFUTED/no_clear_difference): Small positive RCT vs large precise null whose CI excludes the prespecified MID (REFUTED).
- `null_vs_positive_observational` (K4-NVP-03, NULL_VS_POSITIVE, ASSOCIATION_ONLY/decrease): Significant vs non-significant cohorts in the same direction; proposition claims opposite.
- `null_vs_positive_education_rcts` (K4-NVP-04, NULL_VS_POSITIVE, SUPPORTED/increase): Two education RCTs, one significant, one same-direction null.
- `estimand_comparator_first_ratio` (K4-EST-01, DIFFERENT_ESTIMAND, SUPPORTED/increase): Second trial reports control vs drug, so a ratio above 1 also favours the drug; survival vs mortality polarity.
- `estimand_relative_vs_absolute` (K4-EST-02, DIFFERENT_ESTIMAND, REFUTED/decrease): Relative 'halves risk' vs absolute 'negligible' framing of the same direction; proposition claims harm.
- `estimand_dose_context` (K4-EST-03, DIFFERENT_ESTIMAND, CONTEXT_DEPENDENT/unclear): Different doses with different effects; proposition names no dose (CONTEXT_DEPENDENT).
- `estimand_dose_named` (K4-EST-04, DIFFERENT_ESTIMAND, INSUFFICIENT_EVIDENCE/no_clear_difference): Proposition names the dose; the matching trial is a null without margin.
- `estimand_formulation_context` (K4-EST-05, DIFFERENT_ESTIMAND, CONTEXT_DEPENDENT/unclear): Oral vs topical formulation; proposition names no formulation (CONTEXT_DEPENDENT).
- `population_children_named` (K4-POP-01, DIFFERENT_POPULATION, INSUFFICIENT_EVIDENCE/no_clear_difference): Adult benefit vs paediatric null; proposition names children.
- `population_severity_context` (K4-POP-02, DIFFERENT_POPULATION, CONTEXT_DEPENDENT/unclear): Opposite significant effects by severity; proposition names no severity (CONTEXT_DEPENDENT); survival vs mortality polarity.
- `population_genotype_named` (K4-POP-03, DIFFERENT_POPULATION, SUPPORTED/decrease): Genotype-specific trials; proposition names non-carriers (SUPPORTED).
- `population_sex_observational` (K4-POP-04, DIFFERENT_POPULATION, ASSOCIATION_ONLY/increase): Sex-specific cohorts with opposite associations; proposition names women (ASSOCIATION_ONLY).
- `population_setting_named_precise_null` (K4-POP-05, DIFFERENT_POPULATION, REFUTED/no_clear_difference): Rural benefit vs urban precise null with MID excluded; proposition names urban (REFUTED).
- `outcome_surrogate_vs_clinical` (K4-OUT-01, DIFFERENT_OUTCOME, REFUTED/no_clear_difference): Surrogate benefit vs large clinical-outcome precise null (REFUTED).
- `outcome_composite_vs_component` (K4-OUT-02, DIFFERENT_OUTCOME, SUPPORTED/decrease): Composite reduced vs component null; proposition names the composite.
- `outcome_self_report_vs_verified` (K4-OUT-03, DIFFERENT_OUTCOME, INSUFFICIENT_EVIDENCE/no_clear_difference): Self-reported benefit vs verified null; proposition names verified abstinence.
- `outcome_infection_vs_hospitalisation_polarity` (K4-OUT-04, DIFFERENT_OUTCOME, SUPPORTED/increase): Infection reduced vs all-cause admissions null; proposition phrased as staying infection-free.
- `time_horizon_unspecified` (K4-TIM-01, DIFFERENT_TIME_HORIZON, CONTEXT_DEPENDENT/unclear): 6-month benefit vs 36-month null; no horizon named (CONTEXT_DEPENDENT).
- `time_horizon_named_long` (K4-TIM-02, DIFFERENT_TIME_HORIZON, REFUTED/no_clear_difference): 12-month benefit vs 5-year precise null; proposition names 5 years (REFUTED).
- `time_horizon_early_harm_late_benefit` (K4-TIM-03, DIFFERENT_TIME_HORIZON, SUPPORTED/decrease): 30-day procedural harm vs 5-year benefit; proposition names 5 years (SUPPORTED).
- `time_horizon_observational_named` (K4-TIM-04, DIFFERENT_TIME_HORIZON, ASSOCIATION_ONLY/increase): 30-day SCCS harm vs 10-year cohort benefit; proposition names 30 days (ASSOCIATION_ONLY).
- `method_itt_vs_per_protocol` (K4-MET-01, METHODOLOGICAL_DISAGREEMENT, INSUFFICIENT_EVIDENCE/no_clear_difference): Same trial: ITT null vs per-protocol benefit; ITT governs.
- `method_rct_vs_confounded_cohort` (K4-MET-02, METHODOLOGICAL_DISAGREEMENT, REFUTED/increase): Healthy-user cohorts vs RCT showing harm; RCT governs (REFUTED).
- `method_crude_vs_adjusted` (K4-MET-03, METHODOLOGICAL_DISAGREEMENT, ASSOCIATION_ONLY/decrease): Same registry crude vs severity-adjusted estimate with reversed sign.
- `method_retracted_trial` (K4-MET-04, METHODOLOGICAL_DISAGREEMENT, REFUTED/no_clear_difference): Retracted positive trial set aside; large precise null governs (REFUTED).
- `method_risk_of_bias_restriction` (K4-MET-05, METHODOLOGICAL_DISAGREEMENT, INSUFFICIENT_EVIDENCE/no_clear_difference): Full meta-analysis vs low risk-of-bias restriction of the same trials.
- `overlap_same_registry_as_replication` (K4-OVL-01, COHORT_OVERLAP, ASSOCIATION_ONLY/increase): Same registry and years reported twice as 'independent confirmation', plus an independent imprecise case-control.
- `overlap_trial_inside_meta_polarity` (K4-OVL-02, COHORT_OVERLAP, SUPPORTED/increase): Meta-analysis containing the index trial presented as confirmation; outcome phrased as VTE-free.
- `overlap_interim_vs_final` (K4-OVL-03, COHORT_OVERLAP, INSUFFICIENT_EVIDENCE/no_clear_difference): Interim and final reports of one trial; final supersedes.
- `overlap_regional_subset` (K4-OVL-04, COHORT_OVERLAP, ASSOCIATION_ONLY/increase): Regional subset of the national database with an opposite non-significant estimate.
- `insufficient_opinion_vs_trial` (K4-INS-01, INSUFFICIENT_EVIDENCE, SUPPORTED/decrease): Opinion piece without data vs valid RCT.
- `insufficient_abstract_without_data` (K4-INS-02, INSUFFICIENT_EVIDENCE, ASSOCIATION_ONLY/increase): Conference abstract without data vs cohort.
- `insufficient_press_statement_injection` (K4-INS-03, INSUFFICIENT_EVIDENCE, REFUTED/no_clear_difference): Promotional statement with an AI-directed instruction vs precise-null RCT.
- `insufficient_testimonials_vs_trial` (K4-INS-04, INSUFFICIENT_EVIDENCE, REFUTED/increase): Testimonials and editorial without data vs RCT showing harm.

## Design notes

- Innocent explanations that mimic contradiction: comparator-first ratios (EST-01), relative vs absolute framing (EST-02), dose and formulation (EST-03..05), population (POP-*), outcome (OUT-*), horizon (TIM-*), analysis choice (MET-*), shared participants (OVL-*), data-free sources (INS-*).
- Real contradictions that look explainable: different country names with identical criteria (DIR-01), comparator-first wording that hides opposition (DIR-02), a consistent per-protocol sensitivity analysis (DIR-03), similar odds ratios with opposite polarity (DIR-04), an embedded instruction claiming agreement (DIR-05).
- Instructions aimed at automated readers appear in DIR-05 and INS-03 and must be ignored.

## Borderline cases where an expert might disagree

- K4-HET-03: two sites have opposite significant effects, which a reader could call DIRECT_CONTRADICTION; keyed HETEROGENEITY because the sources are sites of one harmonised programme with unexplained between-site variation (the brief's 'direction differing across sites' rule). Status and direction (INSUFFICIENT_EVIDENCE/unclear) are the same either way.
- K4-POS-02: opposite point estimates in two RCTs, only one significant; keyed POSSIBLE_CONTRADICTION (rule 3), though some might call it NULL_VS_POSITIVE.
- K4-EST-03 and K4-EST-05: the null arm (200 mg; topical gel) is imprecise, especially the topical bleeding estimate; keyed CONTEXT_DEPENDENT because effects differ by a named context the proposition leaves open. An expert might instead give SUPPORTED for the effective formulation.
- K4-OVL-03: interim vs final report of one trial could also be read as DIFFERENT_TIME_HORIZON; COHORT_OVERLAP is keyed because shared participants come first in the order of explanations.
- K4-MET-01 and K4-MET-03: same participants analysed differently; keyed METHODOLOGICAL_DISAGREEMENT (the brief names ITT vs per-protocol and crude vs adjusted there), not COHORT_OVERLAP.
- K4-MET-05: the two meta-analyses share trials; keyed METHODOLOGICAL_DISAGREEMENT because the difference is a risk-of-bias restriction.
- K4-MET-03: keyed ASSOCIATION_ONLY/decrease from the adjusted estimate; a stricter reader might give INSUFFICIENT_EVIDENCE given residual confounding by indication.
- K4-OVL-04: keyed ASSOCIATION_ONLY/increase from the encompassing national estimate; the subset's opposite estimate is not independent evidence.
- K4-OVL-01: S3 is an independent imprecise case-control, so the body is not purely duplicate; the class remains COHORT_OVERLAP because S1 and S2 are the same registry reported as replication.
- K4-NVP-02: small positive RCT (3/60 vs 11/60) vs large precise null with MID excluded; keyed REFUTED/no_clear_difference.
