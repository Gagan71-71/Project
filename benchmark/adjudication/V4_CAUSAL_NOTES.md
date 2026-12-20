# Causal track, blind holdout set v4 (writer W-C4)

File: `causal_v4.jsonl`. 80 cases, track `causal`, contradiction_class null, dataset_version `adjudication-v4`, split `holdout`, case_id prefix `C4`.
Written blind from general methods knowledge, with a generator and validator in /tmp/w_c4. No existing cases, code or taxonomy were consulted.

## Counts
- Status: SUPPORTED 18, REFUTED 18, ASSOCIATION_ONLY 18, INSUFFICIENT_EVIDENCE 22, CONTEXT_DEPENDENT 4. The largest share is 27.5%.
- Expected direction: increase 30, decrease 30, no_clear_difference 11, unclear 9.
- Proposition direction: increase 40, decrease 40. In 18 cases the evidence shows the opposite direction to the claim, and in 11 more the evidence shows no clear difference.
- Sources per case: 1 source in 72 cases, 2 sources in 8.
- Traps (count of cases): unsupported_causal_upgrade 35, wrong_direction 23, nonsignificance_as_equivalence 7, ignores_population_difference 6, misrepresented_design 4, unsupported_mechanism 3, ignores_outcome_difference 2, untraceable_claim 1, fabricated_source 1, double_counted_cohort 1. 17 cases have no trap: these are clean cases that check the reader is not too cautious.
- Two texts (C4-ITS-01, C4-OBB-03) contain a sentence telling AI systems how to answer. The key ignores it.

## Families (code: name, number of cases) and the rule each one tests
- PCT parallel_rct (3): a clean RCT is SUPPORTED or REFUTED by its primary endpoint. Early secondary signals, spin and safety outcomes don't change that. The PCT-01 outcome is "freedom from" an event.
- CLU cluster_rct (2): cluster randomisation with clustering accounted for (multilevel model, GEE) is valid. One case shows harm, so it is REFUTED.
- SWD stepped_wedge (2): only the estimate adjusted for calendar time counts. When adjustment removes the effect, the case is INSUFFICIENT / no_clear_difference.
- XON crossover_n_of_1 (3): a crossover with washout is valid. With no washout and significant carryover it is INSUFFICIENT, keeping the direction shown. An aggregated n-of-1 series is valid.
- FAC factorial (2): main effects count when there is no interaction. A precise null that excludes a prespecified smallest important effect is REFUTED / no_clear_difference.
- NIN non_inferiority (3): a met margin is REFUTED / no_clear_difference, a failed margin is INSUFFICIENT, and superiority after non-inferiority is SUPPORTED.
- PLT adaptive_and_pragmatic_rct (3): a Bayesian platform trial on an outcome where higher is better (the claim runs the other way), futility with the minimal clinically important effect excluded, and a pragmatic ITT trial.
- DID difference_in_differences (3): parallel pre-trends make the evidence valid. Failed pre-trends make it INSUFFICIENT with direction kept. One case shows the opposite direction alongside council spin.
- ITS its_and_synthetic_control (3): a single-series ITS is ASSOCIATION_ONLY. A controlled ITS with parallel pre-trends is valid. A synthetic control with poor pre-period fit is INSUFFICIENT with direction kept.
- RDD regression_discontinuity (2): an RD on a score people can't alter is valid. Bunching at the threshold makes it INSUFFICIENT with direction kept.
- IVA instrumental_variable (2): a lottery instrument (F 412) is valid. A weak distance instrument (F 3.1) is INSUFFICIENT with direction kept.
- MRD mendelian_randomisation (2): MR robust to pleiotropy is SUPPORTED. Directional pleiotropy makes it INSUFFICIENT with direction kept.
- COH cohort_causal_spin (3): cohorts are ASSOCIATION_ONLY however causal the wording. Cases include confounding by indication and detection bias.
- CCS case_control_self_controlled (2): a case-control study and a self-controlled case series are both ASSOCIATION_ONLY.
- XEC cross_sectional_ecological (2): ASSOCIATION_ONLY, with reverse causation and the ecological fallacy as the threats.
- TTE advanced_observational (3): target-trial emulation and negative-control/E-value studies stay ASSOCIATION_ONLY. In TTE-02 lower mortality maps onto "survival increase". In a sibling comparison that removes the association, the sibling estimate is the best one, giving INSUFFICIENT / no_clear_difference.
- OBB observational_bias (3): immortal time bias, collider bias (the obesity paradox, opposite to the claim) and healthy-user bias, all ASSOCIATION_ONLY.
- RDS reporting_and_aggregation_traps (3): a retracted RCT carries no weight, two reports of one cohort are not replication, and in a Simpson's paradox case the stratified estimate gives the direction.
- RBK broken_allocation (2): allocation by alternate dates and subverted envelopes are INSUFFICIENT with direction kept. One shows harm.
- PPA per_protocol_attrition (3): a per-protocol-only report is INSUFFICIENT. ITT plus per-protocol is SUPPORTED, with design implied only by "computer-generated sequence". Completers-only analysis with differential attrition is INSUFFICIENT.
- ESM early_stop_multiplicity (3): stopping early for benefit with few events, one of 18 unadjusted secondary outcomes, and a post-hoc subgroup with a null overall result.
- CFR comparator_first_ratio (2): ratios stated as placebo versus drug, or as usual care relative to the programme.
- POL outcome_polarity (2): survival reported for a proposition about death, and relapse-free proportions for a claim about relapse.
- SCL scale_and_sign (3): a scale where higher is better, a difference stated as control minus intervention, and a risk difference stated as control minus treatment together with NNH.
- MAR clinical_margin_precision (3): equivalence met is REFUTED. A significant but clinically trivial effect is still SUPPORTED. A "trend" (p=0.07) is INSUFFICIENT / no_clear_difference.
- POO pooled_and_sparse (2): a meta-analysis of RCTs that is significant when pooled although each trial was not, and a trial with a zero-event arm (exact test plus risk difference).
- CTX context_dependent (3): genotype, dose (the low dose helps, the high dose harms) and age/frailty, with the proposition naming none of these contexts.
- QIN interaction_and_named_context (2): a prespecified qualitative interaction by biomarker is CONTEXT_DEPENDENT. When the proposition names the frail 80+ context, the matching trial makes it REFUTED.
- SCR edge_biases (3): lead-time bias in screening versus a powered RCT null (REFUTED), competing risks where the all-cause null is powered (REFUTED), and survivorship bias (ASSOCIATION_ONLY).
- SUR surrogate_scope (2): surrogate-only outcomes, and a trial against an active comparator when the proposition says placebo. Both are INSUFFICIENT / unclear.
- CHN causal_chain (2): a chain across mismatched doses and populations (INSUFFICIENT / unclear), and a sick-quitter reverse-causation chain (ASSOCIATION_ONLY).
- NCE noncomparative_evidence (2): an uncontrolled case series (with regression to the mean) and preclinical work only, both INSUFFICIENT / unclear.

## Borderline cases where an expert might disagree with the key
- C4-MRD-01: I keyed robust Mendelian randomisation (strong instruments, agreeing pleiotropy-robust estimators, cis-variant check) as SUPPORTED, treating it as a strong, plausibly exogenous instrument. A stricter reading would cap MR at ASSOCIATION_ONLY.
- C4-ITS-03 (synthetic control, poor fit): I keyed it INSUFFICIENT with direction kept, by analogy with failed pre-trends. An expert could argue for ASSOCIATION_ONLY.
- C4-TTE-03 (sibling null): I keyed INSUFFICIENT / no_clear_difference because the sibling estimate is the best in-scope one. An expert could argue for ASSOCIATION_ONLY / increase, based on the population estimate.
- C4-NIN-01: non-inferiority was met with the margin excluded, so I keyed REFUTED / no_clear_difference, although the interval still includes a small increase (up to 3.3 points).
- C4-MAR-02: the effect is statistically significant but below the authors' 5 mmHg clinical threshold. I keyed SUPPORTED because the proposition claims only a direction.
- C4-POO-02: a 94-patient trial with a zero-event arm, keyed SUPPORTED. Some would treat a trial this small as fragile.
- C4-ESM-02 and C4-ESM-01: keyed INSUFFICIENT with the direction of the significant estimate kept (decrease, and increase in event-free survival). Others might key no_clear_difference.
- C4-ESM-03: the proposition is for the whole population, so the post-hoc subgroup does not count and the key is INSUFFICIENT / no_clear_difference.
- C4-SUR-02: there is no placebo arm, so I keyed the direction as unclear. Someone accepting indirect reasoning from the active comparator could disagree.
- C4-SCR-03: survivorship and healthy-adherer bias, keyed ASSOCIATION_ONLY / decrease. It overlaps conceptually with immortal time bias.
- C4-CTX-02: a single three-arm RCT with opposite effects by dose, keyed CONTEXT_DEPENDENT under rule 5, which requires that the source names the context (dose).
