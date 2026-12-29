# Causal engine map (main at 0088357)

Paths are under `src/sycophancy_search/` unless stated.

## Two model-driven engines plus rule readers
| Engine | What it does | Model |
|---|---|---|
| **NeuroSync**: `causal_engine_service.py` > `causal_llm_pipeline.py` | Question > proposition > search > rerank > adjudicate > guardrails G01-G17 > appraisal > verdict | Claude Code, `haiku` by default (`NEUROSYNC_CLAUDE_MODEL`); local Ollama when the chatbot calls it |
| **Extraction**: `causal_ingestion.py` | Pulls quoted causal claims from pages, Gatekeeper review, graph (`causal_graph.py`, `causal_structure.py`) | OpenAI-compatible client, or Claude in full paper analysis |
| **Rule readers** | `structured_adjudication.py`, `proposition_evidence.py`, `causal_verdict.py`, `causal_adjudicator.py`, `causal_term_ranking.py` | None |

## Who calls what
| Entry point | Uses |
|---|---|
| Streamlit button "Run NeuroSync deeper analysis" (`app.py`) | `causal_search_workflow.attach_causal_reading` > NeuroSync |
| Saved paper tabs (`ui_panels/paper_analysis.py`) | NeuroSync on one paper |
| REST `POST /v1/causal/answer` (`api_server.py`) | NeuroSync |
| MCP tool `answer_causal_question` (`mcp_server.py`) | NeuroSync |
| **Chatbot** (`manuscript_assistant.chat_turn` > `manuscript_tools.run`) | NeuroSync on up to 20 saved abstracts with the local model: no full text, matcher, registry, ChEMBL or harm pass |
| Chatbot, every saved-paper answer | `causal_context.py`, `scientific_adjudication.py` |
| PDF upload in `app.py` | extraction, Gatekeeper, graph paths, `scientific_assurance.assess_causal_claims` |
| `full_paper_analysis.py` (and `paper_sections.py`) | extraction with Claude |
| Collections UI, `/v1/project/collections/analyse`, exports | `collection_analysis` > `proposition_evidence`, `causal_verdict` > `causal_precedents` |
| Literature search (`engine.py`, `ranker.py`) | causal alignment score for ranking; causal-term ordering in `app.py`. Extraction runs only from `scripts/ops/causal_evidence_run.py` |
| `facet_reasoning.py`, `facet_semantics/causal_levels.py` | causal levels for IASR/PRI |
| Also touched | `evidence_appraisal.py`, `deep_reading.py`, `study_statistics.py` |
| CI | `.github/workflows/causal-engine-autonomous-qa.yml`, failure responder, repair agent |
| Benchmarks | `benchmark/adjudication_run.py`, `improvement_loop.py`, `causal_llm_top5.py`, `causal_evidence_benchmark.py` |

## Shared local model (blast radius)
`local_chat_client.py` reads `SYCO_LOCAL_LLM_MODEL` (default `qwen2.5:7b-instruct`). Pointing it at a new model
changes the chatbot, its NeuroSync runs, licence-statement reading (`ui_panels/access_panel.py`), the research graph
panel and `scripts/plan_tests.py`. Test all of them, not only causal cases.

## Gaps found on 29 Dec 2026 (rule-reader probes and prompt-size estimate; no model was called)
1. "We randomly assigned 40000 households..." is not recognised as randomised; the verdict is ASSOCIATION_ONLY.
   The pattern expects "randomised"/"randomized"/"trial". Affects medical text too.
2. A difference-in-differences study reads as ASSOCIATION_ONLY, although `causal_levels.py` lists that design as
   causal inference. The two layers disagree.
3. A clean randomised energy result is INSUFFICIENT_EVIDENCE because no report states blinded/objective outcome,
   analysis by assigned group and concealed allocation. With `strict=False` it is SUPPORTED. The strict rule is
   deliberate; do not switch it off. An energy profile needs approval.
4. Search and design rules are medical: PubMed, ClinicalTrials.gov, ChEMBL, "placebo" default comparator.
   There is no energy field in `causal_adjudicator.FIELDS`.
5. Percentage points and percent share the same small/large limits (5 and 20 by default).
6. The chat only starts NeuroSync for certain words. "Does time-of-use pricing cut peak demand?" does not start it;
   "Do home energy reports reduce electricity use?" does.
7. The local model is given `num_ctx` 8192. A rerank prompt for 20 abstracts of 268 words is about 16,000 tokens
   (characters / 4), so it is likely cut off. Measure with Ollama's token counts in Batch 0.

## What earlier rounds showed (`benchmark/adjudication/runs/LOOP_ROUNDS.md`)
Round 3 raised correct statuses from 45 to 63 of 130 but critical errors rose from 6 to 25, so it did not meet the
bar. Practice errors had reached 0 while fresh-set errors stayed high: wording rules did not generalise.
