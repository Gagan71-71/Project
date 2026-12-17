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

## Result

Not run yet.
