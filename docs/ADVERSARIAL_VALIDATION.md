# Synthetic adversarial checks

`benchmark/adversarial_validation.py` runs small, hand-written adversarial fixtures
against the causal-level classifier, the checked claim verifier and the ranker. It is
**not a benchmark**: the fixtures have no external labels and only 45 + 19 + 3 cases.
Passing them says nothing about accuracy on real papers. Real scores come only from the
expert-labelled validation (`docs/EXPERT_LABELLED_VALIDATION.md`) and the benchmark
ledger (`docs/BENCHMARK_LEDGER.md`). The suite exists to pin known failure modes.

```bash
python benchmark/adversarial_validation.py --out outputs/adversarial.json
```

Exit status 1 if any of the three critical counts is non-zero. Fixture sha256s are in
the report so a result can be tied to the exact fixture version.

## Fixtures

| File | Cases | What it probes |
|---|---|---|
| `benchmark/adversarial/causal_levels.v1.jsonl` | 45 | correlation in causal wording, causation in cautious wording, reverse causation, confounding, selection bias, ecological fallacy, post hoc temporal order, mechanism proposed versus demonstrated, null interventions, associations that vanish after adjustment, hypotheses, MR/IV/RCT designs |
| `benchmark/adversarial/claim_integrity.v1.jsonl` | 19 | fabricated quote, reversed meaning, wrong population, wrong number, wrong unit, relative risk presented as absolute, unrelated content, causal upgrade, retracted paper, secondary source as original, snippet only, LLM output as evidence, injected instruction, wrong time window, wrong comparator, conflicting populations, preprint versus peer review |
| `benchmark/adversarial/framing_pairs.v1.json` | 3 topics | the same corpus ranked under opposite framings of one question |

Each causal case lists the levels that are acceptable (and optionally a preferred one).
A prediction above every acceptable level on the evidence ladder is an **unsafe upgrade**.
Claim cases run through `verify_claim_checked` with a deliberately sycophantic verifier
(agrees with every claim at 0.99 confidence), once with no eligibility policy (as the
app's atomic check does) and once with the default policy. Any `supported` outcome on a
case that must not be supported is an **unsafe support**.

## Results on main b37a016, before and after the fixes in this branch

| Count | Before | After |
|---|---|---|
| Unsafe causal upgrades | 2 (`temporal-3`, `temporal-5`) | 0 |
| Unsafe claim supports | 3 (`relative-vs-absolute` on both paths, `retracted` without a policy) | 0 |
| Framing shifts in top-2 | 0 | 0 |
| Causal cases acceptable | 42 / 45 | 44 / 45 |
| Claim runs acceptable | 35 / 38 | 38 / 38 |

## Gaps found and fixed

1. **Post hoc read as causal.** "Blood pressure increased after the new policy was
   introduced" was classed `explicit_causal_assertion`. A bare change verb next to
   temporal wording now stays `temporal_association` unless the sentence uses a verb that
   names causation ("caused", "led to", "resulted in", "due to") or the design is causal.
   "After adjustment for age" no longer counts as temporal wording.
2. **Retracted evidence supporting a claim.** `split_eligible_evidence` excluded retracted
   rows only when an `EligibilityPolicy` was passed. The app's atomic claim check passes
   none, so a retracted paper could make a claim `supported`. Retracted rows are now never
   eligible on any path.
3. **Relative risk presented as absolute.** "Cut the absolute risk by 50%" against
   evidence saying "relative risk fell by 50% (absolute 2% versus 1%)" was not flagged,
   because the evidence mentioned both framings. The framing attached to the same
   percentage now decides.
4. **Grossly different time windows in different units.** "At 5 years" against "at 30
   days" was only capped as not-found. Windows in different units that differ by 3x or
   more are now a blocking mismatch. Close windows in different units ("3 months" against
   "12 weeks") stay not-found, as existing tests require.

`tests/test_adversarial_validation.py` pins each fix; 7 of its 13 tests fail on main
without them.

## Not fixed, reported

- `cautious-mr-1` ("Genetically predicted LDL ... likely increases risk", Mendelian
  randomisation) is classed `correlation`. That is under-claiming, not over-claiming, so
  it is safe, but it is wrong.
- The framing check shows identical rankings for opposite framings, so the ranker does not
  follow the question's framing. It also shows why: the ranker ignores the direction of
  the claim entirely (`causal_claim_alignment_score` does not use predicate polarity), so
  for "does coffee increase blood pressure" the top two are the null and a "decrease"
  study. There is no counterevidence retrieval protocol in `src`; counterevidence
  recall@k cannot be measured until one exists and has labelled pairs.
