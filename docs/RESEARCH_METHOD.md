# Research method and initial evidence base

## Research question
For the query **“Sycophancy in AI”**, retrieve research where AI systems—especially large language models and multimodal models—are the object of study and sycophancy is a central or material construct. Exclude work on human sycophancy/neuroscience unless it directly studies AI systems.

## Why iterative discovery is required
The term is used across different fields and for several behaviours. A May 2026 taxonomy/expert-survey paper reports reviewing 70 AI-sycophancy papers and identifies distinct dimensions: sycophancy toward users' beliefs versus personal traits/emotions, and explicit versus implicit expression. The system therefore needs a domain filter and a broad taxonomy rather than exact phrase matching alone.

## Initial high-confidence seed set
- Anthropic (2023), *Towards understanding sycophancy in language models*: RLHF and preference judgements can reward responses matching user views over truthfulness. https://www.anthropic.com/research/towards-understanding-sycophancy-in-language-models
- Cheng et al. (2025/ICLR 2026), *ELEPHANT: Measuring and understanding social sycophancy in LLMs*: social sycophancy benchmark and user face-preservation. https://www.microsoft.com/en-us/research/publication/elephant-measuring-and-understanding-social-sycophancy-in-llms/
- Hong et al. (2025), *Measuring Sycophancy of Language Models in Multi-turn Dialogues*: SYCON Bench measures turn of flip and number of flips under user pressure. https://aclanthology.org/2025.findings-emnlp.121/
- Malmqvist (2024/2025 proceedings), *Sycophancy in Large Language Models: Causes and Mitigations*: technical survey. https://arxiv.org/abs/2411.15287
- Ye et al. (2026), *What Counts as AI Sycophancy? A Taxonomy and Expert Survey of a Fragmented Construct*: review of 70 papers and expert survey. https://arxiv.org/abs/2605.21778
- *Sycophancy in vision-language models: A systematic analysis and an inference-time mitigation framework* (2026): multimodal model sycophancy. https://www.sciencedirect.com/science/article/pii/S0925231225018892

These are starter examples found in initial web research, not a complete or independently adjudicated gold standard. Metadata, dates and versions should be verified against publisher/index records before formal citation.

## Retrieval algorithm
1. Search the same seed query in OpenAlex, Crossref and Semantic Scholar.
2. Normalize title, abstract and keywords; remove general stop words while retaining domain-specific content words and multiword expressions.
3. Score using BM25-like term matching, title overlap, exact sycophancy evidence, AI/model-domain evidence, core construct terms and phrase preservation.
4. Penalize off-domain human/neuroscience signals when AI/model evidence is absent; do not penalize a paper merely for mentioning human subjects if it studies AI systems.
5. Expand only from direct-match papers, using extracted content words in a query that retains the core phrase “sycophancy” and AI context.
6. Optionally traverse OpenAlex reference lists from direct-match papers.
7. Deduplicate and preserve provenance; stop when expansion yields no new terms/papers or iteration budget is exhausted.

## Relevance rubric
- 2 — Direct: AI/LLM/multimodal system is the research object and sycophancy is a central construct (definition, mechanism, measurement, benchmark, mitigation or impact).
- 1 — Adjacent: AI agreement, deference, agreeableness, truthfulness under user pressure or preference optimization is studied, but sycophancy is not central.
- 0 — Irrelevant: human-only social/clinical/neuroscience sycophancy or unrelated keyword use.

## Benchmark design
Use exactly the same query string, date of search, requested result depth, and inclusion criteria for all systems. Record platform, search mode, filters, query, date/time, returned rank, title, DOI, abstract and URL. Deduplicate by DOI then normalized title. Label a pooled set of results from all systems with the blinded LLM panel (`docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`; results `LLM_JUDGED`), blinded to platform. Calculate precision@10/20/50, recall within the judged pool, nDCG@10/20/50, adjacent-result rate and irrelevant-domain rate. Report unjudged records separately. The judged pool is not the universe of relevant literature, so recall is pool-relative only.

## Benchmark limitations
Scopus AI is a subscription product. This project did not authenticate to or query Scopus AI; a user-provided export is required for empirical comparison. Free tools have differing indexes and limits. Search-index absence is not equivalent to a poor ranking. The prototype's score is explainable heuristic ranking, not a validated probability of relevance. Full text is not obtained automatically.
