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
