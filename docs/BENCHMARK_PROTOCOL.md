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
Comparative model-output evaluation is conducted through independent, blinded LLM adjudication using ChatGPT, Claude and Gemini. New human-labelled or human-adjudicated acceptance cases are not required for the current programme. Existing published benchmark annotations may be retained for conventional benchmark metrics, with their original provenance and split definitions preserved. The blinded LLM panel in `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md` labels each pooled unique result 0/1/2 using RESEARCH_METHOD.md; labels are `LLM_JUDGED`. Report per-judge results and inter-judge agreement; mark large disagreements DISPUTED. Include a short reason for each label. Do not count unlabelled records as irrelevant.

## Metrics
- Emit no relevance metric until the gold pool has explicit valid 0/1/2 labels. Missing, malformed or conflicting duplicate labels remain unjudged/quarantined; never default them to label 0.
- Precision@k: label-2 records among judged top-k results divided by the number judged in top k. Report judged coverage; where every top-k result is judged, this equals conventional P@k.
- Recall@k (judged pool): label-2 records retrieved in top k divided by all label-2 records in the manually judged pool.
- nDCG@k: graded gain using labels 0, 1, 2.
- Adjacent rate: label-1 share of top k.
- Irrelevant rate: label-0 share of top k.

## Interpretation
A system may retrieve fewer papers but rank more relevant papers first. Compare precision and nDCG for ranking quality, and recall/coverage for discovery breadth. State the corpus and query budget. Do not claim global recall or superiority from a small manually labelled pool.

The benchmark harness normalizes DOI fields and DOI-resolver URLs to the same identity and removes duplicate returned records. Consensus and Scopus exports with prior screening labels are directional unless judgements have been independently reviewed and adjudicated; they are not expert ground truth. Engine output without labels has no P/R/nDCG result.

For an incomplete judged pool, unjudged results do not count as irrelevant. Precision and recall use the judged labels and include judged-coverage metadata. nDCG is withheld if any retrieved top-k result is unjudged; compare nDCG only after the compared top-k set has been adjudicated.
