# Proposition evidence on doctor-labelled trials (issues #215 and #217)

**Data:** [Evidence Inference 2.0](https://github.com/jayded/evidence-inference) at commit `a661e8c1`. Medical doctors
labelled whether a trial reported that an intervention significantly increased, significantly decreased or made no
significant difference to an outcome, and marked the text showing it. The annotations are MIT-licensed. Articles keep
their own licences, so no article text is stored here.

**Test set:** 1,215 prompts from 333 articles in the authors' test split. No article is in two splits. Left out: 28 prompts with
no validated label, 3 where doctors disagreed, and 6 the authors list as wrong.

```bash
git clone https://github.com/jayded/evidence-inference && git -C evidence-inference checkout a661e8c14f973398380c8865cf2f27a535aaaf6d
python benchmark/evidence_inference_validation.py --data evidence-inference --split test --out results
```

## Results on the test split

| System | Answers given | Right, of all | Right, when it answers (95% CI) | Wrong direction | No difference read as effect |
|---|---|---|---|---|---|
| Before this change, scope given | 642 of 1,215 | 550 | 85.7% (81.6 to 89.5) | 41 of 315 (13.0%) | 38 of 327 (11.6%) |
| **After, scope given** | 667 of 1,215 | 591 | 88.6% (85.9 to 91.1) | 37 of 320 (11.6%) | 22 of 347 (6.3%) |
| Before, text only | 395 of 1,215 | 340 | 86.1% (81.5 to 90.1) | 20 of 229 (8.7%) | 27 of 166 (16.3%) |
| **After, text only** | 426 of 1,215 | 374 | 87.8% (84.4 to 90.9) | 24 of 255 (9.4%) | 17 of 171 (9.9%) |
| Keywords | all | 862 | 70.9% | 70 of 701 (10.0%) | 46 of 514 (8.9%) |
| Naive Bayes, trained on the training split | all | 862 | 70.9% | 191 of 701 (27.2%) | 95 of 514 (18.5%) |
| Majority label | all | 514 | 42.3% | not applicable | 0 of 514 |

"Scope given" supplies the intervention, comparator and outcome, as a structured record would. "Text only" must find them
in the passage.

Change from before to after, scope given, resampling articles:

| Measure | Change | 95% CI | Reading |
|---|---|---|---|
| Right, of all prompts | +3.4 points | +0.5 to +6.1 | Improved |
| No difference read as effect | -5.3 points | -8.7 to -2.3 | Improved |
| Wrong direction | -1.5 points | -8.1 to +4.4 | **No reliable change** |

## What this means

- It answers about half the questions. When it answers, it is right about 88% of the time.
- **About 1 in 9 real effects it reads point the wrong way.** A reader must check each quote. Synthesis output now says so.
- Across all prompts, simple keywords get more right (862 against 591), because they always answer.

## What changed

The module used a sentence's direction word without checking which group it described. "Iron was higher in cooked than in raw
bananas" was read as raw bananas raising iron. It now identifies the group, reads "greater reduction" and "reductions were
greater", ignores direction words in an outcome's own name, and treats "better" as lower for outcomes such as pain. A change
whose only p-values are above 0.05 is now a null finding.

Rules were developed on training articles. Validation was scored before and after the change. The method was then frozen and the test split scored
once. It was not changed afterwards.

## What this does not test

- Finding the right passage. A doctor had already chosen it.
- Contradiction between studies, participant overlap or synthesis.
- Whether a trial's finding is true.
- Non-randomised studies.

## Known gaps

- Results in tables, and groups named only by a letter or number, usually lead to no answer.
- "Higher in placebo than in X" gets the right direction but is still labelled insufficient.
- Some dataset labels are noisy, as its authors note.
