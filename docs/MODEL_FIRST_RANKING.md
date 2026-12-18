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
- Both model boxes in **Search controls** are on by default. They need
  `pip install -e ".[semantic]"`; the app says so when that is missing.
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

## Result so far (same run)

The run reached its 150-minute limit after choosing the settings, before its own scoring step.
The main validation tables had already run the new ranking, but with the **placeholder** weights
written before any result was seen (keyword 0.2, meaning 0.3, reranker 0.5). Like earlier
reports, it reranks the 100 best keyword matches. nDCG@10:

| | Previous ranking (PR 198 run) | New ranking, placeholder weights | Keyword search (BM25) |
|---|---|---|---|
| SciFact dev, 188 claims | 0.800 | **0.866** (vs BM25 +0.071 [+0.044, +0.099]) | 0.795 |
| TREC-COVID, 50 topics | 0.625 | **0.735** (vs BM25 +0.269 [+0.198, +0.344]) | 0.467 |
| Meaning model only, SciFact / TREC-COVID | 0.767 / 0.608 | 0.843 / 0.700 | |

Intervals are paired bootstrap 95% CIs against BM25 on the same questions. A paired interval
against the previous ranking, the chosen weights, the "collected" view and BGE-small come from
the next run, which skips choosing (the shipped settings above are used).

For context only, from PR 211's run on the same questions (BGE-small reads the whole pool):
BGE-small alone scores 0.853 on SciFact and 0.834 on TREC-COVID.
