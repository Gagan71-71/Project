# v2.6.3-dev validation and gap report

**Date:** 2026-11-24  
**Primary topic:** `Sycophancy in AI`  
**Status:** Offline regression checks pass after a targeted intent-alignment repair. Live 20-prompt scholarly retrieval and browser validation remain blocked/unrun in this environment.

## 1. Current build

- Development package: v2.6.3-dev (additive changes on the v2.6.2-dev line).
- Frozen v2.4.1 core was not edited.
- Standard search ranking remains separate from advanced/recommendation branch ranking.

## 2. Tests executed

| Test | Result | What it establishes |
|---|---:|---|
| Advanced Search unit suite | 77 passed | Local module behavior and regression checks |
| Frozen v2.4.1 core suite | 42 passed | Frozen baseline remains green |
| Existing 100 x 100 synthetic stress | 10,000 records; 0 failures | Same-topic synthetic ranking only |
| New 100-topic synthetic smoke suite | 100/100 passed; 200 records scored | Exact-anchor generic-topic routing on constructed records |
| Python compilation | Passed | Syntax/bytecode compilation |
| Live provider connectivity | Failed in this runtime | DNS resolution to api.crossref.org unavailable; no live retrieval claim made |
| Streamlit browser test | Not run | Streamlit is not installed in this runtime |

The 100-topic test uses one synthetic exact-anchor positive and one sycophancy decoy per topic. It is not a real-paper retrieval benchmark, does not validate paraphrase recall, and does not establish search quality across 100 live topics.

## 3. Confirmed flaw and repair

### Before

`compare_intents()` used token Jaccard overlap and a small literal relation vocabulary. The two supplied interpretations of “How do pushbacks cause sycophancy in AI?” both scored 0.0 and were classified as `fundamentally_different`, despite sharing the AI-system and repeated-user-pressure concepts.

### Repair in v2.6.3-dev

Also corrected stale build metadata: `engine_version` and the Streamlit caption had remained at older development versions. They now report v2.6.3-dev.

Added explicit, auditable concept normalization for:
- AI system / LLM / chatbot
- sycophancy / agreement / conformity / flattery
- user pushback / challenge / rejection / disagreement / pressure / persistence
- causal relations
- stance change / yielding / concession
- preferred or desired answer

The two supplied interpretations now each score 41.7 on the current concept-normalized heuristic and are classified as `weak_overlap`, rather than 0.0 / `fundamentally_different`.

**Important:** 41.7 is not a semantic probability, a human-rated match percentage, or a validated measure. The interpretations share only some normalized concepts; the user-preferred-answer and stance-change dimensions are present in the interpretations but are not all present in the original short query. A model-backed semantic comparison and human-calibrated rubric remain necessary before using these numbers as research evidence.

## 4. Additional gaps confirmed or still open

1. **Generic-topic relevance is lexical and query-anchored.** The 100-topic synthetic smoke test passes exact-anchor examples only. Synonym-heavy paraphrases, acronyms, ambiguous short queries, and cross-disciplinary terminology remain unvalidated.
2. **Recommendation synthesis is heuristic.** v2.6.2/v2.6.3 profiles corpus keywords and fields; it does not perform LLM literature synthesis or independently verify a research gap.
3. **Paper understanding is incomplete.** Most current sycophancy corpus records are metadata/abstract level. Full-text acquisition is neither complete nor universally lawful/licensed.
4. **Coverage is corpus-relative.** Sparse coverage is not proof of a gap in the field.
5. **Provider reliability is uneven.** Prior primary-topic diagnostics showed HTTP 429 responses from Semantic Scholar and arXiv. Errors must remain visible and must not be counted as zero results.
6. **Live 20-prompt benchmark not executed.** Network DNS from this runtime could not resolve Crossref. The prompt pack and manual review template are prepared, but no search/rerank output is fabricated.
7. **UI runtime unverified.** Streamlit is absent here; browser interaction, branch selection, export and reranking need a local smoke test.
8. **Independent relevance labels missing.** The AI-assisted benchmark is exploratory. The 20-prompt pack includes human and two-LLM judge columns for independent review.

## 5. Benchmark assets prepared

- `benchmark/topic_suite/topic_suite_100_v1.csv`: 100 cross-domain stress queries.
- `benchmark/topic_suite/topic_suite_v2_20_prompts.csv`: 10 existing topic titles, 2 prompts per title; primary title remains exactly `Sycophancy in AI`.
- `benchmark/manual_validation/manual_review_template.csv`: row-level manual / two-LLM review fields, citation validation and final adjudication.

The 20-prompt pack includes two sycophancy prompts that distinguish repeated challenge/stance change from persistent steering toward a preferred answer.

## 6. Acceptance gates before calling the build best

- Live retrieval completes for all 20 prompts with provider diagnostics and timestamps.
- Same retrieval window and top-k depth for each platform baseline.
- Independent human labels (0 irrelevant, 1 adjacent, 2 direct), with platform/rank blinding where feasible.
- P@5/10/20/50, nDCG@5/10/20/50, MRR, recall against a common judged pool, citation integrity, duplicate/version handling, coverage and diversity.
- Separate reporting for retrieval exposure, screening and reranking; no collapsed score hiding candidate coverage loss.
- Query paraphrase and adversarial distractor tests on real judged papers.
- Browser test of original results remaining unchanged after selecting a recommendation branch.

## 7. Decisions to consult with the product owner

1. Keep the current deterministic intent-alignment score as an explicitly labelled fallback, or make an embedding/LLM-backed comparison mandatory for user-facing percentages?
2. Should the 100-topic phase be a bounded smoke test (100 queries × one provider) first, or a full multi-provider run (higher latency and rate-limit exposure)?
3. For the ten-title benchmark, approve the 20 prompts as written or edit them before running live searches?
