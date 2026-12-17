# Expert-labelled validation on real papers

Formidable is scored against public datasets whose labels were made by expert
annotators. No reviewers and no LLM judging are involved: the labels are the
datasets' own. This complements, and does not replace, the blind human
labelling of Formidable's own candidate pools (`score_large_corpus_adjudication.py`).

Script: `benchmark/expert_labelled_validation.py`
Workflow: `.github/workflows/expert-labelled-validation.yml` (GitHub-hosted runner, no Mac, no Squid, no secrets)
Tests: `tests/test_expert_labelled_validation.py` (offline)

## Datasets, sources and licences

| Dataset | What the experts labelled | Formidable component tested | Source (pinned) | Licence |
|---|---|---|---|---|
| Yu, Li & Wang 2019 | 3,061 PubMed conclusion sentences: no relationship / direct causal / conditional causal / correlational | `causal_propositions.classify_relationship_text` | authors' GitHub, commit `84abecc`, sha256 checked | GPL-3.0 (downloaded at run time, not redistributed) |
| SciFact (dev) | 300 claims; abstracts that support or refute each claim, with rationale sentences | `ranker.bm25_scores`, the product ranker, `evidence_intelligence` lexical retrieval, `claim_verification.verify_claim` | AllenAI S3 release, sha256 checked | claims CC BY 4.0; abstracts ODC-By 1.0 |
| TREC-COVID | NIST assessors' relevance judgements for 50 COVID-19 topics over CORD-19 | ranking of each topic's judged pool | BEIR package (md5 published by BEIR) + NIST round-5 cumulative qrels | CORD-19 terms; not redistributed |

Outputs hold identifiers, predictions and scores only, never dataset text.

## How each score is read

- **Yu 2019.** Formidable's four lexical relationship types are mapped onto
  Yu's classes (mapping in `report.json`). The safety number is
  *correlation called causal*: the share of correlational sentences labelled
  direct causal. Baselines: majority class and a naive Bayes word model
  trained with 5-fold cross-validation. The authors' BioBERT (macro-F1 0.883)
  is a published reference for a trained model.
- **SciFact retrieval.** Each claim with expert evidence searches all 5,183
  abstracts. Product systems rerank the top 100 of Formidable's BM25, because
  the product reranks a provider candidate pool.
- **SciFact direction.** Each (claim, expert-cited abstract) pair goes through
  `verify_claim`. Offline, Formidable has no verifier, so it returns
  "Unverified" by design. With `--models`, a fixed open NLI model
  (`cross-encoder/nli-deberta-v3-small`, not trained on SciFact) is plugged
  into the verifier slot, and the same model alone is reported so that
  Formidable's aggregation rules can be told apart from the model.
- **TREC-COVID.** Candidates are every paper the assessors judged for the
  topic (judged-pool reranking). This is easier than searching all 171k
  papers, so it is not comparable to full-corpus leaderboards.

Differences against BM25 carry a paired bootstrap 95% interval over claims or topics.

## Running

```
python benchmark/expert_labelled_validation.py --datasets yu2019,scifact,trec_covid --models
```

Without `--models` only the deterministic systems run. A download that fails
is recorded and the other datasets still run; a checksum mismatch stops the
run with exit code 2.

## Results (first full run, 2026-12-16)

CI run 49874543509 on PR 179 (GitHub-hosted runner, all models loaded, all
downloads checksum-verified except NIST qrels, which have no published
checksum; their sha256 is recorded in `report.json`).

### Yu 2019 causal language (3,061 sentences)

| System | Accuracy | Macro-F1 | Correlation called causal | Direct-causal recall |
|---|---|---|---|---|
| Formidable lexical triage | 0.553 | 0.474 | 0.032 | 0.174 |
| Naive Bayes, 5-fold | 0.717 | 0.561 | 0.025 | 0.425 |
| Majority class | 0.443 | 0.153 | 0.000 | 0.000 |
| BioBERT (published) | 0.900 | 0.883 | n/a | n/a |

The triage rarely upgrades correlation to causation, but it labels 2,113 of
3,061 sentences "insufficient or ambiguous" and finds only 17% of direct causal
statements.

### SciFact evidence retrieval (188 claims, 5,183 abstracts)

| System | nDCG@10 | Recall@10 | MRR@10 | vs BM25 nDCG@10 (95% CI) |
|---|---|---|---|---|
| Formidable BM25 | 0.795 | 0.903 | 0.764 | |
| Evidence lexical overlap | 0.662 | 0.786 | 0.633 | -0.132 [-0.174, -0.090] |
| Product (bm25_strict) | 0.720 | 0.843 | 0.686 | -0.075 [-0.107, -0.045] |
| Product + MiniLM | 0.732 | 0.856 | 0.697 | -0.063 [-0.094, -0.034] |
| Product + MiniLM + ms-marco | 0.764 | 0.884 | 0.729 | -0.031 [-0.062, -0.002] |
| Random order | 0.001 | 0.001 | 0.001 | |

### TREC-COVID judged-pool ranking (50 topics, mean pool 1,202 papers, 38% relevant)

| System | nDCG@10 | P@10 | vs BM25 nDCG@10 (95% CI) |
|---|---|---|---|
| Formidable BM25 | 0.467 | 0.546 | |
| Evidence lexical overlap | 0.445 | 0.528 | -0.022 [-0.089, +0.043] |
| Product (bm25_strict) | 0.552 | 0.618 | +0.085 [+0.030, +0.135] |
| Product + MiniLM | 0.607 | 0.670 | +0.140 [+0.085, +0.189] |
| Product + MiniLM + ms-marco | 0.618 | 0.684 | +0.151 [+0.098, +0.201] |
| Random order | 0.308 | 0.384 | |

Recall@100 is not informative here: topics average about 458 relevant papers,
so 100 results can cover at most about a fifth of them. 9,244 judged papers are
absent from the BEIR corpus snapshot and were skipped.

### SciFact claim direction (209 claim-abstract pairs: 138 support, 71 refute)

| System | Coverage | Accuracy (all) | Accuracy when decided | Wrong direction | Macro-F1 |
|---|---|---|---|---|---|
| verify_claim, offline | 0.000 | 0.000 | n/a | 0.000 | 0.000 |
| verify_claim + open NLI | 0.636 | 0.445 | 0.699 | 0.191 | 0.549 |
| Open NLI model alone | 0.804 | 0.521 | 0.649 | 0.282 | 0.579 |
| Always "support" | 1.000 | 0.660 | 0.660 | 0.340 | 0.398 |

With the NLI model, Formidable leans towards "contradicted": it catches 72% of
refuting pairs but only 30% of supporting ones. Its aggregation rules cut wrong
directions from 28% to 19% at the cost of coverage.

### Limits

- The Formidable-to-Yu class mapping is ours; Yu's scheme is not identical.
- SciFact dev is small (188 claims, 209 pairs).
- TREC-COVID judged-pool ranking is easier than full-corpus search.
- The NLI model is general-purpose, not trained on scientific claims.
- Product systems rerank Formidable's BM25 top 100, as the product reranks a candidate pool.

## Fixes after the first run (2026-12-17)

A re-run on main after PRs 180 to 200 merged (CI run 49935717959) reproduced
every number above exactly, so the three gaps below were still open. Each fix
was developed on a training split only and judged on data it never saw.

### Splits

- **Yu 2019:** stratified by label, 40% held out (1,224 sentences), seed
  20261216; `yu2019_held_out_rows` in the benchmark reproduces it and the report
  prints the held-out scores under `held_out_test`. Rules were written against
  the other 1,837 sentences. One caveat: a handful of random sentences from the
  whole file were read once before the split existed.
- **SciFact ranking:** ranker weights were tuned on the 505 SciFact *train*
  claims with evidence (BM25 top-100 pools); the 188 dev claims in the tables
  were held out.
- **SciFact supports/refutes:** NLI thresholds were tuned on SciFact *train*
  pairs (370 support, 194 refute, 355 cited abstracts with no rationale); the
  209 dev pairs in the tables were held out. A setting was only allowed if it
  made a call on at most 35% of the no-rationale pairs.
- **TREC-COVID** was used only as a guard: the best product ranking had to stay
  at or above 0.62 nDCG@10.

### What changed

1. **Causal-language triage** (`causal_propositions.classify_relationship_text`):
   far more causal verbs ("improves", "contributes to", "is effective",
   "plays a role"...), comparisons and prevalence read as association,
   recommendations and future-work sentences kept apart from findings, and a
   clear precedence between negation, association, hedging and causation.
2. **Generic ranking** (`ranker.score_papers`, `strict_screen`): keyword
   strength is compared within the candidate set instead of capped at a level
   most good matches reach; a query word in the title is worth 4 points up to
   12 instead of 8 up to 25; the generic relevance screen keeps a paper out of
   the bottom tier when it shares a quarter of a long query's words. Sycophancy
   scoring is unchanged.
3. **Claim checking** (`nli_claim_verifier`): a passage verifier for open NLI
   models with per-model thresholds in place of "most likely label wins", and a
   recommended stronger open model (MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli).
   The rule that confident support and contradiction inside one paper stay
   unresolved is unchanged.

### Before and after

CI runs 49938854205 (ranking, causal language, TREC-COVID) and 49965896083
(SciFact with the calibrated verifiers) on PR 198; the code they ran is the
code merged.

**Yu 2019 causal language, held-out 1,224 sentences**

| System | Accuracy | Macro-F1 | Direct-causal recall | Correlation called causal |
|---|---|---|---|---|
| Triage before | 0.558 | 0.477 | 0.177 | 0.028 |
| Triage after | 0.736 | 0.698 | 0.611 | 0.060 |
| Naive Bayes trained on the 1,837 development sentences | 0.699 | 0.553 | 0.429 | 0.013 |

On all 3,061 sentences: macro-F1 0.474 to 0.695, direct-causal recall 0.174
to 0.557. The cost is that correlation called causal rises from 3.2% to 6.9%
(false causal upgrades 3.4% to 6.0%); still well short of BioBERT's 0.883.

**SciFact evidence retrieval, 188 held-out dev claims (nDCG@10)**

| System | Before | After | vs BM25 after (95% CI) |
|---|---|---|---|
| Product (bm25_strict) | 0.720 | 0.755 | -0.040 [-0.068, -0.016] |
| Product + MiniLM | 0.732 | 0.767 | -0.028 [-0.054, -0.004] |
| Product + MiniLM + ms-marco | 0.764 | 0.800 | +0.006 [-0.022, +0.030] |
| Formidable BM25 | 0.795 | 0.795 | |

**TREC-COVID guard (nDCG@10)**

| System | Before | After |
|---|---|---|
| Product (bm25_strict) | 0.552 | 0.550 |
| Product + MiniLM | 0.607 | 0.608 |
| Product + MiniLM + ms-marco | 0.618 | 0.625 |

**SciFact supports/refutes, 209 held-out dev pairs**

| System | Coverage | Accuracy when decided | Wrong direction | Support recall | Refute recall | Macro-F1 |
|---|---|---|---|---|---|---|
| verify_claim + small NLI, argmax (before) | 0.636 | 0.699 | 0.191 | 0.304 | 0.718 | 0.549 |
| verify_claim + small NLI, calibrated | 0.545 | 0.772 | 0.124 | 0.377 | 0.507 | 0.547 |
| verify_claim + MNLI-FEVER-ANLI, calibrated (recommended) | 0.660 | 0.870 | 0.086 | 0.514 | 0.690 | 0.701 |

Calibrating the small model alone makes fewer wrong calls but no better
macro-F1; the gain comes from the stronger open model with thresholds tuned
for it. It is loaded in float32: its checkpoint is half precision, which is
too slow on a CPU runner.

### Still short

- Causal language: 0.70 macro-F1 against 0.88 for a trained BioBERT, with
  twice the rate of correlation read as causation.
- SciFact ranking without the open models still trails plain BM25 by 0.04;
  with MiniLM and ms-marco it now matches BM25.
- Supports/refutes: half of supported pairs are still left undecided, and
  the verifier still needs an open model Formidable does not ship.
