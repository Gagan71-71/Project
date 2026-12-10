# Causal Evidence Intelligence — Project Status

**As of:** 2026-12-08  
**GitHub issue:** #17  
**Implementation branch:** `feature/causal-evidence-intelligence-2026-12-08`  
**Baseline commit:** `879e6faa4ec05c9c7a5b8f3f57f743b03c583de5` (PR #15 head)  
**Status:** Specification and benchmark protocol established; implementation not yet started.

## Completed setup
- Inspected existing evidence pipeline, evidence-intelligence implementation, architecture, test plan, gap register, implementation status, security review and relevant tests.
- Confirmed existing reusable foundations: source-aware PDF/page chunking, optional local semantic retrieval with TF-IDF fallback, evidence identity/provenance validation, passage-level support/contradiction/neutral/insufficient classification, abstention and independent-paper aggregation safeguards.
- Created `docs/CAUSAL_EVIDENCE_INTELLIGENCE_SPEC.md`.
- Created `docs/CAUSAL_EVIDENCE_BENCHMARK_PROTOCOL.md`.
- Opened GitHub issue #17 to track implementation and acceptance.
- Created a dedicated feature branch from the current PR #15 head. No existing branch or PR was merged or modified.

## Current verified boundary
The current code has evidence-classification and contradiction-analysis primitives. It does not yet establish a complete, calibrated causal-analysis workflow with contextual packets, design-specific appraisal, aligned estimands, cohort-overlap handling and independently validated study-level causal synthesis.

No new code, test fixtures, benchmark runs, model calls or scientific validation were performed as part of this setup commit. Historical validation reports are not evidence for the new capability.

## Implementation sequence
1. Contract and test audit; compatibility map.
2. Versioned schemas for causal question, study profile, relationship claim, evidence span, assessment and synthesis.
3. Deterministic validation for direction, exact source spans, evidence IDs and unknown fields.
4. Context packet assembly across abstract, methods, results and limitations.
5. Conservative verifier and explicit abstention policy.
6. Design-specific study appraisal and claim comparability.
7. Cross-study contradiction versus heterogeneity synthesis.
8. UI integration and report export.
9. Synthetic counterfactual/adversarial tests, full regression, security and performance checks.
10. DOI-held-out expert-adjudicated real-paper evaluation and release review.

## Release boundary
- Software implementation: not started.
- Automated tests for the new capability: not run.
- Existing project regression status: historical only; must be rerun on the feature branch.
- Synthetic causal benchmark: not run.
- Real-world scientific validation: not run.
- External expert validation: not run.
- Production readiness: not established.

## Non-negotiable scientific guardrails
- No causal proof from an LLM verdict alone.
- No universal 19-point study score or arbitrary 5% threshold.
- No equating p-value, sample size, geography, recency or study label with causal validity.
- No abstract-only claim that full-text limitations were reviewed.
- No forced winner when evidence is mixed or insufficient.
- No counting multiple passages or overlapping cohorts as independent studies.
- Preserve papers; qualify individual claims rather than deleting entire sources.


## Ollama and continuous engineering loop setup

- Inspected autonomous_cycle and local_research_ops. Existing autonomous cycle supports a configurable isolated coding-agent command and local reports; local_research_ops provides scheduled QA.
- Confirmed no Ollama-specific client, test-completion event consumer, durable event queue or bounded automatic repair/retest/push loop is established in this branch.
- Added docs/OLLAMA_CONTINUOUS_ENGINEERING_LOOP.md describing the target event-driven architecture, Ollama integration boundary, scheduler modes, isolation, retry limits and acceptance tests.
- Runtime implementation, Ollama model selection/health checks, event consumer, repair controller and end-to-end validation remain outstanding.
- The existing no-network container policy must not be weakened to connect to host Ollama. An explicit, restricted and tested model endpoint path is required.


## First implementation slice — 2026-12-08

**Branch:** `feature/causal-retrieval-first-slice-2026-12-08`

### Implemented in repository (not yet execution-verified)
- Added `src/sycophancy_search/causal_propositions.py` with versioned dataclasses/enums for source spans, causal propositions, study profiles and gatekeeper assessments.
- Added deterministic exact-quote, offset and optional source-hash validation.
- Added conservative lexical relationship triage. It explicitly marks itself as requiring semantic gatekeeper review and does not claim to establish causality.
- Added structured Gatekeeper packet construction using both local context and Global Anchor, including the user's no-over-rejection/domain-calibration guardrails.
- Added transparent study-profile descriptors and context-comparability screening. No universal study-quality score is calculated.
- Added narrow explicit directional query parsing and structured-claim alignment.
- Integrated the structured causal alignment signal into `ranker.score_papers`. A validated forward-direction proposition adds a separately exposed ranking component; a reverse-direction-only proposition receives a negative component. Shared keywords without structured claims receive no directional boost.
- Added tests covering quote integrity, source offsets/hash, hedging/association/null/reverse direction, context unknowns, Gatekeeper schema validation and ranker directionality.

### Not yet implemented
- A production extractor/gatekeeper model adapter wired into the ingestion workflow.
- Automated Global Anchor extraction from paper sections.
- Persisting and indexing propositions from actual PDF/provider ingestion.
- Query-time cross-encoder input augmentation with validated proposition passages.
- Full contradiction cluster synthesis and study-level adjudication.
- Independent gold-set benchmark and real-paper evaluation.

### Verification status
- Code and tests have been committed to the feature branch.
- Tests have **not** been executed in this chat environment.
- A pull request against the repository's configured engineering CI base is required to trigger the self-hosted macOS regression workflow. CI results will be recorded separately from code presence.
- No synthetic accuracy, real-world accuracy, or production-readiness claim is made.
