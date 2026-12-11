# Proactive Research Recommendations — v2.6.2-dev

## Product behaviour

The recommendation layer runs after an initial literature search and paper profiling. It is optional and additive: it does not modify the original result list, raw relevance scores, or standard ranking.

A recommendation contains:
- a research direction and description;
- a rationale explaining why it is worth exploring;
- current-corpus coverage count and proportion;
- matched concepts;
- supporting paper references from the retrieved corpus;
- suggested follow-up queries;
- an explicit inference/provenance label.

The first offline profiles cover training/alignment, methodology/measurement, prevention/mitigation, guardrails/robustness, mechanisms/triggers, contradictory findings/research gaps, and human–AI effects.

## Selection and execution

When a user selects a recommendation, the UI runs its proposed queries as separate scholarly retrieval branches. The resulting corpus is deduplicated and reranked in this order:

1. Existing strict relevance tier;
2. Match to the selected research dimension;
3. Original relevance score.

The branch is stored separately and can be exported independently. The initial standard search is not mutated.

## Guardrails

- Sparse coverage in the current result corpus is called `possible_undercoverage`, not a proven research gap.
- Recommendation generation currently uses transparent deterministic concept profiles. It is not represented as an LLM-generated literature synthesis.
- Supporting-paper references are drawn from the current corpus; no paper is invented to justify a suggestion.
- Dimension fit cannot promote an adjacent or irrelevant record above a direct-relevance tier.
- Query execution is opt-in and provider failures remain visible.
- Recommendation profiles are currently sycophancy-focused; general domain-agnostic recommendation profiles are a later extension.

## Validation

`tests/test_recommendations.py` checks corpus-linked references, undercoverage language, separate query branches, strict-tier preservation and rejection of unknown recommendation IDs.

The full test suite currently passes 75 tests. The Streamlit UI was syntax-compiled but not browser-tested in this environment. Live provider execution was not run because outbound scholarly API access is unavailable here.

## Next upgrade

Replace/augment deterministic concept profiles with a model-backed synthesis adapter that consumes structured paper analyses and must cite evidence IDs for each suggested research direction. Human review and benchmark calibration are required before presenting recommendation confidence as a calibrated probability.
