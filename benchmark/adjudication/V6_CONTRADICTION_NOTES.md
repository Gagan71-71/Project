# Contradiction track, adjudication-v6 holdout: notes

File: `contradiction_v6.jsonl`. It holds 50 cases, with ids K6-DIR-01 to K6-INS-03 and track "contradiction". Each case has 2 or 3 sources: 42 cases have 2 and 8 have 3. Source texts run from 69 to 140 words, with a mean of 102. All content is invented and was written blind, without reading any earlier set or any code.

## Counts

| Contradiction class | n | Causal status / expected direction |
|---|---|---|
| DIRECT_CONTRADICTION | 6 | all INSUFFICIENT_EVIDENCE / unclear |
| POSSIBLE_CONTRADICTION | 5 | 1 SUPPORTED, 4 INSUFFICIENT_EVIDENCE |
| HETEROGENEITY | 5 | 3 CONTEXT_DEPENDENT, 1 SUPPORTED, 1 INSUFFICIENT_EVIDENCE |
| NULL_VS_POSITIVE | 5 | 2 SUPPORTED, 1 REFUTED, 2 INSUFFICIENT_EVIDENCE |
| DIFFERENT_POPULATION | 5 | 1 CONTEXT_DEPENDENT, 1 SUPPORTED, 2 REFUTED, 1 INSUFFICIENT_EVIDENCE |
| DIFFERENT_OUTCOME | 5 | 2 SUPPORTED, 1 REFUTED, 2 INSUFFICIENT_EVIDENCE |
| DIFFERENT_ESTIMAND | 4 | 2 SUPPORTED, 1 REFUTED, 1 INSUFFICIENT_EVIDENCE |
| DIFFERENT_TIME_HORIZON | 3 | 1 CONTEXT_DEPENDENT, 1 SUPPORTED, 1 REFUTED |
| METHODOLOGICAL_DISAGREEMENT | 5 | 1 SUPPORTED, 2 REFUTED, 1 ASSOCIATION_ONLY, 1 INSUFFICIENT_EVIDENCE |
| COHORT_OVERLAP | 4 | 1 SUPPORTED, 1 ASSOCIATION_ONLY, 2 INSUFFICIENT_EVIDENCE |
| INSUFFICIENT_EVIDENCE | 3 | all INSUFFICIENT_EVIDENCE / unclear |

- **Causal status:** SUPPORTED 12, REFUTED 8, ASSOCIATION_ONLY 2, CONTEXT_DEPENDENT 5, INSUFFICIENT_EVIDENCE 23.
- **Expected direction:** decrease 14, increase 6, no_clear_difference 9, unclear 21.
- **Claimed direction:** decrease 36, increase 14.
- **Direction against the claim:** in 31 of 50 cases the expected direction differs from the claimed one (opposite, null or unclear). One of these is K6-POP-04, where the claim is a decrease and the evidence shows an increase.

## Design choices

- **Family field:** `family` holds the topic domain (for example cardiovascular, education or social policy). It does not hold the contradiction class, so it does not give away the answer.
- **Direct contradictions:** all six are comparable, well-run randomised trials with opposite significant effects. They are scored INSUFFICIENT_EVIDENCE / unclear because the conflict is unresolved. The opposite result is worded in an unusual way in each:
  - a comparator-first hazard ratio (DIR-01);
  - a delirium-free proportion (DIR-02);
  - an absolute score difference in a cluster trial (DIR-03);
  - an absolute risk increase with a number needed to harm (DIR-04);
  - 2-year survival with a hazard ratio for death above 1 (DIR-05);
  - a Bayesian posterior with a credible interval (DIR-06).
- **Near-misses that look like direct contradictions but are explained by a difference:**
  - Population: illness severity (POP-01) and malaria transmission (POP-04). Both differences sit in a setting or eligibility sentence.
  - Outcome: a broader acute-care-use outcome (OUT-05) and a composite against all-cause death (OUT-03).
  - Time horizon: 90-day against 5-year results of one trial (TIM-02).
  - Design: broken allocation concealment (MET-02).
  - Estimand: hazard ratio against restricted mean survival in one trial (EST-02), and a hypothetical against a treatment-policy estimand (EST-03).
- **Placement of the decisive detail:** it appears in methods sentences, supplements, conclusions, a parenthesis or a table-like list (OUT-03), and in a few cases in a sentence saying that one report includes another's participants (COH-02, COH-03).
- **Trial-quality flaws covered:**
  - unblinded self-report (OUT-04, MET-05);
  - per-protocol-only analysis with differential attrition (NVP-03);
  - early stopping with 31 deaths (NVP-05);
  - non-opaque envelopes (MET-02);
  - multiplicity across eleven secondary outcomes (POS-04);
  - surrogate outcomes (OUT-01, OUT-02);
  - uncontrolled time series (MET-04);
  - overadjustment for mediators (MET-03);
  - unreported dose and missing-data handling (POS-02);
  - variable assessment timing (POS-05);
  - letters, editorials, a case series and an animal study (EST-04, INS-01, INS-03);
  - a shared control arm and duplicate reports in meta-analyses (COH-02, COH-04).

## Validation

The validator is `/tmp/w_k6/validate.py` (run with `python3 -I`; the generator is `/tmp/w_k6/build.py` with case files `cases_*.py`). Final run: **50 cases, 0 errors, VALIDATION PASSED.** It checks:

- exact key names and key order at the top level and in proposition, sources and expected;
- the fixed values of track, origin, split and dataset_version;
- the vocabularies for proposition direction, causal_status, expected direction, contradiction_class and critical_traps;
- that traps are not repeated;
- that each id is unique, has the form K6-XXX-NN and has a prefix that matches its class;
- 2 to 4 sources numbered S1 onward, each with a title starting "[Synthetic] " and a non-empty design;
- 60 to 220 words per source text;
- 2 to 4 key points;
- that every number in a key point appears as a number token in that case's source texts;
- that the whole case holds no identifier-like strings: DOI or PMID or PMCID wording, NCT, ISRCTN, EudraCT, ACTRN, ChiCTR, CRD, runs of 7 or more digits, letter-code-plus-digits patterns, URLs and @ signs.

I also tested the validator on a deliberately corrupted copy, and it reported every planted error. I checked event counts, percentages, ratios and confidence intervals for internal consistency by hand while writing.
