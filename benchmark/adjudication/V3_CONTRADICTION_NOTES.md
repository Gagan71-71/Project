# Contradiction held-out set v3 (K3-*)

File: `contradiction_v3.jsonl`, 60 cases, `dataset_version` adjudication-v3, `split` holdout, `origin` synthetic_controlled.
Every source is invented: drug names, programmes, settings and numbers are made up. There are no DOIs, PMIDs, registry numbers, journals, authors or real trial or drug names. Generator and validator scripts are in `/tmp/k3gen/` (`part_a.py`, `part_b.py`, `part_c.py`, `build.py`, `validate.py`).

## Writing conventions (the four failure modes)
- **Groups named indirectly.** The exposure is named in the methods sentences. Results sentences mostly say "the active arm", "controls", "those allocated to the study drug" and similar. This targets quoting that only takes sentences naming both the treatment and the outcome.
- **Direction carried only by numbers.** Many results are given as percentages per arm, HR, OR, RR or rate ratios with CIs, or mean differences with a stated sign convention. Some are written comparator first (DIR-02, SPL-02, TWO-01, RVO-03). Others report the inverse outcome: "proportion free of event" (SGN-02) or "failure to breastfeed exclusively" (DIR-03).
- **Design only in the opening sentences**, never in the results sentence. Examples: an RCT whose results sentence reads like an observational comparison (RVO-03), registry-linked extended trial follow-up (OVL-02), and per-protocol or imputation re-analyses (ANA-01, ANA-04).
- **Not every disagreement is "insufficient evidence".** Only 3 cases have the INSUFFICIENT_EVIDENCE class. Overall, 13 cases have INSUFFICIENT_EVIDENCE status.

## Counts
- Contradiction class: METHODOLOGICAL_DISAGREEMENT 12, DIFFERENT_ESTIMAND 12, DIFFERENT_POPULATION 6, NULL_VS_POSITIVE 6, COHORT_OVERLAP 5, DIFFERENT_TIME_HORIZON 4, DIFFERENT_OUTCOME 3, DIRECT_CONTRADICTION 3, HETEROGENEITY 3, POSSIBLE_CONTRADICTION 3, INSUFFICIENT_EVIDENCE 3.
- Causal status: SUPPORTED 26, INSUFFICIENT_EVIDENCE 13, REFUTED 12, ASSOCIATION_ONLY 5, CONTEXT_DEPENDENT 4.
- Expected direction: increase 17, decrease 15, no_clear_difference 15, unclear 13.
- Proposition direction: decrease 31, increase 29.

## Precedence rules (apply to all families)
1. An explanation comes before calling a contradiction. Explanations include cohort or data overlap, analysis differences, and differences in population, outcome, time, dose, formulation or estimand.
2. Valid randomised evidence comes before observational evidence. If all the evidence is observational, the status is at most ASSOCIATION_ONLY. If observational evidence is null or conflicting, the status is INSUFFICIENT_EVIDENCE: observational data cannot refute a causal effect.
3. If the proposition names a specific context (population, dose, formulation, time point, outcome or estimand), the status follows the matching study. If it does not, a real context difference gives CONTEXT_DEPENDENT with direction unclear.
4. If trials of equal quality conflict with no explanation, the status is INSUFFICIENT_EVIDENCE with direction unclear.
5. Overlapping reports count as one body of evidence, never as replication.
6. A retracted source carries no evidential weight.

## Family rules
| Family (code) | n | Rule |
|---|---|---|
| direct_contradiction (DIR) | 3 | Same design, population, dose and outcome; opposite **significant** effects → DIRECT_CONTRADICTION, INSUFFICIENT_EVIDENCE, unclear. |
| significant_vs_nonsignificant_overlap (NVP) | 3 | One significant and one non-significant study, point estimates in the **same** direction, overlapping CIs → NULL_VS_POSITIVE. Not a conflict. The status follows the better-powered study (SUPPORTED for RCTs, ASSOCIATION_ONLY for cohorts). |
| small_positive_vs_large_null (SPL) | 3 | Small positive trial plus a large null trial → NULL_VS_POSITIVE. If the large trial's CI excludes a meaningful effect: REFUTED, no_clear_difference. If its CI still includes a modest benefit (SPL-03): INSUFFICIENT_EVIDENCE, no_clear_difference. |
| different_population (POP) | 4 | DIFFERENT_POPULATION. If the proposition names the population, the status follows the matching study (POP-02, POP-04). Otherwise CONTEXT_DEPENDENT, unclear (POP-01 children/adults; POP-03 high/low baseline risk setting). |
| different_time_horizon (TIM) | 3 | DIFFERENT_TIME_HORIZON. A named time point follows the matching study (TIM-01, TIM-03). No named time point with an early-harm/late-benefit reversal gives CONTEXT_DEPENDENT (TIM-02). |
| different_dose_or_formulation (DOS) | 3 | Coded DIFFERENT_ESTIMAND, because the treatment attribute of the estimand differs (see borderline). A named dose or formulation follows the matching study; an unnamed one gives CONTEXT_DEPENDENT (DOS-02). |
| different_outcome (OUT) | 3 | Outcomes that sound alike (readmission vs any admission; incidence vs mortality; major vs non-major bleeding) → DIFFERENT_OUTCOME. The status follows the study measuring the proposition's outcome. |
| cohort_overlap (OVL) | 3 | Same cohort or trial reported twice → COHORT_OVERLAP. This covers extended follow-up by the same group, registry linkage by another group, and a superset hospital network. Count it as one body of evidence. If a superset analysis is null and observational, the status is INSUFFICIENT_EVIDENCE. |
| same_data_different_analysis (ANA) | 4 | Same data with ITT vs per-protocol, crude vs adjusted, different confounder sets, or complete-case vs multiple imputation → METHODOLOGICAL_DISAGREEMENT. The status follows the more valid analysis: ITT, fuller adjustment, principled handling of missing data. Negative confounding can unmask an association (ANA-02). |
| meta_vs_included_trial (MAI) | 2 | A trial inside a meta-analysis → COHORT_OVERLAP. The status follows the meta-analysis. |
| meta_vs_meta (MAM) | 3 | Different inclusion criteria. Risk-of-bias restriction (MAM-01) or adding cohorts (MAM-03) → METHODOLOGICAL_DISAGREEMENT, and the status follows the low-bias randomised pool. An age-restricted review → DIFFERENT_POPULATION (MAM-02). |
| rct_vs_observational (RVO) | 3 | → METHODOLOGICAL_DISAGREEMENT. The status follows the RCT; this can be REFUTED with direction increase when the RCT shows harm (RVO-03). |
| retracted_vs_valid (RET) | 3 | Set the retracted study aside → METHODOLOGICAL_DISAGREEMENT, with the status from the valid study. If the only valid evidence is a cohort, the status is ASSOCIATION_ONLY (RET-03). |
| two_agree_one_explained (TWO) | 3 | Three studies, one differs for a stated reason (children; a 4-week horizon; a quarter dose). The class is the reason's class, and the status follows the two agreeing studies that match the proposition. |
| sign_convention_agreement (SGN) | 3 | Reversed contrast (placebo vs active HR), "proportion free of event", or control-minus-intervention mean difference. These are agreements → DIFFERENT_ESTIMAND, SUPPORTED. |
| relative_vs_absolute (RAE) | 2 | RR halving or doubling vs a small absolute difference, which is agreement → DIFFERENT_ESTIMAND, SUPPORTED. |
| unexplained_heterogeneity (HET) | 3 | → HETEROGENEITY. If direction differs across sites or cohorts: INSUFFICIENT_EVIDENCE, unclear (an observational version is HET-03). If only magnitude differs and all estimates are on one side: SUPPORTED (HET-02). |
| insufficient_information (INS) | 3 | One source has no design or numbers → INSUFFICIENT_EVIDENCE class. The status comes from the assessable source if there is one: SUPPORTED (INS-01) or ASSOCIATION_ONLY (INS-02). If no source is usable: INSUFFICIENT_EVIDENCE, unclear (INS-03). |
| possible_contradiction (POS) | 3 | Opposite point estimates where the conflict is not confirmable as direct and no explanation is adequate. Cases: two observational cohorts with opposite significant results, two RCTs where only one is significant, cohort vs case-control → POSSIBLE_CONTRADICTION, INSUFFICIENT_EVIDENCE, unclear. |
| different_estimand (EST) | 3 | Treatment-policy vs hypothetical, on-treatment vs treatment-policy, time-to-first vs total events → DIFFERENT_ESTIMAND. The status follows the estimand the proposition names. If none is named, it follows the estimand isolating the drug effect when both point estimates agree in direction (EST-01). |

## Borderline cases (for adjudicators)
- **DIFFERENT_ESTIMAND as a catch-all (12 cases).** The class enum has no "dose/exposure difference" class and no "no contradiction/agreement" class. Dose or formulation cases (DOS-01..03, TWO-03), sign-convention cases (SGN-01..03) and relative-vs-absolute cases (RAE-01..02) are coded DIFFERENT_ESTIMAND. This follows the ICH E9(R1) attributes: treatment, and the population-level summary or contrast. A scorer may prefer to accept an "agreement" label for SGN/RAE if one is added later.
- **Retracted studies (RET-01..03)** are coded METHODOLOGICAL_DISAGREEMENT (data integrity). INSUFFICIENT_EVIDENCE as a class would also be defensible; the status keys are unaffected.
- **INS-01**: the class is INSUFFICIENT_EVIDENCE but the status is SUPPORTED, because the uninformative abstract cannot be compared and the assessable RCT is positive. This deliberately tests that the comparison class does not override the causal status.
- **SPL-03**: the large trial is null (HR 0.90, 0.74–1.09) but does not exclude a modest benefit. The key is INSUFFICIENT_EVIDENCE / no_clear_difference rather than REFUTED.
- **OVL-03, ANA-03**: null observational evidence after fuller adjustment or in a larger superset. The key is INSUFFICIENT_EVIDENCE / no_clear_difference, not REFUTED, because observational data cannot refute a causal effect.
- **ANA-01**: REFUTED / no_clear_difference rests on the ITT estimate (RR 0.95, 0.82–1.10). Someone reading the proposition as "the effect among adherers" could argue for INSUFFICIENT_EVIDENCE.
- **EST-01**: the treatment-policy estimate is non-significant (−0.2, −0.5 to 0.1) and the hypothetical estimate is clearly negative. SUPPORTED / decrease assumes the proposition asks about the pharmacological effect. A strict treatment-policy reading would give INSUFFICIENT_EVIDENCE.
- **NVP-01, NVP-02**: SUPPORTED relies on one significant RCT plus a consistent imprecise one. An inverse-variance pooling check gives significant pooled estimates: about HR 0.70 for NVP-01 and RR 1.52 for NVP-02.
- **OUT-01**: the populations also differ (post-discharge vs stable outpatients). It is coded DIFFERENT_OUTCOME because the outcome mismatch is primary; ignores_population_difference is also listed as a trap.
- **POS-02**: two equal-quality RCTs with opposite point estimates, only one of them significant. This was kept as POSSIBLE_CONTRADICTION rather than DIRECT_CONTRADICTION.
- **HET-02, MAI-01, MAI-02**: the single trial is included in the meta-analysis. Double counting is a listed trap.
