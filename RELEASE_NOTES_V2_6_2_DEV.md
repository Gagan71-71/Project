# v2.6.2-dev — Proactive Research Recommendations

- Adds corpus-derived research-direction recommendations after the initial search.
- Recommendations include training/alignment, methodology/measurement, prevention, guardrails/robustness, mechanisms/triggers, contradictions/gaps and human–AI effects.
- Every suggestion includes corpus coverage, matched concepts, supporting paper references and proposed follow-up queries.
- Sparse coverage is labelled possible undercoverage, never a proven field-wide research gap.
- Users can opt into a selected direction; each selected direction runs as an independent retrieval branch and separate ranking.
- Standard search records, scores and ranking remain unchanged.
- Branch ranking preserves strict relevance tiers first, then dimension fit, then original relevance score.
- Current recommendation inference is deterministic corpus profiling, not LLM-generated analysis. Model-backed synthesis remains a future adapter and must cite the corpus evidence.
