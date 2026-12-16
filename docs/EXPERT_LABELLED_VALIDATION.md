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

## Results

Filled in from the first full CI run; see the workflow's job summary and the
`expert-labelled-validation-<run id>` artifact for `report.json`.
