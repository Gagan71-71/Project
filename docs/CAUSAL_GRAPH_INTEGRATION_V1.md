# Causal Graph Integration — V1

## Scope
This milestone adds a deterministic graph projection over already extracted and Gatekeeper-reviewed propositions. It does not perform causal discovery, infer aliases, estimate effects, or establish scientific truth.

## Data model
- Entity nodes use deterministic IDs derived from case/whitespace-normalized labels. Fuzzy synonym merging is deliberately disabled.
- Relationship edges retain proposition ID, paper ID, evidence ID, exact quotation, page/section, source hash, Gatekeeper assessment, caveats, population, timeframe and optional effect metadata.
- `direct_causal` and `empirical_effect` are marked causal edges.
- Association, null, hypothesis, reverse-direction and insufficient claims are retained as non-causal edge classes and excluded from default causal path traversal.
- Pending, failed, unreviewed, hedged, negated, reverse-ambiguous and unprovenanced claims are rejected.

## Retrieval
Directed bounded multi-hop path retrieval defaults to causal relationship types only. Each returned path includes the original evidence-bearing edges. Traversal is not itself a causal inference.

## Persistence
The graph has a schema version, deterministic serialization and structural validation. The application persists the graph as a projection alongside the causal extraction artifact; the original extraction remains the source of truth.

## Known limitations
- Entity resolution is conservative exact normalized-label matching, not ontology-backed entity linking.
- No temporal causality, mediation, moderation or cyclic equilibrium inference is implemented.
- Effect estimates are retained only when already present in source extraction; no estimator is run.
- No formal meta-analysis, automatic cohort overlap resolution, or independent expert validation is claimed.
- Model Gatekeeper review is not expert adjudication.

## Acceptance evidence
Unit tests cover deterministic IDs, provenance retention, fail-closed eligibility, association separation, directed multi-hop retrieval, serialization and invalid bounds. The GitHub QA workflow must execute the tests on the integrated branch before this milestone is marked CI-verified.

## Live research integration
Query-time abstract extraction attaches a per-paper graph to the paper result. The research engine merges graph projections across deduplicated retrieved papers while retaining edge-level paper IDs and source hashes. New Research exposes bounded multi-hop evidence-path search across the merged graph. Uploaded-PDF extraction uses the same graph projection and path-search functions.
