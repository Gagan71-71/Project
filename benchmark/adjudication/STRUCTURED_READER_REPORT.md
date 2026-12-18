# Structured reader, LightGBM gate and rule-based adjudication: results

Date: 2026-12-18. Branch `causal/structured-reader-gate`. Everything here runs locally with no language model
and no network call.

## What was built

1. **Paper tree and linked reading** (`src/sycophancy_search/structured_evidence.py`). A paper becomes a tree of
   sections, paragraphs and sentences, each with its exact character offsets. The allocation sentence ("randomised to
   X or placebo") links "the treatment group" and "the placebo group" to the arms. A results sentence that names no
   outcome ("the hazard ratio was 0.98") inherits it from the sentence before it or from the stated primary outcome.
   Effects are parsed by rule: ratios, differences, confidence intervals, p-values, percentages per arm, comparative
   wording and arm order ("placebo had higher HbA1c than QX-7" reads as QX-7 lowering HbA1c).
2. **Gate.** Fixed checks run first and fail closed: the quote is a verbatim slice of the source, the studied arm is
   the proposition's exposure, the outcome is linked, a direction and its significance were read, and the wording does
   not contradict the numbers. Then a LightGBM model scores the reading. The model never writes or edits a claim. A low
   score can only turn the claim into an abstention. The model is stored as a text dump inside
   `structured_gate_model.py` and evaluated in pure Python, so the app needs no new dependency. The pure-Python output
   matches LightGBM exactly (largest difference 0.0).
3. **Adjudication** (`src/sycophancy_search/structured_adjudication.py`). It weighs all sources for one proposition by
   fixed rules (listed in the module docstring) and returns the status, direction, the kind of disagreement and the
   quotes it rests on. If any source that is about the proposition could not be read reliably, the verdict is withheld.
4. **Engine wiring.** `analyse_collection(..., structured="rules"|"model")` adds `structured_adjudication` to the
   result. It is opt-in. The default output is unchanged, and a test checks this.
5. **Benchmark candidates** `formidable_structured` (fixed checks only) and `formidable_structured_lgbm` (fixed
   checks plus the LightGBM gate) in `benchmark/formidable_candidate.py`.

## 1. Real labels: Evidence Inference 2.0 (doctor-labelled trial reports)

The gate was trained on the EI train split (article-grouped 90/10 split for early stopping). The threshold was chosen
on validation to reach precision 0.90 or better (threshold 0.77). The test split was scored once with the gate frozen.
No article in one split appears in another. Command: `python benchmark/structured_reader_evidence_inference.py
--data <evidence-inference checkout> --out <dir> --score-test`. Results are in
`benchmark/structured_reader/evidence_inference_report.json`.

**Test split, whole article given:**

| Reader | Answers given | Right when it answers | Unsupported claims, share of answers | Wrong direction | "No difference" read as an effect |
|---|---|---|---|---|---|
| Current engine (`select_quotes` + `assess_evidence`) | 9.5% (115) | 69.6% | 30.4% | 9 | 9 |
| Structured reader, fixed checks only | 68.9% (833) | 62.4% | 37.6% | 69 | 41 |
| Structured reader + LightGBM gate | 11.5% (139) | **88.5%** (95% CI 82.6–93.4) | **11.5%** | 4 | 1 |

**Test split, doctor's passage given:**

| Reader | Answers given | Right when it answers | Unsupported claims, share of answers |
|---|---|---|---|
| Current engine | 6.5% | 83.5% | 16.5% |
| Structured reader + LightGBM gate | 16.6% | **91.6%** | **8.4%** |

Retrieval is the main limit. On the whole article, the top sentence is the doctor's passage only 42% of the time.
The rules alone over-claim because they often read the wrong sentence. The gate is what makes the reader usable.

## 2. Adjudication benchmark (PR #241 cases, constructed key)

The same harness as run v1 was used: `adjudication_run.py run-local` then `report`. Claude's answers are the v1
answers, copied unchanged.

**Frozen run** (`runs/structured_v1`). This is the fair holdout result: the rules were written on the 40 development
cases only, before the holdout was run.

| System | Status, dev (40) | Status, holdout (20) | Class, holdout (10) | Direction when determinable | Direct vs heterogeneity | Critical errors |
|---|---|---|---|---|---|---|
| Formidable before | 11 | 9 | 0 | 2/29 | 0/10 | 3 missed contradictions, 1 wrong direction |
| Structured, fixed checks | 40 | **13** | 5 | 26/29 | 8/10 | **3 unsupported causal upgrades**, 1 missed contradiction |
| Structured + LightGBM gate | 20 | 9 | 3 | 6/29 | 4/10 | 3 missed contradictions |
| Claude (v1) | 37 | 17 | 8 | 29/29 | 4/10 | 4 "non-significance read as equivalence" |
| Keyword baseline | 13 | 3 | 5 | 9/29 | 7/10 | 16 |

Development is 40/40 because the rules were written on those cases. That number shows the rules were fitted, not
how well they generalise.

**The unsupported claims on the holdout.** Formidable before had none, because it almost never answered. The frozen
structured reader made 3 unsupported causal upgrades:

- **CAU-H-03.** The trial enrolled ages 60–79 and the question was about ages 80 and over. The population check only
  compared broad age bands.
- **CAU-I-03.** A small, unblinded trial with a self-rated outcome, 30% dropout and completers-only analysis was taken
  at face value because it was randomised.
- **CON-B-03.** "The same programme" was not linked to the other trial's intervention. That trial was dropped, and
  the remaining one was read as support.

**After three safety fixes** (`runs/structured_v1_postfix`), the holdout status is 16/20 and there are 0 unsupported
upgrades. The fixes were numeric age ranges, a risk-of-bias downgrade for randomised trials, and linking "the same
programme" across sources. They were written after seeing those holdout failures, so **16/20 is not a fair holdout
number**. A fresh holdout is needed to confirm it.

**The LightGBM gate on these cases.** It was trained on full trial papers and abstains on most of these short
synthetic abstracts. Its probabilities ranged from 0.40 to 0.95 on development readings that were all correct.
Because a source the gate drops withholds the verdict, its mistakes are abstentions, not wrong claims. The gate helps
on real papers (section 1). It does not help on this benchmark.

## Which of Claude's methods were adopted

Read from Claude's v1 answers (explanations and limitations) on the development cases only:

| Adopted, as a fixed and checkable rule | Not adopted, and why |
|---|---|
| Resolving group labels and reversed comparisons ("placebo was higher" means the drug lowered it) | Background knowledge Claude adds ("healthy-user effect", "possibly related to dizziness"). The sources don't state it, so it can't be quoted. |
| Design hierarchy: randomised evidence decides; observational shows association only; animal and phase 1 work don't count | Claude's own status choices where the key differs (for example ASSOCIATION_ONLY on CAU-D-01). These were not copied, and the key was not tuned toward Claude either. |
| Margins and power: a null refutes only inside a prespecified margin or the effect the trial was powered to detect | Free-text judgement of overall quality. Only named bias signals are used (open-label with a self-rated outcome, large dropout, completers-only, small trial, high-risk or publication bias in reviews). |
| Null versus positive: does the null's interval include the positive estimate? | Mediation reasoning. Not needed for a verdict, and no rule can check it reliably. |
| Context before contradiction: population, setting, dose, time point; overlapping cohorts counted once; crude vs adjusted and ITT vs per-protocol as methodological disagreement | |
| Post-hoc subgroups are exploratory; prespecified subgroups with a significant interaction show context dependence | |
| Reverse causation cues when the source says the outcome came first or the timing is unknown | |
| Different compound and surrogate outcome are excluded (dorvalimide is not corvalimide; heart rate is not angina) | |

## Caveats

- The 60 cases and their key were written by Claude, and Claude is also a candidate. The key is not human gold.
- The holdout's expected labels were seen once in a listing before the rules were written. The holdout was also
  already used in v1.
- The adjudication rules were written on 40 development cases. The frozen holdout result (13/20, 3 unsupported
  upgrades) is the honest estimate. The post-fix 16/20 was tuned on the holdout.
- Evidence Inference labels come from real doctors, but they cover trial reports only, and only one question at a
  time, not a whole collection of sources.
- No language-model checker was used. That would need an API key or Gagan's Claude plan.
- Seven tests fail in this cloud container both on `main` and on this branch: root user, OCR and PDF libraries. They
  are unrelated to this change.
