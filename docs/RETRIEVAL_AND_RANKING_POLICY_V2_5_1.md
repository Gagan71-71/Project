# Retrieval and ranking policy — v2.5.1 development

## Non-negotiable rule

Discovery breadth and relevance accuracy are separate objectives. A paper is not more relevant because it was found by more dimensions, citation chaining, or a larger number of providers. Citation counts are influence/context metadata, not relevance evidence.

## Retrieval channels

1. **Exact baseline:** the user query runs unchanged and is tagged `baseline`.
2. **Dimension branches:** two bounded, topic-anchored query variants per dimension. The Sycophancy in AI query uses its domain-specific 11-dimension taxonomy. Other topics use a generic research taxonomy, avoiding accidental reuse of sycophancy-specific vocabulary.
3. **Lexical expansion:** high-signal terms from direct/adjacent records generate a small number of separately tagged branches.
4. **Citation graph:** OpenAlex backward references and forward citing works are separately tagged `citation_graph`. Citation discovery adds candidates; it does not promote them.
5. **Hybrid ranking signals:** BM25 lexical retrieval is always available. Sentence-transformer semantic scores and cross-encoder reranking are optional local capabilities and report whether their models actually loaded. A missing model yields zero semantic/reranker contribution, not a fabricated score.

## Ranking order

The result order is lexicographic:

1. Direct topical relevance (`rank_tier=0`)
2. Adjacent/supporting relevance (`rank_tier=1`)
3. Irrelevant/screened-out (`rank_tier=2`)

Within a tier, sort by calibrated relevance score, then citation count as a tie-breaker only. Neither citation count nor discovery path can override a relevance tier. The run exports separate `ranked_core_results`, `ranked_supporting_results`, and `screened_out_results` lists. The all-records list remains available for auditability.

## Topic generalization

The sycophancy taxonomy is specific to the `Sycophancy in AI` topic. Other titles use generic dimensions: definitions, mechanisms, methods/evidence, measurement, findings/outcomes, interventions, populations/contexts, comparisons, applications, limitations/gaps, and foundational/recent work. Generic dimension queries preserve the user's full title/topic as a quoted anchor.

## Acceptance tests

- Exact query is executed first and unchanged.
- All configured dimensions have distinct provenance.
- Non-sycophancy topics do not receive sycophancy-specific query terms.
- More discovery dimensions and higher citation counts cannot move an adjacent record above a direct record.
- Provider errors and unavailable optional models remain visible.
- Breadth is measured separately from P@K/nDCG and direct-relevance precision.

## Universal search intelligence and Top-100 (v2.5.2 development)

The universal layer adds transparent, domain-agnostic navigation signals:

- **Intent clusters:** overview/definition, evidence/research, methods/implementation, measurement/benchmarks, solutions/mitigation, impact/risks, comparison, policy/governance, news/updates, critique/limitations, or general reference.
- **Technical depth:** introductory/unknown, practitioner, or technical. This describes content density and is not a truth, quality, or relevance judgment.
- **Information gain / novelty:** the MMR selector penalizes near-duplicate content within the same relevance tier and adds a small intent novelty bonus. It does not alter the underlying relevance score.
- **Domain profiles:** the intent vocabulary is generic and can be extended with vertical-specific profiles (academic, legal, product, news, documentation) rather than forcing one universal source-quality rubric.

The default visible ranked result set is now Top 100. The full verified/deduplicated corpus remains available separately for audit. The MMR selector preserves strict relevance tiers: direct results precede adjacent results, and adjacent results precede screened-out results. No intent label, novelty score, source count, or citation count can promote a record across a tier.

The current implementation is a deterministic lexical baseline. It does not claim semantic understanding, true factual information gain, or domain-complete classification. These heuristics require evaluation against labelled queries before their weights are increased.
