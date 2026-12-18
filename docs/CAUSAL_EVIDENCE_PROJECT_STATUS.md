# Causal Evidence Intelligence — Project Status

**As of:** 2026-12-10  
**Current integrated application PR:** #34 (open draft; not merged)  
**Current graph integration branch:** `feature/causal-graph-v1-2026-12-10`  
**Baseline:** PR #34 head `b9e85d78848fa1956f1b0d458a71b2e94c6d0372`  
**Status:** Existing causal workflow integrated in PR #34; V1 provenance-preserving graph projection added on the graph branch. CI validation for the new graph changes is pending.

## Current implementation state

### Verified in PR #34 source
- Query-time causal proposition extraction from retrieved abstracts.
- Exact evidence IDs, quotations, offsets and source hashes validated during ingestion.
- Separate contextual Gatekeeper review with explicit model-adjudicated / not expert-validated status.
- Direction-aware ranking restricted to eligible reviewed propositions.
- Uploaded-PDF extraction, page-level evidence, causal proposition extraction and Gatekeeper review.
- Project persistence of source documents and causal extraction artifacts.
- Multi-study comparison and duplicate/cohort safeguards.
- Design-aware risk-of-bias framework recommendations; not complete automated RoB assessments.

### Added on graph integration branch (CI pending)
- `src/sycophancy_search/causal_graph.py`: deterministic graph projection from already Gatekeeper-reviewed propositions.
- Exact source quote, evidence ID, paper ID, page/section, source hash, Gatekeeper assessment and caveats retained on every edge.
- Direct causal and empirical-effect edges separated from association, null, hypothesis, reverse-direction and insufficient edges.
- Unreviewed, failed, hedged, negated, reverse-ambiguous and unprovenanced claims fail closed.
- Deterministic entity IDs use normalized case/whitespace only; fuzzy alias merging is intentionally disabled.
- Versioned JSON serialization and graph structural validation.
- Bounded directed multi-hop evidence-path retrieval; default traversal includes causal relationship types only.
- Uploaded-PDF UI displays graph entities/edges and supports bounded evidence-path queries.
- Query-time abstract ingestion now attaches per-paper graph projections; the research engine merges them into a multi-paper graph and the New Research UI exposes bounded evidence-path retrieval.
- Graph projection is included in the causal extraction result and therefore persists with the existing causal extraction artifact.

### Additional linguistic guardrail
- Lexical triage now explicitly recognizes common negated causal forms such as "does not cause", "doesn't cause", "cannot cause" and "does not reduce" as null/negative findings rather than positive causal claims.
- Adversarial regression cases added; CI execution pending.

## Explicit limitations
- The graph is an evidence-linked projection, not causal discovery or proof.
- Entity resolution does not merge synonyms, abbreviations or ontological equivalents.
- Claim-level temporal-direction assessment, explicit mediation/moderation claim validation and feedback-loop (cycle) reporting are implemented (`causal_structure.py`; `docs/CAUSAL_EXTENSIONS_2026-12-13.md`). These are representation checks on claims made in papers, not causal inference. Feedback-loop solving, cyclic equilibrium analysis, mediation/interaction effect estimation and model extraction of mediation/moderation claims remain unimplemented. Validation is synthetic only.
- No graph database or external graph service is required; graph JSON is a derived project artifact.
- No formal random-effects meta-analysis, prediction intervals or automatic cohort-overlap resolution are claimed.
- Quantitative CATE, DML, IV and survival estimators from the V7 reference implementation have not been adopted.
- Gatekeeper judgments remain model-assisted and are not independent expert validation.
- DOI-held-out real-paper validation, expert adjudication, calibration and production monitoring remain outstanding.

## Validation boundary
- PR #34 exact-head application QA previously passed 11/11 jobs at SHA `b9e85d78848fa1956f1b0d458a71b2e94c6d0372`. That evidence does not validate subsequent graph-branch changes.
- The graph branch includes focused unit tests and is configured to run them through the focused GitHub Actions QA gate.
- No graph-branch CI result is claimed until the workflow completes.
- Synthetic tests validate deterministic software behavior, not scientific accuracy.
- Independent real-paper scientific validation and external expert review remain pending.

> Superseded for the current programme (2026-12-17): human adjudication is no longer a required gate; see `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`.

## Release boundary
- Latest application release candidate: PR #34, open draft and not merged.
- Graph-enhanced release candidate: graph integration branch, pending CI.
- No production deployment or production-readiness claim.
- No merge or deployment has been performed.
