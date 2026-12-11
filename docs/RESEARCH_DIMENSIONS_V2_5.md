# Research Dimensions — v2.5.0 development

## Goal
Expand scholarly discovery through distinct, auditable research dimensions while keeping relevance accuracy and discovery breadth as separate acceptance criteria. Neither is allowed to be silently traded for the other.

## Query protocol
1. Run the user's exact query unchanged as the baseline branch.
2. Run one focused query for each of 11 dimensions: definitions/taxonomy; mechanisms/causes; triggers/elicitation; training/alignment; measurement/benchmarks; mitigation; outcomes/harms; human–AI interaction; agents/multimodal; related constructs; limitations/open problems.
3. Preserve query, dimension, query type, provider and iteration provenance on every candidate. When a paper is found through multiple dimensions, merge metadata without discarding its discovery paths.
4. Apply the existing identity merge, live record verification, relevance screening, ranker and optional verifier to all dimension results. No dimension bypasses verification or relevance screening.
5. Continue with bounded lexical expansion after the dimension seeds have run. Citation expansion remains separately labelled.
6. Report distinct retained-paper counts per dimension and keep provider failures visible. A failed/limited provider call is not interpreted as zero relevant literature.

## Default run budget
- Exact baseline: 1 query.
- Dimension seeds: 11 queries.
- Default batch: 4 queries per iteration. With 22 dimension branches, allow enough iterations to complete all branches and bounded lexical follow-up.
- Further iterations can use lexical expansion and citation discovery, subject to configured iteration/query limits.

## Evaluation
Evaluate P@5/10/20/50 and nDCG@5/10/20/50 separately from unique relevant discovery, dimension coverage, thematic diversity, and adjacent-topic noise. Use a common independently adjudicated pool for platform comparisons. The prior AI-assisted labels remain exploratory, not human gold labels.

## Limitations
- The taxonomy is a research-planning scaffold, not a validated ontology.
- Provider search syntax differs; quoted phrase behavior is not guaranteed to be identical across providers.
- Query branching increases retrieval calls and can increase latency/rate-limit exposure.
- This increment does not add full-text search, semantic query embeddings, LLM relevance verification, or broader corpus partnerships. Those remain later work items.


## v2.5.1 extension

- Two query variants per dimension are now planned, within a bounded iteration budget.
- Non-sycophancy topics use a generic topic-anchored research taxonomy; the sycophancy-specific vocabulary is not reused for unrelated topics.
- OpenAlex citation expansion and optional local semantic/cross-encoder scoring are surfaced as separate capabilities.
- Results are separated into direct/core, adjacent/supporting, and screened-out tiers. Discovery dimension count and citation count cannot promote a record across tiers.
- See `RETRIEVAL_AND_RANKING_POLICY_V2_5_1.md` for the formal policy.
