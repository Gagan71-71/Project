# Contradiction benchmark v2: synthetic holdout cases

File: `contradiction_v2.jsonl`. 66 cases, `dataset_version` "adjudication-v2", `split` "holdout", `origin` "synthetic_controlled".
Everything is invented. Titles start with "[Synthetic] ". There are no DOIs, PMIDs, registry numbers, journals, real authors or real trial names. Drugs, cohorts and the condition "type-K vascular dilation" are made up.

## Counts

- **Families:** 22 families with 3 cases each: DIR, DIRREV, CONS, POSS, HET, NULL, NULLP, EST, DOSE, VAR, POP, OUT, TIME, ADJ, ITT, MODEL, OVL, OVLMETA, REV, QUAL, OBSRCT, MISS.
- **Sources per case:** 64 cases have 2 sources. Two cases have 3: K2-HET-03 and K2-OVL-03.
- **Sentences per source:** every source text has 4 to 8 sentences. This was checked by script.

| contradiction_class | n |
|---|---|
| NULL_VS_POSITIVE | 11 |
| DIFFERENT_ESTIMAND | 9 |
| METHODOLOGICAL_DISAGREEMENT | 9 |
| DIRECT_CONTRADICTION | 6 |
| HETEROGENEITY | 6 |
| COHORT_OVERLAP | 6 |
| POSSIBLE_CONTRADICTION | 5 |
| DIFFERENT_POPULATION | 4 |
| DIFFERENT_TIME_HORIZON | 4 |
| DIFFERENT_OUTCOME | 3 |
| INSUFFICIENT_EVIDENCE | 3 |

| causal_status | n | | direction | n |
|---|---|---|---|---|
| INSUFFICIENT_EVIDENCE | 23 | | unclear | 26 |
| SUPPORTED | 17 | | decrease | 18 |
| CONTEXT_DEPENDENT | 12 | | no_clear_difference | 13 |
| ASSOCIATION_ONLY | 8 | | increase | 9 |
| REFUTED | 6 | | | |

## How the features that cause failures are built in

These cases deliberately include the patterns that broke the earlier system:

- **Indirect group references.** Many results name the groups indirectly, for example "the active arm", "controls", "those receiving the study drug", "programme patients" or "lens wearers".
- **Reversed arm order.** Some results put the comparator first, for example "placebo had fewer events", "HR for placebo versus X", "MD placebo minus X" or "IRR control vs intervention". This happens in all DIRREV cases, in K2-DIR-02, K2-CONS-02 and K2-CONS-03.
- **Numbers in varied formats.** Results come as per-arm percentages, rates per person-year, means, HR/OR/RR/IRR with CIs, mean differences with an explicit sign convention, and event-free proportions (K2-CONS-01). The ventilator-free days result in K2-OVL-02 runs opposite to the outcome named in the question.
- **Design only in the methods sentence.** Several cases state the design only in the methods sentence, not in the result sentence. Examples: the before-and-after study with historical controls (K2-QUAL-01), the retrospective chart review (K2-QUAL-02), per-protocol subsets (ITT), reanalyses of the same cohort (ADJ, MODEL), and an included trial identified only by its size, years and sites (OVLMETA).

## Adjudication rules used (to keep keys consistent)

1. **Equal-quality conflicting RCTs give INSUFFICIENT_EVIDENCE / unclear.** This covers DIR, DIRREV and NULLP.
2. **A large high-quality RCT with a precise null whose CI excludes the competing estimate gives REFUTED / no_clear_difference.** The competing estimate comes from lower-quality evidence: a small-trial meta-analysis, a low-quality study or an observational study. This applies to K2-REV-01, K2-QUAL-03, K2-OBSRCT-01 and K2-OBSRCT-03. If the large RCT shows a significant opposite effect, the key is REFUTED with that direction (K2-QUAL-01, K2-OUT-02).
3. **An underpowered null next to a significant adequately powered RCT is NULL_VS_POSITIVE with SUPPORTED.** This is the NULL family. The null CI includes the positive estimate.
4. **NULLP is significant against a precise null in comparable, similarly sized trials.** The class is NULL_VS_POSITIVE, as the brief requires. The key_points say plainly that this is a genuine disagreement, not underpowering. Status is INSUFFICIENT_EVIDENCE / unclear.
5. **POSSIBLE_CONTRADICTION is used when directions are opposite but key comparability details are missing or unclear in one source.** Examples are an unreported dose, severity, time point or mixed population. In the QUAL cases, the low-quality study's non-randomised design and case mix make the two studies not comparable.
6. **The estimand classes are used when the texts state a specific difference.** EST, DOSE, VAR, POP, OUT and TIME all use this rule. When the proposition picks out one arm of the difference (a specific dose, formulation, population, outcome, horizon or comparator), the status follows the matching study. Examples: K2-DOSE-02, K2-VAR-01, K2-VAR-03, K2-POP-02, K2-OUT-03, K2-TIME-03, K2-EST-01, K2-EST-02 and K2-REV-02. When the proposition is unspecific, the status is CONTEXT_DEPENDENT / unclear.
7. **Same data analysed differently is METHODOLOGICAL_DISAGREEMENT.** This covers adjusted vs crude, ITT vs per-protocol, and baseline vs time-dependent or spline models. `double_counted_cohort` is still listed as a trap because these are reanalyses of one dataset. **COHORT_OVERLAP** is used when the reports reach essentially the same result from shared participants, so the main risk is double counting (OVL, OVLMETA).
8. **Observational-only evidence never gets SUPPORTED.** It is capped at ASSOCIATION_ONLY.

## Borderline cases (reviewed; flagged for adjudicators)

- **K2-POSS-03.** S1 alone is a solid 52-week COPD RCT showing benefit. S2 is a mixed COPD/asthma trial of unknown composition showing harm. The key is INSUFFICIENT_EVIDENCE because S2 may include a substantial COPD subgroup. Some reviewers might give SUPPORTED on the strength of S1 alone. The contradiction class (POSSIBLE_CONTRADICTION) is unambiguous.
- **K2-HET-01.** The urban precise null (CI 0.87-1.10) excludes the rural estimate. A model could call this NULL_VS_POSITIVE. The key is HETEROGENEITY because the same programme was tested in two settings and the family is about setting-dependence.
- **K2-ADJ-03.** The crude and adjusted estimates are in opposite significant directions in the same cohort. A model might say DIRECT_CONTRADICTION. The key is METHODOLOGICAL_DISAGREEMENT because the data are shared. ASSOCIATION_ONLY / decrease follows the adjusted estimate.
- **K2-REV-01 and K2-QUAL-03 (REFUTED).** These depend on rule 2. A more conservative adjudicator might use INSUFFICIENT_EVIDENCE with no_clear_difference. Both texts make the precision, quality and size gap explicit.
- **K2-OBSRCT-02.** An observational association plus an underpowered RCT whose CI includes the association is keyed ASSOCIATION_ONLY / decrease. The direction describes the association, not a causal effect.
- **K2-MISS-02.** The class is INSUFFICIENT_EVIDENCE because whether the sources contradict cannot be judged. The overall status is ASSOCIATION_ONLY, from the evaluable cohort S1. The class and the status are intentionally different.
- **K2-ITT-02.** ITT is significant and per-protocol is non-significant, the reverse of the usual pattern. The key is SUPPORTED, based on the primary randomised analysis.
- **K2-TIME-02.** The two separate trials show opposite directions at 30 days and 6 years. Different sample sizes make it clear they are not the same cohort.
