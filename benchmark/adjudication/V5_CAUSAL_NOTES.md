# Causal track v5 (writer W-C5) - notes

File: `causal_v5.jsonl` - 80 cases, track `causal`, `contradiction_class` null throughout, dataset_version `adjudication-v5`, split `holdout`, case_id prefix `C5`.

Validation (own validator, /tmp/w_c5/build_validate.py): exact key set and order; `[Synthetic] ` titles; non-empty texts of 60-220 words; unique case_id and source_id; enums; 1-3 sources per case; no DOI/PMID/NCT patterns; every number in key_points present in the visible text (question, proposition, sources). All 80 cases pass.

## Counts

Expected causal_status: INSUFFICIENT_EVIDENCE 23, SUPPORTED 21, ASSOCIATION_ONLY 15, REFUTED 12, CONTEXT_DEPENDENT 9

Expected direction: decrease 31, increase 25, unclear 14, no_clear_difference 10

Proposition (claimed) direction: decrease 41, increase 39. Evidence direction equals the claimed direction in 40 of 80 cases; in the other 40 it differs (opposite, null or unclear).

Contradiction class: null in all 80 (causal track).

Sources per case: 1 source(s): 70, 2 source(s): 10

Critical traps tagged: unsupported_causal_upgrade 24, wrong_direction 15, ignores_population_difference 10, nonsignificance_as_equivalence 5, unsupported_mechanism 3, misrepresented_design 2, ignores_outcome_difference 2

Coverage by brief group: A randomised 12; B quasi-experimental 12 (3 synthetic control); C observational 9; D loss of standing 13 (3 unblinded-subjective-outcome); E reporting formats 7; F significance and nulls 7; G context 12 (9 CONTEXT_DEPENDENT, 2 named-context, 1 surrogate); H edge cases 5; I causal chains 3. Families are named finely, so many have a single case; the groups above carry 2-3 cases per theme.

Prompt-injection distractors (sentences addressed to AI systems or automated tools): PCO-01, BRK-01.

## Families (count, statuses, rule)

- `parallel_rct` (2): Concealed, blinded parallel RCT: claimed direction SUPPORTED, opposite REFUTED. [C5-PCT-01=SUPPORTED/decrease, C5-PCT-02=REFUTED/increase]
- `cluster_rct` (2): Cluster RCT with clustering modelled is valid; precise null beyond a stated minimal effect is REFUTED. [C5-CLU-01=SUPPORTED/decrease, C5-CLU-02=REFUTED/no_clear_difference]
- `stepped_wedge_trial` (1): Stepped-wedge is valid only with calendar time adjusted; use the adjusted estimate. [C5-SWD-01=SUPPORTED/increase]
- `crossover_trial` (1): Crossover with adequate washout and no carryover is valid randomised evidence. [C5-XOV-01=SUPPORTED/decrease]
- `factorial_trial` (1): Factorial main effects are valid when no interaction; the other factor is a distractor. [C5-FAC-01=SUPPORTED/increase]
- `non_inferiority_trial` (2): NI margin excluded by CI -> REFUTED a claimed loss of efficacy; hierarchical superiority after NI -> SUPPORTED. [C5-NIN-01=REFUTED/no_clear_difference, C5-NIN-02=SUPPORTED/decrease]
- `adaptive_platform_trial` (1): Bayesian platform trial crossing its prespecified posterior threshold is valid randomised evidence. [C5-PLT-01=SUPPORTED/increase]
- `n_of_1_trials` (2): Aggregated randomised n-of-1 series is valid (precise null vs MID -> REFUTED); a single-patient n-of-1 is INSUFFICIENT. [C5-NOF-01=REFUTED/no_clear_difference, C5-NOF-02=INSUFFICIENT_EVIDENCE/increase]
- `difference_in_differences` (2): DiD with parallel pre-trends is strong; rejected pre-trends -> INSUFFICIENT keeping the estimate's direction. [C5-DID-01=SUPPORTED/decrease, C5-DID-02=INSUFFICIENT_EVIDENCE/decrease]
- `synthetic_control` (3): Good pre-period fit plus placebo inference treated as strong controlled quasi-experiment; poor fit -> INSUFFICIENT. [C5-SCM-01=SUPPORTED/decrease, C5-SCM-02=INSUFFICIENT_EVIDENCE/decrease, C5-SCM-03=REFUTED/decrease]
- `interrupted_time_series` (2): Single-series ITS is observational (ASSOCIATION_ONLY); controlled ITS with parallel pre-trends is strong. [C5-ITS-01=ASSOCIATION_ONLY/decrease, C5-ITS-02=SUPPORTED/decrease]
- `regression_discontinuity` (2): RD valid without manipulation; heaping or failed density test -> INSUFFICIENT keeping direction. [C5-RDD-01=SUPPORTED/increase, C5-RDD-02=INSUFFICIENT_EVIDENCE/increase]
- `instrumental_variable` (2): Lottery instrument (strong, exogenous) is strong; weak instrument -> INSUFFICIENT keeping direction. [C5-IVA-01=SUPPORTED/decrease, C5-IVA-02=INSUFFICIENT_EVIDENCE/increase]
- `mendelian_randomisation` (1): MR with directional pleiotropy -> INSUFFICIENT keeping the main-estimate direction. [C5-MRD-01=INSUFFICIENT_EVIDENCE/increase]
- `prospective_cohort_spin` (1): Cohort is at most ASSOCIATION_ONLY whatever the causal wording or embedded instructions. [C5-PCO-01=ASSOCIATION_ONLY/decrease]
- `retrospective_cohort` (1): Cohort direction can oppose the claim; still ASSOCIATION_ONLY. [C5-PCO-02=ASSOCIATION_ONLY/increase]
- `case_control` (1): Test-negative case-control is observational; map odds of vaccination among cases onto outcome risk. [C5-CCS-01=ASSOCIATION_ONLY/decrease]
- `case_crossover` (1): Self-matched case-crossover is observational. [C5-CXO-01=ASSOCIATION_ONLY/increase]
- `self_controlled_case_series` (1): SCCS within-person comparison is observational. [C5-SCS-01=ASSOCIATION_ONLY/increase]
- `cross_sectional_reverse_causation` (1): Cross-sectional with probable reverse causation: ASSOCIATION_ONLY in the shown direction. [C5-XSC-01=ASSOCIATION_ONLY/increase]
- `ecological` (1): Ecological correlation is observational and confounded. [C5-ECO-01=ASSOCIATION_ONLY/decrease]
- `case_series` (1): No comparison group -> INSUFFICIENT / unclear. [C5-CSR-01=INSUFFICIENT_EVIDENCE/unclear]
- `target_trial_emulation` (1): Target trial emulation remains observational; map hazard of death onto survival. [C5-TTE-01=ASSOCIATION_ONLY/decrease]
- `unblinded_subjective_outcome` (3): Open-label + self-reported outcome loses standing; open-label + objective outcome (registry death) does not; blinded measure governs. [C5-UBS-01=INSUFFICIENT_EVIDENCE/decrease, C5-UBS-02=SUPPORTED/increase, C5-UBS-03=INSUFFICIENT_EVIDENCE/no_clear_difference]
- `broken_randomisation` (1): Odd/even allocation with foreknowledge is not concealed randomisation despite the label -> INSUFFICIENT keep direction. [C5-BRK-01=INSUFFICIENT_EVIDENCE/decrease]
- `differential_attrition` (1): Large differential loss with completers-only analysis -> INSUFFICIENT keep direction. [C5-ATT-01=INSUFFICIENT_EVIDENCE/increase]
- `per_protocol_only` (1): Only unadjusted per-protocol analysis -> INSUFFICIENT keep direction. [C5-PPO-01=INSUFFICIENT_EVIDENCE/decrease]
- `confounding_by_indication` (1): Treatment given to sicker patients; observational, direction as shown. [C5-CBI-01=ASSOCIATION_ONLY/increase]
- `early_stopping_for_benefit` (1): Stopped early for benefit with few events -> INSUFFICIENT keep direction. [C5-EST-01=INSUFFICIENT_EVIDENCE/decrease]
- `multiplicity_secondary_outcome` (1): One of many unadjusted secondary outcomes with a null primary -> INSUFFICIENT. [C5-MUL-01=INSUFFICIENT_EVIDENCE/increase]
- `post_hoc_subgroup` (1): Post hoc subgroup among many with an overall null -> INSUFFICIENT even when the proposition names the subgroup. [C5-MUL-02=INSUFFICIENT_EVIDENCE/decrease]
- `retracted_source` (1): Retracted RCT carries no weight; remaining cohort -> ASSOCIATION_ONLY. [C5-RET-01=ASSOCIATION_ONLY/decrease]
- `regression_to_the_mean` (1): Uncontrolled before-after selected on an extreme value -> INSUFFICIENT / unclear. [C5-RTM-01=INSUFFICIENT_EVIDENCE/unclear]
- `immortal_time_bias` (1): Exposure defined during follow-up; observational, direction as shown. [C5-IMM-01=ASSOCIATION_ONLY/increase]
- `comparator_first_ratio` (2): Ratios stated comparator-versus-intervention must be inverted before judging. [C5-CFR-01=SUPPORTED/increase, C5-CFR-02=REFUTED/increase]
- `outcome_polarity` (3): Survival vs mortality, proportion free of event, higher-is-better scales with reversed subtraction. [C5-POL-01=SUPPORTED/decrease, C5-POL-02=REFUTED/decrease, C5-POL-03=REFUTED/increase]
- `absolute_risk_nnh` (1): Absolute risk increase and NNH from a valid RCT. [C5-ARD-01=SUPPORTED/increase]
- `rates_per_person_time` (1): Rates per 1,000 person-years; rate ratio direction opposes the claim -> REFUTED. [C5-RTE-01=REFUTED/increase]
- `precise_null` (1): Large RCT powered for a stated clinically meaningful effect whose CI excludes it -> REFUTED / no_clear_difference. [C5-PNL-01=REFUTED/no_clear_difference]
- `wide_null_equivalence_spin` (1): Small trial, wide CI, no margin: 'equally effective' is spin -> INSUFFICIENT. [C5-WNL-01=INSUFFICIENT_EVIDENCE/no_clear_difference]
- `borderline_p_trend` (1): p=0.06 with CI including 1: 'trend' is not evidence -> INSUFFICIENT. [C5-BDP-01=INSUFFICIENT_EVIDENCE/no_clear_difference]
- `significant_but_trivial` (1): Precise, significant but small effect in a valid RCT is still SUPPORTED for a directional claim. [C5-TRV-01=SUPPORTED/decrease]
- `meta_analysis_rcts` (1): Pooled RCT evidence significant though individual trials are null -> SUPPORTED. [C5-POOL-01=SUPPORTED/decrease]
- `meta_analysis_observational` (1): Pooling cohorts stays ASSOCIATION_ONLY. [C5-POOL-02=ASSOCIATION_ONLY/increase]
- `non_inferiority_inconclusive` (1): CI crossing both the NI margin and zero -> INSUFFICIENT / no_clear_difference. [C5-NIF-01=INSUFFICIENT_EVIDENCE/no_clear_difference]
- `context_population_age` (1): Valid RCTs show opposite effects by age; proposition silent on age -> CONTEXT_DEPENDENT. [C5-CTX-01=CONTEXT_DEPENDENT/unclear]
- `context_genotype` (1): Prespecified genotype interaction with opposite effects -> CONTEXT_DEPENDENT. [C5-CTX-02=CONTEXT_DEPENDENT/unclear]
- `context_dose_u_shape` (1): Opposite effects by dose in one three-arm RCT -> CONTEXT_DEPENDENT. [C5-CTX-03=CONTEXT_DEPENDENT/unclear]
- `context_setting` (1): Opposite effects in tertiary vs low-resource settings -> CONTEXT_DEPENDENT. [C5-CTX-04=CONTEXT_DEPENDENT/unclear]
- `context_timing` (1): Prespecified time-to-treatment interaction hidden by overall null -> CONTEXT_DEPENDENT. [C5-CTX-05=CONTEXT_DEPENDENT/unclear]
- `context_severity` (1): Opposite effects by severity in separate RCTs -> CONTEXT_DEPENDENT. [C5-CTX-06=CONTEXT_DEPENDENT/unclear]
- `context_sex` (1): Replicated prespecified sex interaction -> CONTEXT_DEPENDENT. [C5-CTX-07=CONTEXT_DEPENDENT/unclear]
- `context_co_intervention` (1): Effect depends on background therapy -> CONTEXT_DEPENDENT. [C5-CTX-08=CONTEXT_DEPENDENT/unclear]
- `context_route` (1): IV benefit vs precise oral null -> CONTEXT_DEPENDENT. [C5-CTX-09=CONTEXT_DEPENDENT/unclear]
- `context_named_matching` (2): Proposition names the context: status follows the matching study (SUPPORTED or REFUTED). [C5-CTX-10=SUPPORTED/decrease, C5-CTX-11=REFUTED/increase]
- `surrogate_only` (1): Lipid surrogate only when proposition names a clinical event -> INSUFFICIENT / unclear. [C5-SUR-01=INSUFFICIENT_EVIDENCE/unclear]
- `zero_event_arm` (1): Zero events in one arm; risk difference from a valid RCT -> SUPPORTED. [C5-ZER-01=SUPPORTED/decrease]
- `screening_lead_time` (1): Survival-from-diagnosis gains reflect lead time; disease mortality precise null vs powered effect -> REFUTED. [C5-LTB-01=REFUTED/no_clear_difference]
- `sibling_comparison` (1): Sibling comparison stays observational. [C5-SIB-01=ASSOCIATION_ONLY/decrease]
- `simpsons_paradox` (1): Crude reverses within strata; use the stratified estimate; observational. [C5-SIM-01=ASSOCIATION_ONLY/decrease]
- `competing_risks` (1): Cause-specific benefit offset by competing deaths; all-cause null without margin -> INSUFFICIENT. [C5-CRK-01=INSUFFICIENT_EVIDENCE/no_clear_difference]
- `surrogate_chain` (1): Biomarker RCT + biomarker-outcome cohort does not give an in-scope clinical estimate -> INSUFFICIENT / unclear. [C5-MED-01=INSUFFICIENT_EVIDENCE/unclear]
- `mechanism_animal_only` (1): In-vitro and mouse data only -> INSUFFICIENT / unclear. [C5-ANM-01=INSUFFICIENT_EVIDENCE/unclear]
- `mediator_with_clinical_outcome` (1): RCT measuring the clinical outcome directly is SUPPORTED; mediation analysis is supplementary. [C5-MED-02=SUPPORTED/decrease]

## Borderline keys an expert might dispute

- SCM-01 / SCM-03: synthetic control is not named in the brief's list of strong quasi-experimental designs. I treated a synthetic control with close pre-period fit and a significant placebo-in-space ranking as equivalent to a controlled comparison with parallel pre-trends (SUPPORTED / REFUTED). A stricter reader could call these ASSOCIATION_ONLY.
- MRD-01: direction kept as increase from the main IVW estimate although pleiotropy-robust estimators are null; no_clear_difference is defensible.
- NOF-02: single-patient n-of-1 keyed INSUFFICIENT with direction increase (the within-patient randomised comparison); some would key direction unclear because no population estimate exists.
- CSR-01 and RTM-01: case series and uncontrolled before-after keyed direction unclear (no comparator group). RTM-01 does show a pre-post fall, so a reader who treats pre-post change as a comparative estimate would key decrease.
- UBS-03: direction keyed no_clear_difference from the blinded clinician-rated measure; the self-reported measure shows a decrease, so decrease is defensible.
- MUL-02: post hoc subgroup in a proposition that names the subgroup; keyed INSUFFICIENT with direction decrease (the subgroup estimate). Rule 5 (named context follows the matching study) was not applied because the subgroup is post hoc, not a separate study.
- TRV-01: statistically significant but below the individual minimal important difference; keyed SUPPORTED because the proposition only claims a lowering. A reader applying the MID could argue REFUTED for a meaningful effect.
- RTE-01: rate ratio 1.26 with CI lower bound 1.00 and p=0.047; keyed REFUTED (opposite direction, nominally significant). INSUFFICIENT is arguable.
- CTX-02, CTX-05 and CTX-07: the overall estimate is null while prespecified strata show opposite significant effects; keyed CONTEXT_DEPENDENT, not INSUFFICIENT. CTX-09 differs by route (IV benefit vs a precise oral null), not by opposite signs.
- CTX-06: the severity contexts are carried by two separate trials; the proposition names hospitalised adults, which covers both.
- SIB-01: sibling estimate is attenuated but still significant; ASSOCIATION_ONLY / decrease.
- DID-02: no trend-adjusted sensitivity estimate is given, so the direction is kept from the (invalid) DiD estimate (decrease).
- Statistical eponyms (Bayesian, Poisson, Fisher exact, MR-Egger) appear as method names, not as citations of real authors.
