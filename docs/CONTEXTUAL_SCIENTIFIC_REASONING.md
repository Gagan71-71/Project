# Contextual scientific reasoning (issue #214)

`src/sycophancy_search/scientific_context.py` reads a claim inside the paper that states it. It is
deterministic, offline and free to run. It is an aid to reading, not expert review.

## How it works

1. `build_context_packet(record, claim)` collects the claim sentence, the sentences around it, section,
   study design, population, sample size, intervention, comparator, outcome, time window, effects,
   uncertainty, limitations, power and analysis status. Each extracted field has an exact quote and
   character offsets that `verify_locator` can recheck. Anything not found goes in `missing_context`.
2. `interpret_claim(packet)` returns one classification, the evidence for and against it, flags,
   missing context, confidence, abstention reasons and what to verify next.

| Classification | Needs |
|---|---|
| `causal_evidence` | Effect wording, or a comparison of randomised arms, plus a randomised or quasi-experimental design |
| `direct_causal_assertion` | The authors state an effect but the design does not support causation, or is not stated (then it abstains) |
| `temporal_association` | A change reported after something, without a causal design |
| `observational_association` | Association wording |
| `predictive_relationship` | Prediction or discrimination wording |
| `mechanistic_hypothesis` | Hedged wording |
| `null_finding` | No significant difference, or an interval that includes no effect whatever the wording says |
| `equivalence_finding` | Equivalence or non-inferiority wording **and** a stated margin |
| `insufficient_context` | Anything else; it abstains |

A null finding also gets a `null_interpretation`: inconclusive, evidence against a large effect, or no
difference detected. None of them says "no effect".

Relative and absolute effects stay separate. Baseline risk is reported only when the paper states it.
Estimates outside their interval, reversed bounds and p-values that contradict the interval are flagged
and left as written.

## Where it is used

- `claim_verification.verify_claim_checked` reads the decisive quote in context. The reading can lower an
  outcome (`context_does_not_support_causal_claim`, `subgroup_result_generalised`). It can never raise one.
- Evidence Lab has a panel, "Read a claim in its paper's context".
- A REST route is not included. Routes must be listed in the access-control permission table, which is a
  protected file, so that change is proposed separately.

## Validation

```bash
python -m pytest -q tests/contextual tests/claims
python benchmark/contextual_reasoning_benchmark.py --output contextual_results.json
```

`benchmark/contextual/context_pairs.v1.jsonl` holds 44 synthetic cases in 22 pairs. Each pair changes one
thing. Expected answers were written before the first run. No DOI, pair or claim is in both splits.

| Split | Cases correct | Pairs correct | False causal upgrades | False causal rejections | Valid locators |
|---|---|---|---|---|---|
| Development | 24 of 24 | 12 of 12 | 0 of 15 | 0 of 9 | 38 of 38 |
| Holdout | 19 of 20 | 9 of 10 | 0 of 13 | 0 of 7 | 30 of 30 |

The holdout miss is `h7-b`. On the first run "impaired" was not recognised and the reader abstained. After the change
below it is read as causal evidence, but its direction stays unknown, so the case still counts as wrong.

Changes made after the first holdout run:

- Unit tests found two defects: active-voice "randomly assigned", and "percentage points" read as "percent".
- Development rows of the expert-labelled Yu 2019 data showed that the reader ignored causal wording the shared triage
  already knows, and read recommendations as findings. Both were fixed. Holdout cases were not used to choose either change,
  but the first one also affects `h7-b`.

**These are synthetic results written by the implementer. They are not an estimate of accuracy on real
papers.** Expert-labelled results are in the benchmark pull request for issue #217.

## Known limits

- English only. Patterns miss unusual phrasing; the reader then abstains or lists the field as missing.
- The text supplied decides what can be found. An abstract rarely states power or limitations.
- Tables and figures are not read.
- Confidence levels are fixed rules, not probabilities. Calibration is not reported.
- `sample_size` is the largest count stated. Arm sizes are in `all_reported`.
