# Regression Report — Multi-Facet Expansion Baseline

**Date:** 2026-12-15  
**Baseline branch:** `party`  
**Development branch:** `main`  
**Status:** Baseline inventory recorded; comparative regression gate NOT RUN

## Snapshot

- Remote `party` branch created from remote `main` before any multi-facet application-code changes.
- The snapshot branch was not modified by this work.
- The snapshot's existing cloud-supervisor test file and README were checked against `main` at snapshot time and had identical blob hashes.
- Main-only additions in this increment: tracked local branch-lock hooks, an installer, and the architecture audit.

## Changes in this increment

| Change | Purpose | Regression assessment |
|---|---|---|
| `.githooks/pre-commit` | Block commits when `party` is checked out | Not runtime-tested in a local clone |
| `.githooks/pre-push` | Block pushes to/from `party` | Not runtime-tested in a local clone |
| `scripts/ops/install-party-branch-lock.sh` | Install hooks via repository-local `core.hooksPath` | Not runtime-tested in a local clone |
| `docs/MULTI_FACET_PARITY_AUDIT.md` | Record baseline architecture and integration requirements | Documentation-only |
| `docs/PARTY_BRANCH_LOCK.md` | Explain local and server-side safeguards | Documentation-only |

No search, ranking, PRI, IASR, provider, ingestion, saved-map or UI behavior was changed in this increment. No feature regression is claimed or measured.

## Required benchmark gate

The requested 100+ cases for each new facet and 100+ combined cases have not been created or run. No LLM-as-a-judge comparison has been run. There are no measured precision, recall, citation accuracy, p50/p95 latency or restricted-source-routing deltas against `party`.

Do not mark the multi-facet expansion accepted. Do not infer benchmark passage from the existing historical test reports.

## Rejection ledger

No new facet connector or ranking change was introduced in this increment, so there is no feature-level rejection to record. Future changes that regress objective citation/identifier validation, licence disclosure, SSRF controls, evidence attribution, or judged relevance must be rejected and recorded here with commit, failing cases, metrics and revert SHA.


## Step 7 — cross-facet reconciliation increment (2026-12-15)

### Main-only implementation

- Added `sycophancy_search.unified_research_item.UnifiedResearchItem`, a typed canonical envelope with facet-specific identifiers, source provenance, evidence chunks, access/licence state, classifications and graph relationships.
- Added native-record adaptation and loss-minimizing views for the existing ranker and evidence-reasoning interfaces.
- Added `ranker.score_research_items`, which routes normalized items through the existing `score_papers` implementation. This preserves one ranking implementation; it does **not** claim cross-facet score calibration.
- Added `model_assisted_pri_items` and `model_assisted_iasr_items`, which route normalized records through the existing evidence-ID-constrained PRI/IASR validation.
- Extended `ResearchMapService` with `create_from_research_item` and `attach_research_item`. Typed records retain facet, identifiers, provenance and relationship metadata in the existing persisted graph.
- Added a Research Map UI import path for JSON records across all five facets, supporting creation of a new map or attachment to an existing map. This is an explicit typed-record import bridge; automatic import from live facet result feeds awaits retrieval integration.
- Added deterministic tests for five facet adapters, unknown metadata abstention, malformed records, ranker field preservation, PRI/IASR adapter payloads and saved-map persistence/relationships.

### Regression and validation status

- The frozen `party` branch remains unchanged; GitHub comparison reports `main` ahead by 13 commits and `party` behind by 0.
- No application deployment or merge to another branch was performed.
- GitHub Actions did not return a push workflow run for the latest adapter test commit.
- A local clone/test attempt was blocked because this execution environment could not resolve `github.com`. Therefore the newly added tests have **not been executed** here.
- No live APIs or model endpoints were called. No cross-facet precision/recall, calibration or latency claim is made.
- The new cross-facet scorer intentionally reuses existing paper-centric relevance features. Facet-specific relevance calibration and a common judged benchmark remain prerequisites before using its scores to compare heterogeneous records in production.

### Known boundary / next required integration

The service layer now supports generic typed map nodes, but the Streamlit Research Map UI still primarily seeds maps from saved scholarly papers. A visible UI path for creating and attaching non-paper items must be added when multi-facet result records are available. The search engine/provider registry also remains paper-centric until the facet adapters are wired into retrieval. This increment is the shared-interface bridge, not end-to-end facet launch.
