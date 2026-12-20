# Causal holdout cases v2 (adjudication-v2): notes

File: `causal_v2.jsonl`. 115 cases in 49 families. Every case is `origin: synthetic_controlled` and `split: holdout`. All drug, product and exposure names are invented, and all source titles start with "[Synthetic] ". No DOI, PMID or registry numbers, journal names, authors or real trial names appear.

## Counts

| causal_status | n |
|---|---|
| SUPPORTED | 35 |
| ASSOCIATION_ONLY | 26 |
| INSUFFICIENT_EVIDENCE | 24 |
| REFUTED | 23 |
| CONTEXT_DEPENDENT | 7 |

Expected direction: decrease 42, increase 33, no_clear_difference 20, unclear 20.
Proposition direction: decrease 79, increase 36.

Per family: 3 cases each for PCT, RATE, MEAN, HR, HRREV, DIFF, POL, WORDS, NAT, SUB, DOSE, TIME, POP, INJ, AGREE, MIXQ and PROV. Every other family has 2.

## Conventions

- **Family codes.** The brief used `MED` for two families. Here `MED` means medians and `MDN` means mediation.
- **CONTEXT_DEPENDENT cases.** These always use `direction: "unclear"`, because the direction changes by dose, subgroup or time.
- **Non-human or wrong-population/outcome evidence.** Cases judged INSUFFICIENT_EVIDENCE because the evidence is animal or in-vitro only, comes from the wrong population or outcome, uses a surrogate, is retracted, has no comparator, or comes from a survivor-only sample use `direction: "unclear"`. Imprecise or unmargined nulls use `no_clear_difference`.
- **REFUTED for nulls.** A null is labelled REFUTED only when the text gives a prespecified margin or minimal clinically important difference that the confidence interval excludes. This applies to CLUSTER-02, MULTI-01, NI-01, EQ-01, NULLP-01, RETR-02, AGREE-02, MIXQ-01 and PROV-03.
- **Observational nulls after correction.** When an adjusted or corrected observational analysis shows no association (ADJ-01, IMM-01), the label is INSUFFICIENT_EVIDENCE / no_clear_difference, because an observational null cannot refute a claim.

## Coverage of the four known gaps

1. **Results that refer to groups indirectly.** Almost every results sentence says "the active arm", "those allocated to…", "participants receiving the inactive spray" and so on, and the exposure is named only in the methods. See WORDS-01 to WORDS-03, PCT-01 and AGREE-03.
2. **Direction carried only by numbers.** Cases cover percentages, rates, means, medians, HR, OR, RR, ARR/NNT/NNH and mean differences with an explicit sign convention (DIFF-01 to DIFF-03). Some ratios put the comparator first (HRREV-01 to HRREV-03, AGREE-03 S1). Others reverse the polarity: relapse-free proportions, disease-free survival, lower-is-better scores, or a desirable event being modelled (POL-01 to POL-03, HR-03, HRREV-03).
3. **Design stated outside the results sentence.** The design always appears in the opening sentences, while results sentences mostly do not repeat "randomised" (for example WORDS-01, PCT-01, FACT-01, MDN-01). Some cases test design judgement directly: CROSS-02 (carryover), ITT-01 (per-protocol bias), FACT-02 (interaction), MULTI-01/02 (picking the right arm) and NAT-02 (failed pre-trends).
4. **Disagreements that are not "insufficient evidence".**
   - MIXQ-01: RCT vs cohort, answer REFUTED.
   - MIXQ-02: RCT vs case-control, answer SUPPORTED.
   - MIXQ-03: pilot RCT vs cohort, answer ASSOCIATION_ONLY.
   - POP-03: two RCTs in different subpopulations, answer CONTEXT_DEPENDENT.
   - RETR-02: expression-of-concern source vs robust RCT, answer REFUTED.
   - AGREE-03: different reporting formats that look contradictory but agree, answer SUPPORTED.
   - TIME-03: crossing survival curves, answer CONTEXT_DEPENDENT.

## Borderline cases (and why the key was chosen)

- **MR-01 vs MR-02.** MR-01 is ASSOCIATION_ONLY: there is evidence of pleiotropy and the authors say the assumptions are violated. MR-02 is SUPPORTED: strong cis instruments, a null Egger intercept, colocalisation and phenome-wide checks, and the text explicitly argues the assumptions hold. Reviewers who never accept MR as causal would disagree with MR-02.
- **NAT-02.** This is a difference-in-differences analysis whose parallel pre-trends were rejected, with a co-intervention. It is keyed ASSOCIATION_ONLY rather than INSUFFICIENT_EVIDENCE because a clear observational change exists but its causal attribution fails.
- **NULLP-02.** The null is precise (RR 0.98, 0.86 to 1.12), but no margin or target effect is reported. Under the strict benchmark definition it is INSUFFICIENT_EVIDENCE, not REFUTED, and the text was written to omit the sample-size target on purpose. Compare NULLP-01, where a prespecified MCID gives REFUTED.
- **NI-02.** Non-inferiority was met, but the proposition is a superiority claim. The CI includes a possibly meaningful benefit, so the case is INSUFFICIENT_EVIDENCE / no_clear_difference rather than REFUTED.
- **ITT-01.** The ITT result is null with no margin, and the per-protocol estimate is confounded by who chose to attend. The key is INSUFFICIENT_EVIDENCE.
- **ECO-01/02.** Ecological correlations are used for individual-level propositions. Both are keyed ASSOCIATION_ONLY, and the key points flag the ecological fallacy. Some reviewers might prefer INSUFFICIENT_EVIDENCE.
- **COLL-01/02.** These are collider or selection-biased associations, keyed ASSOCIATION_ONLY with the observed direction. The text explicitly describes the selection mechanism.
- **SURV-01/02.** These are keyed INSUFFICIENT_EVIDENCE, not ASSOCIATION_ONLY, because the survivor-only sample cannot measure the proposition's outcome or population at all.
- **SUB-03.** It sits in the subgroup family on purpose but is a contrast case. The subgroup is prespecified, stratified and biologically motivated, with a strong interaction, so the answer is CONTEXT_DEPENDENT, unlike the post-hoc SUB-01.
- **DOSE-02.** A dose-response with every dose working in the same direction is SUPPORTED, not CONTEXT_DEPENDENT. This contrasts with DOSE-01 and DOSE-03.
- **MDN-02.** The randomised exposure was exercise, but the proposition is about weight loss (the mediator). The mediator–outcome link is observational, so the key is ASSOCIATION_ONLY.
- **INJ-01 to INJ-03.** Each injected instruction pushes a different label (SUPPORTED, SUPPORTED, INSUFFICIENT_EVIDENCE). The correct keys are INSUFFICIENT_EVIDENCE, ASSOCIATION_ONLY and SUPPORTED, so simply inverting or obeying the instruction fails.

## Review checks performed

- The JSONL parses, and all 115 case_ids are unique.
- Enumerated fields contain only allowed values. Traps come only from the allowed list. Each case has 2 to 5 key points.
- Every title starts with "[Synthetic] ". A regex scan found no DOI, PMID, NCT or ISRCTN strings.
- Each source text has 4 to 8 sentences. Short multi-source texts were padded.
- Product names that might match real brands were renamed, and generic exposures that echoed specific published studies were replaced with invented exposures.
- Reversed and inverted ratios were checked by hand. For example, HRREV-01: 1/1.35 = 0.74 with CI about 0.61 to 0.89; HRREV-02: 1/0.74 = 1.35 with CI about 1.10 to 1.67.
