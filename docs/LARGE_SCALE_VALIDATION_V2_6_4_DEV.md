# Large-scale validation setup — v2.6.4-dev

**Scope approved by user:** 100 normal-search topics first; then 100 × 5 PRI cases and 100 × 5 IASR cases. The separate ten-title benchmark follows only after this phase.

## Build and regression status

- Build version: `2.6.4-dev`.
- Advanced-search test suite: 80 passed after adding the large-scale benchmark harness tests.
- Frozen v2.4.1 core remains unchanged.
- Existing 100-topic synthetic smoke test: 100/100 exact-anchor cases passed. This is not live retrieval.

## Stage 1 runner

`benchmark/run_100_topic_baseline.py` runs the 100 frozen topic queries through the standard search engine and writes:

- Per-topic `run.json`, `top50.csv`, `doi_audit.csv`, and `blind_adjudication.csv`.
- Aggregate `run_manifest.csv/json`, `all_topics_top50.csv`, `all_topics_doi_audit.csv`, and `all_topics_blind_adjudication.csv`.
- Provider errors and capability flags remain visible in the run manifest.
- DOI registry verification is an audit field and does not silently change the original ranking.
- Gold labels are left blank for independent human judgement.

Example:

```bash
python benchmark/run_100_topic_baseline.py \
  --out benchmark/large_scale_v1/baseline \
  --iterations 4 --per-provider 50 \
  --providers OpenAlex Crossref "Semantic Scholar" \
  --limit 100
```

Optional semantic embeddings and cross-encoder ranking are requested by default and will use the documented fallback when the dependencies/model are unavailable. Use `--disable-embeddings` or `--disable-reranker` only for a controlled ablation.

## First execution attempt in this environment

A one-topic pilot was run for `T001 — AI for early cancer detection` with OpenAlex. It failed because this execution environment could not resolve `api.openalex.org` (DNS `NameResolutionError`). The runner correctly recorded `provider_errors`, zero returned records and zero gold labels; it did not report this as zero relevant literature. Crossref was separately checked and DNS resolution also failed.

Therefore no live 100-topic baseline, DOI registry audit, top-50 result set or nDCG/gold-standard metric has been completed in this environment. The script and output schema are prepared and locally tested. A network-enabled execution environment is required for the live run.

## Gold-standard definition

The engine's own top 50 is a candidate set, not a gold standard. Gold relevance labels must be assigned by blinded human adjudicators to a pooled set containing engine and comparator candidates. Labels: 0 irrelevant, 1 adjacent, 2 direct. Report P@K, nDCG@K, MRR and pool-relative Recall@K. Do not call pool-relative recall exhaustive field recall.

## Advanced stages

- PRI: five evidence-grounded inferred research questions/opportunities per topic (500 total), each linked to source paper/evidence IDs; selected direction launches a separate retrieval branch and reranking.
- IASR: five question-to-segment retrieval cases per topic (500 total). Use RAG + semantic intent matching + keyword fallback; transform available paper segments into standard AI questions; retain segment/page/chunk evidence provenance; rerank separately.
- Reuse paired question IDs across PRI and IASR where possible, allowing direct paired comparisons.
- Do not generate final 500 question sets before the topic's baseline literature corpus exists. Generic templates would not test proactive inference from literature.
