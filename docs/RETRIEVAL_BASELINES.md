# Retrieval baselines

`benchmark/retrieval_baselines.py` scores standard, free, public retrieval baselines next
to Formidable's own ranking on the two retrieval tasks of the expert-labelled validation.
Every system in one report uses the same queries, the same candidates, the same expert
relevance labels and the same metric code, so the numbers in one report are directly
comparable. Workflow: `.github/workflows/retrieval-baselines.yml` (GitHub-hosted runner,
no Mac, no secrets).

## Systems

| System | What it is |
|---|---|
| `bm25` | Okapi BM25, k1=1.2, b=0.75, lowercase alphanumeric tokens, English stopwords, no stemming. Independent of Formidable's code. |
| `bm25_rm3` | `bm25` with RM3-style pseudo-relevance feedback (10 documents, 10 terms, original weight 0.5). |
| `dense_minilm` | `sentence-transformers/all-MiniLM-L6-v2` over the whole candidate set. |
| `dense_e5_small` | `intfloat/e5-small-v2` with its `query:` / `passage:` prefixes. |
| `dense_bge_small` | `BAAI/bge-small-en-v1.5` with its retrieval query instruction. |
| `dense_specter2_base` | `allenai/specter2_base`, CLS pooling, **without** the proximity adapter, so not the full SPECTER2 system. |
| `hybrid_bm25_bge_rrf` | Reciprocal-rank fusion (k=60) of `bm25` and `dense_bge_small`. |
| `bm25_plus_ms_marco` | `bm25` top 100 reranked by `cross-encoder/ms-marco-MiniLM-L-6-v2`. |
| `formidable_*` | Formidable's systems from `expert_labelled_validation.rank_systems`, unchanged. |

Text is truncated to 256 tokens for the bi-encoders. Model revisions are recorded as
resolved at run time in `report.json` (`models`); they are not pinned in advance.

## Tasks

- **SciFact**: retrieve the expert-cited abstracts for each of the 188 dev claims with
  evidence, from the full 5,183-abstract corpus. Formidable's product systems rerank the
  top 100 of its BM25 and return 10, so compare them at @10.
- **TREC-COVID**: rank each of the 50 topics' NIST-judged pool. This is judged-pool
  reranking, easier than full-corpus search, and not comparable to full-corpus
  leaderboards.

Metrics: nDCG@10 (primary), P@10, R@10, MRR@10, R@100. Each system gets a paired bootstrap
95% interval of the nDCG@10 difference against Formidable's best product system and
against `bm25` (2,000 resamples, seed 20261216).

## Competitors

Published numbers are context only and are labelled with why they are not comparable
(BEIR's BM25: SciFact 0.665 over all 300 dev claims; TREC-COVID 0.656 over the full
171k-paper corpus). Elicit, Consensus, scite, Semantic Scholar search and Google Scholar
have no public API or published score on these exact queries and labels that can be used
at zero cost without scraping, so they are listed as not comparable and no number is
reported for them.

## First result (local, no models)

Run in this environment on SciFact without the model-based systems (models download only
in CI). This reproduces `formidable_product_bm25_strict` at 0.7545, the same value the
expert-labelled validation recorded for #198 (run 49974317213).

| System | nDCG@10 | vs Formidable product (bm25_strict) | vs bm25 |
|---|---|---|---|
| `bm25` | 0.8219 | +0.0674 [+0.0371, +0.1001] | |
| `formidable_bm25` | 0.7947 | +0.0402 [+0.0160, +0.0676] | -0.0272 [-0.0528, -0.0048] |
| `formidable_product_bm25_strict` | 0.7545 | | -0.0674 [-0.1001, -0.0371] |
| `bm25_rm3` | 0.7466 | -0.0079 [-0.0467, +0.0318] | -0.0753 [-0.1063, -0.0457] |
| `formidable_evidence_lexical` | 0.6624 | -0.0921 [-0.1380, -0.0467] | -0.1595 [-0.2000, -0.1202] |

Plain BM25 beats Formidable's own BM25 and its lexical product ranking on SciFact, and the
interval excludes zero. The full table with the model-based systems and TREC-COVID comes
from the workflow run on the pull request that adds this file.
