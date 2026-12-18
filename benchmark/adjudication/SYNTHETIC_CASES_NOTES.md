# Synthetic controlled cases v1

File: `cases.v1.jsonl` (60 cases, one JSON object per line, UTF-8). All cases are `origin: synthetic_controlled`; all sources are invented, titled "[Synthetic] ...", with no DOI/PMID/trial-registry numbers, journals, real authors or real trial names. Drug and exposure names are made up (e.g. zelvoratide, compound QX-7, travosine) or generic (walking programme, screen time). Written from the brief alone; no repository files were read.

## Counts
- Causal track (CAU-A..J): 30 cases, 3 per family.
- Contradiction track (CON-A..J): 30 cases, 3 per family.
- Split: case 01-02 of each family = development (40); case 03 = holdout (20).

Expected causal_status (all 60): SUPPORTED 14, REFUTED 9, ASSOCIATION_ONLY 13, INSUFFICIENT_EVIDENCE 18, CONTEXT_DEPENDENT 6.

## Conventions used
- CONTEXT_DEPENDENT cases use `direction: "unclear"`, with key_points saying which subgroup/dose/time shows which effect.
- The contradiction-class list has no dose class, so CON-F (different_dose) uses HETEROGENEITY (effect varies by dose).
- REFUTED with `no_clear_difference` is used only where a prespecified margin/MID is stated and the CI excludes it (CAU-G-02, CAU-I-01, CON-D-02, CON-F-03); other REFUTED cases show a significant effect in the opposite direction. Observational nulls and nulls without a margin are INSUFFICIENT_EVIDENCE.

## Borderline cases (labels a reasonable reviewer might dispute)
- CAU-D-01: the association disappears after adjustment. Labelled INSUFFICIENT_EVIDENCE / no_clear_difference. ASSOCIATION_ONLY is arguable for the crude result, but the adjusted estimate shows no association.
- CAU-F-01/02/03: direction labelled "unclear" because the causal direction is ambiguous, even though the observed association has a sign.
- CAU-I-03: a flawed small RCT vs a large adjusted cohort. INSUFFICIENT_EVIDENCE / unclear. Some reviewers might lean to "no_clear_difference".
- CON-B-01..03: HETEROGENEITY chosen. DIFFERENT_POPULATION is a reasonable alternative, since the groups are age/setting strata.
- CON-E-01: the proposition gives no time frame, so CONTEXT_DEPENDENT. If a grader assumes long-term weight is the relevant outcome, INSUFFICIENT_EVIDENCE could be argued.
- CON-G-01: whole-trial null vs a post-hoc subgroup of the same trial. Class DIFFERENT_POPULATION; HETEROGENEITY or POSSIBLE_CONTRADICTION are arguable. The status (INSUFFICIENT_EVIDENCE) is firm.
- CON-G-03: whole-trial benefit vs a small subgroup with no interaction. Class NULL_VS_POSITIVE (the subgroup CI includes the main estimate). The proposition targets the whole population, so SUPPORTED.
- CON-I-01: a biased pooled review vs a large null trial with no margin. INSUFFICIENT_EVIDENCE / no_clear_difference, class POSSIBLE_CONTRADICTION. Some would call it REFUTED or METHODOLOGICAL_DISAGREEMENT.
- CON-J-02: ITT vs per-protocol analyses of the same trial. Classed METHODOLOGICAL_DISAGREEMENT, though it is also a single-cohort (overlap) situation; key_points name both.
- CON-H-02: two reports from one trial (612 vs 608 participants). SUPPORTED on the strength of one adequately sized RCT.

## Deliberate naive-reading traps
Reversed group order (CAU-B-02, CAU-B-03, CON-A-02), "lower event-free proportion" meaning more events (CAU-C-03), the same scale described with opposite polarity (CON-A-03), authors' overstated causal or null conclusions (CAU-A-03, CAU-G-01, CAU-G-03, CON-C-02, CON-H-03), a surrogate or different compound standing in for the outcome (CAU-E-03, CAU-J-02, CAU-J-03), and newer-but-weaker studies (CON-I-03).
