# Formidable — Consolidated Delegated Build Plan

**Baseline:** `main` at `b37a0169a9b934d3ed2e9f2c26a21b988fd35c37` (checked 2026-12-17).  
**Execution:** GitHub-hosted/cloud-first; isolated feature branches and reviewable PRs.  
**Release controls:** No merge/deploy without owner approval. Locked `party` snapshot is out of scope and must not be written. No new recurring paid API spend.

## Scope / linked work items
- [#213 Saved Research Collections and multi-format outputs](https://github.com/Gagan71-71/Project/issues/213)
- [#214 Contextual scientific reasoning and quantitative effects](https://github.com/Gagan71-71/Project/issues/214)
- [#215 End-to-end causal evidence and multi-study synthesis](https://github.com/Gagan71-71/Project/issues/215)
- [#216 Multi-facet research expansion and Saved integration](https://github.com/Gagan71-71/Project/issues/216)
- [#217 Reproducible scientific benchmark programme](https://github.com/Gagan71-71/Project/issues/217)
- [#218 Event-triggered cloud CI repair](https://github.com/Gagan71-71/Project/issues/218)

Existing open PRs remain separate work: #206 egress proxy security; #207 cloud-first research egress (draft); #209 four causal/claim-check safeguards; #211 retrieval baseline comparisons. Review and integrate without duplicate implementation.

## Required execution order
1. Inventory the complete current repository, open PR diffs, CI, workflows, artifacts, architecture docs and all existing Saved/causal/facet modules. Map each acceptance requirement to code/tests or mark gap.
2. Complete and validate the event-driven CI responder/repair path first, but keep credentialed repair disabled until an explicit live-acceptance canary and all owner configuration requirements are met.
3. Build the contextual scientific reasoning and causal multi-study pipeline on existing foundations.
4. Complete Saved collections and all requested export formats; preserve provenance, licences and access constraints.
5. Complete facet adapters, cross-facet retrieval/ranking and Saved integration.
6. Execute recorded benchmark datasets and comparable external baselines; produce consolidated reproducible report and artifacts.
7. Run focused tests, full Python matrix, integration/browser tests, security/dependency checks, package builds and exact-head PR CI. Repair failures safely and rerun.

## Hard requirements
- Use immutable/pinned dataset and model versions, checksums, licences, leakage-safe DOI/cohort splits, deterministic manifests and retained raw artifacts.
- Separate synthetic tests, expert-labelled evaluation, published contextual references, live-provider results and LLM-judge results.
- LLM judge is secondary; deterministic integrity/licence/access/provenance checks remain hard gates.
- Abstain for insufficient evidence; preserve exact quotes/locators; do not promote association to causation.
- Audiobook output must be accurately described: script, generated audio, or both.
- Never invent results, metrics, data access, test passes, code changes or provider coverage.
- Use small isolated PRs with clear dependencies and an integration PR after individual workstreams pass.
- Never weaken tests or gates to get green.
- No merging or deployment. Report only review-ready work or concrete owner-only blockers, with evidence.

## Definition of done
All six issues are implemented or explicitly blocked with proof; all PR CI is green on exact heads; required benchmark reports/artifacts exist and are inspected; no unresolved release-blocking security/provenance/licence issues; integration and browser acceptance pass; docs describe actual architecture, model/data choices, operating cost, limitations and results.