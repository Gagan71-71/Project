# Adjudication run v1 (2026-12-17)

Manifest `benchmark/adjudication/manifest.v1.json` (sha256 prefix `d28f805243358c73`), frozen before any candidate ran.
Run records: `benchmark/adjudication/runs/v1/` (candidate outputs, judge packets, sealed key, judgements, ledger, report).

## What ran

| Stage | Formidable | Claude | ChatGPT | Gemini | Keyword baseline |
|---|---|---|---|---|---|
| Candidate answers, 60 synthetic cases | ran (collection_analysis path) | ran (4 fresh agents, 15 cases each) | BLOCKED_EXTERNAL_ACCESS | BLOCKED_EXTERNAL_ACCESS | ran |
| Real-literature pairs (10) | not runnable: identifiers only, no licensed text stored | same | same | same | same |
| As a judge | n/a | ran on its packet (120 judgements) | packet exported, no responses | packet exported, no responses | n/a |

Formidable invoked: quote selection, context packet and reading, per-study assessment, study grouping and overlap,
cross-study comparison, synthesis. Not invoked: provider search, ranking, the optional LLM verifier, PDF extraction
(sources are supplied as text by each case). The mapping from Formidable's output to the shared schema is fixed in
`benchmark/formidable_candidate.py` and was written before any case ran.

## Constructed-key results (`CONSTRUCTED_KEY`, synthetic cases only)

| Metric | Claude | Formidable | Keyword baseline |
|---|---|---|---|
| Status correct (60) | 54 (0.90) | 20 (0.33) | 16 (0.27) |
| development (40) / holdout (20) | 0.93 / 0.85 | 0.28 / 0.45 | 0.33 / 0.15 |
| Direction correct, where determinable (29) | 29 (1.00) | 2 (0.07) | 9 (0.31) |
| Contradiction class correct (30) | 22 (0.73) | 0 (0.00) | 9 (0.30) |
| Direct contradiction vs heterogeneity (10) | 4 (0.40) | 0 (0.00) | 7 (0.70) |
| Quotes found verbatim in the cited source | 139/139 | 3/3 | 101/101 |
| Cases with a key-derived critical error | 4 (non-significance read as no effect) | 4 (3 missed direct contradictions, 1 wrong direction) | 15 (8 unsupported causal upgrades, 5 false direct contradictions) |

Formidable answered "insufficient evidence" on 58 of 60 cases. It made no unsupported causal upgrade and cited
no wrong source, but it almost never reached an answer.

**Caveats.** The cases and keys were written by a Claude agent that did not see Formidable's code, and the
Claude candidate is the same model family: shared conventions can favour Claude. Most of Claude's class "errors"
are naming choices the case author listed as borderline (HETEROGENEITY vs DIFFERENT_POPULATION; dose differences
filed under HETEROGENEITY). Small samples: one case is 2.5 points on development and 5 on holdout.

## LLM panel (`LLM_JUDGED`)

Status: **INCOMPLETE**. Every candidate-case has at most one judge (Claude), so all 180 are `INSUFFICIENT_JUDGES`
or `NOT_JUDGED`, and no panel score is reported. Descriptive single-judge means (Claude judging, 60 cases, 1-5):

| Dimension | Formidable | Keyword baseline |
|---|---|---|
| Evidence alignment | 1.90 | 2.65 |
| Direction correctness | 2.18 | 2.75 |
| Context handling | 1.20 | 3.88 |
| Contradiction reasoning | 2.82 | 3.52 |
| Provenance | 1.18 | 2.85 |
| Calibration | 2.53 | 2.70 |

The judge flagged "misrepresented design" on 20 Formidable answers and would reject 33. One judge is not a
panel; these numbers must not be quoted as a result.

## Why Formidable fails (development cases only)

1. **No quote selected.** It assesses only sentences naming both the exposure and the outcome. Results
   sentences usually say "the treatment group"; 55 of 67 development sources produced no quote.
2. **Numbers not read as direction.** "2.1% vs 3.4%, hazard ratio 0.61" gave `direction_unknown`.
3. **Design read from the quote, not the paper.** A randomised trial's result sentence was read as observational.
4. **Contradiction classes empty.** With per-source abstentions there is nothing to compare, so every class falls
   to INSUFFICIENT_EVIDENCE.
5. **Presentation.** Population and comparator are often blank in the mapped answer, which the judge penalised.

## Improvement loop (`runs/v1/ledger.jsonl`)

| Experiment | Change | Development status | Holdout | Kept |
|---|---|---|---|---|
| baseline | none | 0.275 | 0.45 | n/a |
| E1 | ignore measurement qualifiers when matching names | 0.300 | not run alone | no |
| E2-alone (ablation) | exposure resolved from the paper | 0.275, direction regressed | n/a | no |
| E1+E2 | both | 0.300 | 0.40 (lost one case) | no |

Stopped: the gain did not survive the one-time holdout and the bottleneck moved to direction and design reading.
Both switches are in the code and **off by default**; app behaviour is unchanged. Next components to try, each
with its own ablation: numeric direction reading with arm order, study-level design and context for each quote,
and comparison of per-source directions even when the label abstains.

## Gates (proposed engineering targets, measured on the key only)

| Gate | Claude | Formidable | Keyword |
|---|---|---|---|
| Zero fabricated sources | met | met | met |
| Zero unsupported causal upgrades | met | met | not met (8) |
| Locator accuracy ≥ 0.95 | met | met (3 quotes) | met |
| Direction ≥ 0.90 where determinable | met | not met (0.07) | not met |
| Direct vs heterogeneity ≥ 0.85 | not met (0.40) | not met (0.00) | not met (0.70) |
| ≥ 2 non-self judges per candidate | not met | not met | not met |
