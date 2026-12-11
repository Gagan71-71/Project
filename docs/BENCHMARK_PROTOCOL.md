# Platform benchmark protocol

## Primary query
`Sycophancy in AI`

Run it verbatim on the prototype and each comparator. Do not give the prototype a more detailed query than the baselines.

## Systems
1. Our iterative engine (OpenAlex + Crossref + Semantic Scholar; report each source and merged results).
2. Scopus AI (subscription access required).
3. Semantic Scholar (free).
4. Elicit (free tier limits apply).
5. Consensus (free tier limits apply).

## Collection sheet
For each platform capture: date/time, exact query, mode, filters, result depth, rank, title, DOI, abstract, URL, export limitations and notes. Keep top 50 where available; use the same k for each comparison.

## Judging
Two reviewers independently label each pooled unique result 0/1/2 using RESEARCH_METHOD.md. Resolve disagreements by discussion; report inter-rater agreement (Cohen's kappa) if two independent raters are available. Include a short reason for each label. Do not count unlabelled records as irrelevant.

## Metrics
- Precision@k: directly relevant (label 2) among top k divided by k.
- Recall@k (judged pool): label-2 records retrieved in top k divided by all label-2 records in the manually judged pool.
- nDCG@k: graded gain using labels 0, 1, 2.
- Adjacent rate: label-1 share of top k.
- Irrelevant rate: label-0 share of top k.

## Interpretation
A system may retrieve fewer papers but rank more relevant papers first. Compare precision and nDCG for ranking quality, and recall/coverage for discovery breadth. State the corpus and query budget. Do not claim global recall or superiority from a small manually labelled pool.
