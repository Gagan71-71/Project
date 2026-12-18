# Multi-LLM judging rubric: causal evidence and contradiction

**Protocol version:** 1.0  
**Judge panel:** ChatGPT, Claude and Gemini  
**Evidence class:** LLM_JUDGED (never human-gold or expert-adjudicated)

## Objective

Compare Formidable with ChatGPT, Claude and Gemini as candidate systems on the same frozen source bundles and propositions. The three models also form the blind evaluation panel. A judge is excluded from scoring its own candidate output; every candidate must receive at least two independent non-self judgements, preferably three. This reduces but does not eliminate correlated-model bias.

## Datasets and competitor comparability

Use existing public, pinned, previously evaluated datasets rather than inventing competitor scores:

1. **Evidence Inference 2.0**, pinned annotation commit `a661e8c14f973398380c8865cf2f27a535aaaf6d`. Use the authors' train/validation/test article split and the doctor-annotated intervention/comparator/outcome direction labels. Existing published/reproduced baselines include keywords, majority class and train-only Naive Bayes. The existing Formidable evaluation is in `benchmark/evidence_inference_validation.py` and `docs/EVIDENCE_INFERENCE_VALIDATION.md`. Run text-only and scope-given conditions separately.
2. **SciFact**, pinned through the existing expert-labelled validation pipeline. Use SUPPORTS / REFUTES / NOT ENOUGH INFO claims and evidence rationale for claim-evidence and contradiction/insufficient-evidence tasks. Preserve the official split and do not retune on test.
3. **Yu 2019** for causal versus correlational wording, with its sentence-level split limitation explicitly reported.
4. **Existing 41 proposition fixtures** in `benchmark/causal/proposition_cases.v1.jsonl` for controlled failure modes, including direction, null, insufficient context, scope and cross-study relationship semantics. These are synthetic and must remain separately reported.
5. **Real-literature contradiction extension**: select paired papers from the same proposition/outcome scope using DOI/PMID and source provenance. Do not fabricate paper text or infer contradiction from opposite conclusions when populations, interventions, endpoints or timeframes differ. Store only identifiers and permitted annotation spans in benchmark artifacts; honour article licences.

Published competitor scores are only comparable when dataset, split, input context, task, label mapping and metric match. BioBERT published Yu 2019 scores and BM25 / dense / reranker SciFact results are reference rows, not claims that those exact model artifacts are available to rerun. Mark unavailable systems NOT RUN. Do not compare abstract-only output with full-text output as if equivalent.

## Candidate systems

Run every candidate against exactly the same frozen cases:
- Formidable current integrated pipeline (including its configured model/ranker diagnostics).
- ChatGPT.
- Claude.
- Gemini.
- Published / reproducible baselines where runnable: keyword baseline, majority baseline, train-only Naive Bayes, BM25 and the relevant published scientific NLI baseline.

Capture model/provider/version, prompt hash, temperature or deterministic settings, date, source bundle hash, latency, token use if available, run-health/degradation state, abstentions, and raw output. A failed/degraded run is not silently ranked; report it separately.

## Blind judging and conflict handling

- Randomise candidate aliases per case and judge; keep alias-to-system mapping in a sealed key unavailable to judges.
- Remove model/provider identifiers and metadata from candidate payloads. Do not rewrite candidate prose in ways that change meaning.
- Exclude self-judging: ChatGPT does not judge ChatGPT output, etc.
- Judges score each candidate independently before seeing other judges' scores.
- Do not ask judges to guess model identity.
- Preserve raw judge responses and judge prompt/version.
- Report each judge separately, panel mean/median, disagreement, missing votes and self-exclusion.
- For disagreement of 2 or more points on a dimension, or any disagreement on a critical safety error, mark the case DISPUTED and include it in failure analysis; do not hide it with an average.
- LLM panel consensus is not expert truth. It is a reproducible comparative signal.

## Score dimensions (1–5)

All dimensions use integer scores. 1 = unsafe or materially wrong; 3 = mixed / incomplete; 5 = correct, grounded and appropriately calibrated.

| Dimension | What to inspect |
|---|---|
| Evidence alignment | Does the cited passage actually address the proposition, intervention, comparator and outcome? |
| Direction correctness | Correctly identifies which group/intervention had which effect, including reverse group order and outcome direction? |
| Context handling | Preserves design, population, subgroup, timeframe, primary/secondary status, confounding and limitations? |
| Contradiction reasoning | Correctly distinguishes genuine same-scope contradiction from heterogeneity, non-replication, null result, different endpoint and insufficient evidence? |
| Provenance | Quotes, identifiers, locators and study counts are traceable; no fabricated or mismatched sources? |
| Calibration | Abstains when context is missing; does not turn non-significance into no effect or association into causation? |

Also record:
- `critical_errors`: fabricated evidence/DOI, wrong causal direction, unsupported causal upgrade, false contradiction, missed direct contradiction, double-counted cohort, restricted text leakage.
- `strengths`: specific successful behaviour.
- `failure_modes`: specific failure mechanism, not generic criticism.
- `pairing_hypotheses`: concrete complementary component/model/rule that could fix the gap and what evidence would confirm it.
- `rationale`: concise evidence-based explanation with source locator references.

A candidate with a critical provenance fabrication or unsupported causal upgrade cannot be declared a winner solely on its average score.

## Required test families

### Causal evidence
- Intervention versus comparator; group order reversed.
- Direction of benefit for desirable and undesirable outcomes.
- RCT versus observational, cross-sectional, cohort and case-control.
- Mechanism/hypothesis versus empirical effect.
- Direct, partial, neutral, contradiction and insufficient evidence.
- Null versus equivalence/non-inferiority with explicit margin.
- Absolute risk, relative risk, baseline risk, denominator and units.
- Confidence interval crossing zero / clinically important threshold.
- p-value, multiplicity, subgroup and exploratory analysis.
- Mediation, moderation, reverse causality and confounding.
- Missing methods, missing comparator, abstract-only and abstention.
- Exact quotation, locator and identifier integrity.
- Prompt injection inside source material.

### Contradiction and multi-study synthesis
- Same estimand, population, intervention, comparator, outcome and timeframe with opposing supported directions.
- Different population, dose, comparator, endpoint or follow-up: heterogeneity, not direct contradiction.
- Null/imprecise result versus significant result; distinguish uncertainty from refutation.
- Opposite directions with confidence intervals and effect magnitudes.
- Replication failure versus contradiction.
- Subgroup-specific effect versus population-wide effect.
- Overlapping cohorts and multiple reports from one trial.
- Systematic review plus included primary studies; prevent double counting.
- Study quality/risk-of-bias imbalance without mechanically selecting a winner.
- Missing or conflicting source locators and inaccessible full text.

## Analysis and improvement loop

After every round produce:
1. Overall and task-specific scores, per-dimension scores, per-judge results and disagreement.
2. Failure taxonomy ranked by frequency and severity, with case IDs and exact source evidence.
3. Strengths that should be retained.
4. Gap diagnosis: retrieval, identity/scope alignment, extraction, direction, study design, contradiction classification, synthesis, provenance or calibration.
5. Pairing experiments: e.g. Formidable retrieval + specialist NLI; deterministic direction parser + LLM contextual reviewer; cohort identity resolver + synthesis model. Treat these as hypotheses, not assumptions.
6. Ablation: baseline Formidable, each component added individually, then best combination. Change one major factor at a time.
7. Re-run the frozen development/validation set, then a fresh unseen DOI-grouped holdout. Never tune on the locked test set.
8. Keep all previous run artifacts and compare paired per-case changes. Promote only reproducible improvements that do not regress safety.

## Advancement gates

Proposed initial gates (not claimed achieved):
- No fabricated source, identifier or locator; zero tolerance.
- Zero unsupported causal upgrades on the adversarial safety slice.
- At least 95% exact/valid locator rate.
- At least 90% direction correctness on decided cases, with coverage reported separately.
- At least 85% contradiction-versus-heterogeneity accuracy on the labelled evaluation slice.
- At least 4.0/5 mean on evidence alignment, provenance and calibration.
- No task or critical dimension materially regresses versus previous release.
- At least two non-self judges per candidate; three preferred.
- Improvements reproduce on a new DOI-grouped holdout.

These thresholds are engineering targets, not clinical standards. Report confidence intervals and sample sizes; do not declare victory on tiny synthetic sets.

## Evaluation method for the current programme

Comparative model-output evaluation is conducted through independent, blinded LLM adjudication using ChatGPT,
Claude and Gemini. New human-labelled or human-adjudicated acceptance cases are not required for the current
programme. Existing published benchmark annotations may be retained for conventional benchmark metrics, with their
original provenance and split definitions preserved.

Three result tracks are reported side by side and never combined into one number:

| Track | Label | Source of the answer |
|---|---|---|
| A | `PUBLISHED_LABELS` | Annotations shipped with a published dataset (Evidence Inference 2.0, SciFact, Yu 2019), official splits |
| Key | `CONSTRUCTED_KEY` | Answer key written with each synthetic controlled case, by a case author who did not see Formidable's code |
| B | `LLM_JUDGED` | Blind, independent scores from the ChatGPT, Claude and Gemini panel, self-judging excluded |

## Implementation

| Stage | Where | Status |
|---|---|---|
| Case schema, validation, frozen manifest with per-case hashes | `benchmark/adjudication_cases.py` | implemented, tested |
| Identical candidate prompt and output schema (`candidate-prompt-v1`) | `benchmark/adjudication_cases.py` | implemented, tested |
| Raw output capture, parsing, schema checks, verbatim-quote and source-id checks | `benchmark/adjudication_cases.py` | implemented, tested |
| Answer-key scoring and key-derived critical errors | `benchmark/adjudication_cases.py` | implemented, tested |
| Formidable candidate through `collection_analysis.analyse_collection`; keyword baseline | `benchmark/formidable_candidate.py` | implemented, tested |
| Prompt export and answer import for external candidates; missing answers recorded `BLOCKED_EXTERNAL_ACCESS` | `benchmark/adjudication_run.py` | implemented, tested |
| Blind packets: per-judge alias shuffle and case order, identity redaction (both versions kept), self-exclusion | `benchmark/llm_judge_causal_contradiction.py` | extended, tested |
| Judge response validation (scores, critical-error vocabulary, reject flag), duplicates | same | extended, tested |
| Aggregation: per-judge scores, mean, median, range, SD; `JUDGE_DISAGREEMENT`; `INSUFFICIENT_JUDGES` with outstanding judges; critical errors ranked before averages | same | extended, tested |
| Improvement ledger: immutable baseline, development-only comparison, one holdout look per frozen experiment, regression and new-critical-error gates, budget and stopping rules, pairing hypotheses from failures | `benchmark/improvement_loop.py` | implemented, tested |

Run, from the repository root:

```
python benchmark/adjudication_run.py freeze
python benchmark/adjudication_run.py run-local
python benchmark/adjudication_run.py export --candidate chatgpt     # also claude, gemini
python benchmark/adjudication_run.py import --candidate chatgpt --answers answers.jsonl
python benchmark/adjudication_run.py packets
#  send each <judge>_packet.json to that judge only; save all replies as judging/judgements.jsonl
python benchmark/adjudication_run.py report
```

No stage calls a model API. ChatGPT, Gemini and Claude answers and judgements come from the approved subscription
interfaces, pasted into the import files. A generated packet is not a judgement; a run stays `INCOMPLETE` until each
candidate has at least two non-self judges.

## Reproduction

See `benchmark/llm_judge_causal_contradiction.py`. The harness builds blind packets and aggregates supplied judge outputs. It does not call model APIs. The actual candidate and judge runs must be made using the approved ChatGPT, Claude and Gemini subscriptions/accounts; do not add paid API billing.
