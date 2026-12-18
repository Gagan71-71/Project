# 100-topic baseline and advanced-feature evaluation protocol

## Stage 1 — Standard search baseline

- Run the 100 frozen topic queries in `../topic_suite/topic_suite_100_v1.csv`.
- Use the standard engine, top 50 per topic, same provider set, time window, iteration budget and verification policy.
- Preserve raw run JSON, query ledger, provider diagnostics, ranking policy, DOI and integrity fields.
- A provider error, timeout, rate limit or DNS failure is a failed/incomplete retrieval attempt, never a zero-relevance result.
- Create a blind adjudication sheet for every returned top-50 candidate. Labels: 0 irrelevant, 1 adjacent, 2 direct, assigned by the blinded LLM panel (`docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`; `LLM_JUDGED`).
- Do not call the top 50 itself a gold standard. It is the engine's candidate pool. A defensible pooled gold set must also include candidates from comparison systems and/or citation searching, then be deduplicated and blindly judged.
- Compute P@5/10/20/50, nDCG@5/10/20/50, Recall@K against the judged pool, MRR for first direct hit, DOI authenticity, metadata match, duplicate rate, and provider coverage. Report recall as pool-relative unless the gold pool is independently comprehensive.

## Stage 2 — PRI (Proactive Research Intelligence)

- After Stage 1 has produced a usable corpus for a topic, analyse the retrieved papers and their available evidence.
- Generate five evidence-grounded research questions/opportunities per topic (500 total), not five generic templates.
- Every generated item must cite paper/evidence IDs and identify whether it is a research question, potential gap, contradiction, methodological opportunity or extension.
- User selects a direction; run a separate branch search; preserve original ranking; rerank branch results without allowing adjacent/irrelevant records to outrank direct records.
- Sparse corpus coverage is only possible undercoverage, never proof of a field-wide gap.

## Stage 3 — IASR (Intent-Aligned Segment Retrieval)

- Reuse the five topic questions from PRI for paired comparison where suitable; generate/record a distinct IASR query intent when necessary.
- Segment each available paper into abstract, introduction, methods, results, discussion, limitations and conclusion where full text exists. Never invent absent sections.
- Translate each actual segment into standardised AI questions with provenance to its segment/page/chunk.
- Match the user's question using RAG + semantic intent matching, with lexical/keyword fallback when semantic service is unavailable.
- Rerank in a separate result set; preserve standard rank, relevance tier and evidence spans.
- Evaluate retrieval and reranking separately. Missing full text is a coverage limitation, not evidence of no match.

## Paired design and counts

- Stage 1: 100 standard searches, target 50 ranked records each (5,000 ranked positions before deduplication).
- Stage 2: 100 × 5 = 500 PRI questions/opportunities.
- Stage 3: 100 × 5 = 500 IASR question cases.
- If the same five questions are used in PRI and IASR, preserve a shared prompt ID to allow paired comparisons.

## Gold-standard safeguards

- Blind judges to source system, original rank and model scores.
- Comparative model-output evaluation is conducted through independent, blinded LLM adjudication using ChatGPT, Claude and Gemini. New human-labelled or human-adjudicated acceptance cases are not required for the current programme. Existing published benchmark annotations may be retained for conventional benchmark metrics, with their original provenance and split definitions preserved. Use at least two non-self LLM judgements per item and report disagreements.
- External LLM judgements are secondary opinions, not gold labels.
- Never train/tune ranking weights on the final held-out test labels.
- Keep query, provider, model, prompt, timestamp, corpus snapshot and software version in provenance.
