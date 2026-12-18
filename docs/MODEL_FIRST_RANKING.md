# Model-first ranking

## What changed

For any topic other than AI sycophancy, when the local meaning model or reranker has read
the papers, **one combined score** (keywords, meaning, reranker) decides the order and the
relevance label. Before, each paper was first put in a group by counting the question's exact
words, and the models could only reorder papers inside a group. A paper using a synonym
("myocardial infarction" for "heart attack") was labelled irrelevant and stayed last even with
a near-perfect reranker score.

- The word-only label is still recorded as `strict_relevance_label`; `ranking_basis` says which
  method ordered the results.
- With no model available, ranking is unchanged.
- The AI-sycophancy topic keeps its own rules.
- Both model boxes in **Search controls** are on by default. `requirements.txt` installs the
  models' runtime, so normal installs and Streamlit Community Cloud get it; the app says so
  if it is missing.
- Follow-up searches for other topics no longer contain "sycophancy language model". They are
  anchored to the user's own question.
- The variety pass splits each paper into words once, not once per comparison. Output is identical.

`relevance_score` stays a ranking aid. It is not a probability that a paper is relevant.

## How the settings are chosen

`benchmark/ranking_upgrade_validation.py`, run by the Expert-labelled validation workflow:

1. Weights: every split in steps of 0.1, scored by nDCG@10 on SciFact **train** claims that cite
   evidence. Settings within 0.002 of the best count as tied, and the most even one is used.
2. Label floors, also from train: "adjacent" keeps 98% of expert-cited papers, "direct" 75%.
3. The chosen settings are then scored on SciFact dev and TREC-COVID.

SciFact dev and TREC-COVID have been scored in earlier work on this project, so they are not
untouched tests. They were not used to choose these settings.

## Chosen settings (CI run 50168392360, SciFact train, 505 claims)

| Setting | Value |
|---|---|
| Weights with both models | keyword 0.1, meaning 0.4, reranker 0.5 |
| Weights with the meaning model only | keyword 0.2, meaning 0.8 |
| Label floors with both models | direct 61.6, adjacent 39.5 |
| Label floors, meaning model only | direct 62.4, adjacent 40.1 |

Train nDCG@10 0.906 (0.876 without the reranker). On train, the floors label 75% of
expert-cited papers "direct" and 98% at least "adjacent". Among the other shortlisted papers,
0.8% are labelled "direct" and 13% at least "adjacent".

## Result (CI run 50194647947, shipped settings)

nDCG@10 on SciFact dev (188 claims) and TREC-COVID (50 topics). Differences are paired against
the previous ranking on the same questions, with bootstrap 95% intervals. "Shortlist" reranks the
100 best keyword matches, as earlier reports did. "Collected" lets the meaning model read every
candidate first, as the app does with the papers it has collected.

| Ranking | SciFact dev | vs previous | TREC-COVID | vs previous |
|---|---|---|---|---|
| Previous, models off | 0.754 | -0.046 [-0.064, -0.029] | 0.550 | -0.075 [-0.100, -0.050] |
| Previous, both models | 0.800 | reference | 0.625 | reference |
| New, shortlist | 0.868 | +0.067 [+0.040, +0.098] | 0.727 | +0.102 [+0.051, +0.157] |
| **New, collected** | **0.886** | **+0.086 [+0.054, +0.120]** | **0.779** | **+0.154 [+0.099, +0.210]** |

Collected beats shortlist: +0.018 [+0.004, +0.037] on SciFact, +0.052 [+0.026, +0.080] on TREC-COVID.
On TREC-COVID, precision in the top 10 rose from 0.700 to 0.846.

**BGE-small as the meaning model**, run with MiniLM's chosen weights (not chosen for it): collected
0.883 on SciFact and 0.764 on TREC-COVID. Against MiniLM in the same pipeline: -0.003 [-0.013, +0.006]
and -0.014 [-0.043, +0.014]. No measurable gain, so MiniLM stays the default.

For context, from PR 211's run on the same questions: BGE-small on its own scores 0.853 and 0.834.
The new pipeline is above that on SciFact and below it on TREC-COVID. That comparison is not paired
and the setups differ.

**Caveats.** SciFact dev and TREC-COVID were scored in earlier work on this project, though not used
to choose these settings. The bootstrap resamples questions only. Ranking was measured, not
answer quality.
