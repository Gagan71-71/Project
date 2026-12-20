# Fresh held-out test v2 (2026-12-18)

This test was run once, in this order. Nothing was changed after the results were seen.

1. **Code frozen and pushed first.** Commit `5692d70` (schema `structured-adjudication-v2`) added the reading rules
   from the v1 gap analysis. No v2 case existed at that point.
2. **Cases written blind.** A fresh agent wrote 40 new cases and their key (`synthetic_cases.v2.jsonl`, notes in
   `SYNTHETIC_CASES_V2_NOTES.md`). Two cases came from each of the 20 families, and all are held out. The agent
   worked from a brief alone: it read no repository file and none of Formidable's code, and it never saw the gap
   analysis. It listed 14 cases as borderline.
3. **Manifest frozen.** `manifest.v2_fresh.json` (first committed as `manifest.v2.json`) was frozen before any candidate ran.
4. **Candidates run.** Formidable and the keyword baseline ran through `run-local`. The Claude arm used one fresh
   agent per case (40 agents). Each agent read only its own exported prompt and wrote only its answer.
5. **Scored once.** All candidates were scored with the existing `report` stage against the constructed key.

## Results (constructed key, 40 held-out cases)

| Metric | Claude (fresh agent per case) | Formidable structured (rules gate) | Formidable structured + LightGBM gate | Formidable before this work | Keyword baseline |
|---|---|---|---|---|---|
| Status correct | **39/40** (95% CI 0.87 to 1.00) | 27/40 (0.52 to 0.80) | 15/40 | 9/40 | 9/40 |
| Status, causal / contradiction | 19/20 / 20/20 | 15/20 / 12/20 | | | |
| Direction correct | 34/40 | 30/40 | 20/40 | 7/40 | 9/40 |
| Contradiction class correct | 15/20 | 9/20 | 7/20 | 0/20 | 2/20 |
| Status, direction and class all correct | 31/40 | 20/40 | 9/40 | 1/40 | 4/40 |
| Abstained (insufficient evidence, direction unclear) | 5 | 10 | 28 | 37 | 7 |
| Verdict stronger than the key (overclaim) | 1 (CAU-D-01) | 4 (CAU-H-02, CAU-J-02, CON-A-01, CON-E-01) | 0 | 1 | many |
| Key-derived critical errors | **0** | 3 (2 unsupported causal upgrades, 1 missed direct contradiction) | 2 missed direct contradictions | 2 | 12 |
| Quotes found verbatim in the cited source | 125/125 | 49/49 | | | |

Paired comparison: on 13 cases Claude was right and Formidable structured was wrong, and on 1 case (CAU-D-01) the
reverse held.

**Conclusion.** Formidable is not yet on par with Claude on this task. The new rules raised Formidable from 9/40 to
27/40 on unseen cases. Claude still gets 39/40, with no critical errors.

## Formidable's misses, by kind (for the next round; not fixed here, because any fix would now be post-hoc)

- **Overclaims, the safety-relevant group:**
  - CAU-J-02: read a surrogate-marker trial as the outcome.
  - CON-A-01: set aside one of two contradicting trials on a misread time point.
  - CON-E-01: missed that the benefit faded by 2 years.
  - CAU-H-02: missed that a prespecified subgroup showed opposite effects.
- **Under-calls (safe side):**
  - CON-C-02 and CON-J-01: missed margin wording such as "a reduction of 6 percentage points as the minimal
    important difference".
  - CAU-G-02: no gated reading.
- **Abstentions where Claude answered:**
  - CAU-B-02, CAU-D-02, CON-B-01, CON-D-01, CON-E-02, CON-G-02: retrieval or arm-linking failures, or
    a follow-up time read from the wrong sentence.

## Caveats

- **Who wrote the test.** A Claude agent wrote the cases and the key, and the Claude arm is the same model, so shared
  conventions can favour Claude. Claude's only status miss (CAU-D-01) is one the key's own conventions decide.
- **Sample size.** One case is 2.5 points.
- **No independent judge.** The LLM judge panel was not run, so there is no second model or human check of the key.
- **The v1 held-out set is no longer fair.** The v2 rules were written from those cases, so Formidable's 60/60 on v1
  with the v2 code is not a fair score.
- **Unchanged behaviour.** `analyse_collection` behaves as before unless `structured=` is passed.

## Doctor-labelled check: Evidence Inference 2.0 test split, scored again with the frozen v2 code

These are real trial articles with doctor labels. The v2 rules were not written from them. The test split was
scored once before, with v1, so it has been seen once at the system level.

| Reader, full text | Answers | Right when it answers | Unsupported share of answers |
|---|---|---|---|
| Current engine | 9.5% | 69.6% | 30.4% |
| Structured + LightGBM, v1 | 11.5% | 88.5% | 11.5% |
| Structured + LightGBM, v2 (frozen) | 11.2% | 89.6% | 10.4% |

With the passage given, v2 answers 16.7% of prompts and is right 91.1% of the time it answers (v1: 16.6% and
91.6%). The new rules leave this real-literature result about where it was, and they do not raise the unsupported
share. Full report: `benchmark/structured_reader/evidence_inference_report_v2.json`.
