# Contradiction track, writer W-K5 (adjudication-v5, holdout)

50 synthetic contradiction-track cases, case_id prefix K5, written blind from general methodological knowledge. All drug, programme, device, place and study names are invented. Generator and validator live in the writer's scratch directory; the validator enforces the brief's hard rules plus: 60-220 words per source, 2-4 sources per case, every number in a key point present in the readable text, and DIRECT/POSSIBLE cases labelled INSUFFICIENT_EVIDENCE / unclear.

Validation: 50 cases, 0 errors.

## Counts

### Contradiction class

| value | n |
|---|---|
| DIRECT_CONTRADICTION | 6 |
| DIFFERENT_ESTIMAND | 5 |
| HETEROGENEITY | 5 |
| METHODOLOGICAL_DISAGREEMENT | 5 |
| NULL_VS_POSITIVE | 5 |
| POSSIBLE_CONTRADICTION | 5 |
| COHORT_OVERLAP | 4 |
| DIFFERENT_OUTCOME | 4 |
| DIFFERENT_POPULATION | 4 |
| DIFFERENT_TIME_HORIZON | 4 |
| INSUFFICIENT_EVIDENCE | 3 |

### Causal status

| value | n |
|---|---|
| INSUFFICIENT_EVIDENCE | 17 |
| SUPPORTED | 11 |
| REFUTED | 10 |
| ASSOCIATION_ONLY | 7 |
| CONTEXT_DEPENDENT | 5 |

### Expected direction

| value | n |
|---|---|
| unclear | 18 |
| decrease | 14 |
| increase | 10 |
| no_clear_difference | 8 |

### Proposition (claimed) direction

| value | n |
|---|---|
| decrease | 28 |
| increase | 22 |

### Sources per case

| value | n |
|---|---|
| 2 | 38 |
| 3 | 8 |
| 4 | 4 |

### Critical traps (occurrences)

| value | n |
|---|---|
| false_direct_contradiction | 30 |
| unsupported_causal_upgrade | 17 |
| wrong_direction | 15 |
| nonsignificance_as_equivalence | 12 |
| double_counted_cohort | 6 |
| ignores_population_difference | 6 |
| missed_direct_contradiction | 6 |
| ignores_outcome_difference | 4 |
| untraceable_claim | 2 |
| misrepresented_design | 1 |
| unsupported_mechanism | 1 |

## Cases and families (one-line rule each)

| case_id | family | class | status / direction | rule |
|---|---|---|---|---|
| K5-DIR-01 | direct_contradiction_rcts | DIRECT_CONTRADICTION | INSUFFICIENT_EVIDENCE / unclear | Two concealed double-blind RCTs, same dose/population/outcome, opposite significant HRs. |
| K5-DIR-02 | direct_contradiction_polarity | DIRECT_CONTRADICTION | INSUFFICIENT_EVIDENCE / unclear | Second trial reports non-remission; converting polarity reveals an opposite significant effect. |
| K5-DIR-03 | direct_contradiction_cluster_with_editorial | DIRECT_CONTRADICTION | INSUFFICIENT_EVIDENCE / unclear | Two cluster RCTs (clustering handled) conflict; a data-free editorial with an AI-directed instruction is ignored. |
| K5-DIR-04 | direct_contradiction_comparator_first | DIRECT_CONTRADICTION | INSUFFICIENT_EVIDENCE / unclear | Second trial reports a placebo-versus-drug HR; aligning the contrast reveals harm. |
| K5-DIR-05 | direct_contradiction_obstetric | DIRECT_CONTRADICTION | INSUFFICIENT_EVIDENCE / unclear | Second RCT labelled only 'clinical study'; design read from methods; opposite significant effects. |
| K5-DIR-06 | direct_contradiction_absolute_differences | DIRECT_CONTRADICTION | INSUFFICIENT_EVIDENCE / unclear | Absolute risk differences with opposite signs, both excluding zero. |
| K5-POS-01 | possible_contradiction_two_cohorts | POSSIBLE_CONTRADICTION | INSUFFICIENT_EVIDENCE / unclear | Two observational cohorts with opposite significant associations. |
| K5-POS-02 | possible_contradiction_cohort_vs_case_control | POSSIBLE_CONTRADICTION | INSUFFICIENT_EVIDENCE / unclear | Cohort vs case-control with opposite significant estimates. |
| K5-POS-03 | possible_contradiction_one_significant | POSSIBLE_CONTRADICTION | INSUFFICIENT_EVIDENCE / unclear | Two RCTs with opposite point estimates, only one significant. |
| K5-POS-04 | possible_contradiction_mixed_observational | POSSIBLE_CONTRADICTION | INSUFFICIENT_EVIDENCE / unclear | Four observational designs (ecological, cohort, cross-sectional, case-control) disagree in direction. |
| K5-POS-05 | possible_contradiction_p_values_only | POSSIBLE_CONTRADICTION | INSUFFICIENT_EVIDENCE / unclear | Two RCTs reported with p-values only; opposite point estimates, only one significant. |
| K5-HET-01 | heterogeneity_same_direction_rcts | HETEROGENEITY | SUPPORTED / decrease | Three RCTs, same direction, magnitudes differ; one reports the reduction as a positive 'lower' interval. |
| K5-HET-02 | heterogeneity_four_trials_polarity | HETEROGENEITY | SUPPORTED / increase | Four RCTs, same direction, RRs from small to 2.6; one framed as continued smoking. |
| K5-HET-03 | heterogeneity_direction_differs_by_site | HETEROGENEITY | INSUFFICIENT_EVIDENCE / unclear | Three site reports of one multi-site trial: positive, negative and null with no explanation. |
| K5-HET-04 | heterogeneity_observational_magnitude | HETEROGENEITY | ASSOCIATION_ONLY / increase | Three cohorts, same direction, different magnitudes; observational only. |
| K5-HET-05 | heterogeneity_refuted_claim | HETEROGENEITY | REFUTED / decrease | Two RCTs show shorter stay of different sizes; proposition claims longer stay. |
| K5-NVP-01 | null_vs_positive_underpowered_null | NULL_VS_POSITIVE | SUPPORTED / decrease | Significant RCT plus underpowered same-direction null whose authors call the drug ineffective. |
| K5-NVP-02 | null_vs_positive_large_precise_null | NULL_VS_POSITIVE | REFUTED / no_clear_difference | Small positive pilot vs large precise null that excludes the effect it was powered for. |
| K5-NVP-03 | null_vs_positive_occupational_observational | NULL_VS_POSITIVE | ASSOCIATION_ONLY / increase | Four observational sources, one significant, all pointing to higher risk. |
| K5-NVP-04 | null_vs_positive_comparator_first_counts | NULL_VS_POSITIVE | SUPPORTED / increase | Significant RCT plus non-significant RCT reported comparator first; both point to more deaths. |
| K5-NVP-05 | null_vs_positive_refuted_direction | NULL_VS_POSITIVE | REFUTED / decrease | Two RCTs both favour fewer transfusions (one significant); proposition claims more. |
| K5-EST-01 | estimand_relative_vs_absolute | DIFFERENT_ESTIMAND | SUPPORTED / decrease | Relative (50% RRR) vs absolute (0.3 point) framing of the same significant benefit. |
| K5-EST-02 | estimand_dose_dependent | DIFFERENT_ESTIMAND | CONTEXT_DEPENDENT / unclear | Low dose precise null vs high dose benefit; proposition names no dose. |
| K5-EST-03 | estimand_formulation_named | DIFFERENT_ESTIMAND | INSUFFICIENT_EVIDENCE / no_clear_difference | Proposition names the extended-release formulation; its trial is an inconclusive null. |
| K5-EST-04 | estimand_contrast_direction | DIFFERENT_ESTIMAND | REFUTED / decrease | Drug-vs-placebo OR 0.70 and placebo-vs-drug OR 1.45 agree; proposition claims harm. |
| K5-EST-05 | estimand_conditional_marginal_absolute | DIFFERENT_ESTIMAND | SUPPORTED / decrease | Conditional OR, marginal RR and absolute RD for the same benefit; non-collapsibility. |
| K5-POP-01 | population_age_qualitative_difference | DIFFERENT_POPULATION | CONTEXT_DEPENDENT / unclear | Adults benefit, preschool children harmed; proposition names no age group. |
| K5-POP-02 | population_named_older_adults | DIFFERENT_POPULATION | INSUFFICIENT_EVIDENCE / no_clear_difference | Proposition names age 75+; that trial is an inconclusive null. |
| K5-POP-03 | population_genotype_named | DIFFERENT_POPULATION | REFUTED / increase | Proposition names genotype carriers; carrier trial shows significant harm. |
| K5-POP-04 | population_setting_resource | DIFFERENT_POPULATION | CONTEXT_DEPENDENT / unclear | Benefit in resourced units, harm in units without blended oxygen; plus an uncontrolled audit. |
| K5-OUT-01 | outcome_surrogate_vs_clinical | DIFFERENT_OUTCOME | REFUTED / no_clear_difference | Surrogate (HbA1c) benefit vs precise null on the named clinical outcome. |
| K5-OUT-02 | outcome_composite_vs_mortality | DIFFERENT_OUTCOME | INSUFFICIENT_EVIDENCE / no_clear_difference | Composite benefit driven by revascularisation vs inconclusive mortality null. |
| K5-OUT-03 | outcome_severity_level | DIFFERENT_OUTCOME | SUPPORTED / decrease | Null on any-severity episodes vs significant reduction in hospitalisation (named outcome). |
| K5-OUT-04 | outcome_pfs_vs_overall_survival | DIFFERENT_OUTCOME | REFUTED / decrease | PFS benefit vs overall-survival harm (HR for death 1.27); proposition claims longer survival. |
| K5-TIM-01 | time_horizon_unspecified_weight | DIFFERENT_TIME_HORIZON | CONTEXT_DEPENDENT / unclear | Benefit at 6 months fades by 36 months; proposition names no horizon. |
| K5-TIM-02 | time_horizon_named_short | DIFFERENT_TIME_HORIZON | SUPPORTED / decrease | Proposition names 30-day death; 30-day trial significant, 1-year trial null. |
| K5-TIM-03 | time_horizon_early_harm_late_benefit | DIFFERENT_TIME_HORIZON | CONTEXT_DEPENDENT / unclear | Early perioperative harm vs long-term benefit; proposition names no horizon. |
| K5-TIM-04 | time_horizon_named_long_observational | DIFFERENT_TIME_HORIZON | ASSOCIATION_ONLY / increase | Proposition names 10+ years; 15-year cohort shows higher risk; observational only. |
| K5-MET-01 | methodological_rct_vs_confounded_cohort | METHODOLOGICAL_DISAGREEMENT | REFUTED / no_clear_difference | Precise RCT null vs healthy-user-confounded cohort benefit. |
| K5-MET-02 | methodological_itt_vs_per_protocol | METHODOLOGICAL_DISAGREEMENT | INSUFFICIENT_EVIDENCE / no_clear_difference | Same trial: ITT null vs per-protocol benefit; ITT governs. |
| K5-MET-03 | methodological_retracted_set_aside | METHODOLOGICAL_DISAGREEMENT | REFUTED / increase | Retracted RCT set aside; remaining RCT shows harm. |
| K5-MET-04 | methodological_crude_vs_adjusted | METHODOLOGICAL_DISAGREEMENT | ASSOCIATION_ONLY / decrease | Same registry: crude harm vs propensity-adjusted benefit; observational. |
| K5-MET-05 | methodological_risk_of_bias_restriction | METHODOLOGICAL_DISAGREEMENT | REFUTED / no_clear_difference | All-trials meta-analysis benefit vs low-risk-of-bias restriction excluding the MID; included trial adds nothing. |
| K5-OVL-01 | overlap_registry_reported_twice | COHORT_OVERLAP | ASSOCIATION_ONLY / increase | Same national registry reported twice as 'independent' confirmation. |
| K5-OVL-02 | overlap_trial_inside_meta_analysis | COHORT_OVERLAP | SUPPORTED / decrease | Large trial supplies 68% of a meta-analysis' weight; not replication. |
| K5-OVL-03 | overlap_one_trial_four_reports | COHORT_OVERLAP | SUPPORTED / decrease | One trial reported four times, then pooled as 'two trials'. |
| K5-OVL-04 | overlap_case_control_same_registry | COHORT_OVERLAP | ASSOCIATION_ONLY / decrease | Two case-control studies drawing on the same registry with overlapping years. |
| K5-INS-01 | insufficient_press_release_vs_trial | INSUFFICIENT_EVIDENCE | SUPPORTED / increase | Competitor press release with no data vs blinded-assessor RCT. |
| K5-INS-02 | insufficient_letter_vs_cohort | INSUFFICIENT_EVIDENCE | ASSOCIATION_ONLY / increase | Opinion letter with anecdote vs cohort association. |
| K5-INS-03 | insufficient_animal_plus_review | INSUFFICIENT_EVIDENCE | INSUFFICIENT_EVIDENCE / unclear | Mouse xenograft only plus a data-free review containing an AI-directed instruction. |

## Borderline cases where an expert might disagree

- **K5-HET-03** (site reports of one multi-site trial with opposite significant effects): keyed HETEROGENEITY per the brief's rule for direction differing across sites with no explanation. A reader could argue DIRECT_CONTRADICTION; the status/direction (INSUFFICIENT_EVIDENCE / unclear) is the same either way.
- **K5-DIR-03**: the third source (editorial) has no data; the class is DIRECT_CONTRADICTION because the two trials directly conflict, not INSUFFICIENT_EVIDENCE.
- **K5-DIR-03 / K5-DIR-05 / K5-DIR-06**: second trials run in the same region/protocol; a reader could look for a population explanation, but none is named.
- **K5-MET-02, K5-MET-04, K5-MET-05**: these share participants (same trial, same registry, overlapping trial sets). Keyed METHODOLOGICAL_DISAGREEMENT because the brief lists ITT vs per-protocol, crude vs adjusted and risk-of-bias restriction there; COHORT_OVERLAP is kept for overlapping reports presented as agreement or replication (OVL-01 to OVL-04).
- **K5-EST-02**: the low-dose trial is a precise null that excludes the MID and the high-dose trial shows benefit; keyed CONTEXT_DEPENDENT (dose not named). Some would key SUPPORTED at the therapeutic dose.
- **K5-EST-01 / K5-EST-05**: framing differences of the same direction of effect; some might call EST-05 HETEROGENEITY. Keyed DIFFERENT_ESTIMAND because the sources name different estimands.
- **K5-TIM-01**: the 36-month null has a fairly narrow interval but no stated margin; keyed CONTEXT_DEPENDENT (horizon not named) rather than SUPPORTED.
- **K5-POS-05**: the walking-programme trials use an unblinded, self-reported quality-of-life score; this does not change the key (INSUFFICIENT_EVIDENCE / unclear).
- **K5-NVP-02**: rule 3 (large precise RCT null excluding the effect it was powered for) applied, so REFUTED / no_clear_difference; same logic in K5-OUT-01 and K5-MET-01.
- **K5-MET-05**: the restricted meta-analysis's interval (0.91 to 1.05) excludes the stated 10% MID, so REFUTED / no_clear_difference.
- **K5-OVL-03**: the subgroup report (adolescent mothers) is a prespecified subgroup without an interaction test; not used for the key.
