# Engineering-only continuation — PR #5

## User priority
Complete the remaining engineering implementation. Independent validation may wait. Do not let unavailable expert reviewers, native Windows/macOS machines, live provider credentials, production infrastructure, or external policy review stop implementation of code that can be completed and tested locally or in CI.

## Starting point
- Continue from the current head of `engineering/codex-backlog-handoff`.
- Existing review: PR #5.
- Preserve all work already committed. Do not reset, recreate, or rewrite history.
- Read the existing requirements, architecture, implementation status, gap register, test plan/evidence, security review and handoff before editing.

## Scope: engineering work to complete now

### 1. Close implementation gaps in security controls
- Inspect the new Docker/Podman execution wrapper and every call site (agent, test, benchmark). Verify no path can silently fall back to host execution.
- Harden container arguments, mount paths, workspace ownership, read-only root, no-network mode, dropped capabilities, no-new-privileges, resource limits, image pinning/configuration and cleanup. Add deterministic tests for malformed config, missing runtime/image, mount escape attempts, command parsing, cleanup and fail-closed behavior.
- Inspect generic URL validation and proxy configuration. Implement robust URL parsing, redirect revalidation, private/reserved IPv4 and IPv6 rejection, credential/query redaction, timeout/size limits, and explicit failure states. Do not claim DNS pinning or proxy enforcement unless the application can verify it; keep the feature disabled/fail-closed if it cannot.
- Review every outbound network path (generic URL audit, browser, scholarly providers, model endpoint) and document/control each separately.
- Re-audit symlink/path traversal, archive extraction, project isolation, secrets, subprocess environment and logs. Fix every reproducible local defect.

### 2. Complete IASR engineering
- Trace the full application path from user query through intent analysis, evidence extraction, model orchestration, result rendering and persistence.
- Improve question decomposition for entities, actions, causal relations, conditions, outcomes, population/context, methods and scope.
- Use stable evidence unit IDs and preserve paper identity plus available page/section/table/figure locators.
- Enforce valid evidence references and exact quote provenance at every model boundary.
- Distinguish supported, partially supported, contradicted and unaddressed/insufficient evidence; abstain when evidence is absent.
- Keep scores explicitly uncalibrated unless a real calibration implementation and dataset exist.
- Ensure results are visible and useful in the actual UI/API, not just helper modules.
- Add deterministic synthetic tests for concept-mention false positives, irrelevant passages, contradictory passages, missing locators, duplicate IDs, invalid quotations, empty evidence and abstention.

### 3. Complete PRI engineering
- Trace candidate opportunities through retrieval, generation, validation, ranking, UI and export.
- Ground each opportunity in exact supporting passages and identify counterevidence when available.
- Distinguish retrieved-corpus undercoverage from a field-wide gap.
- Reject unsupported novelty claims, fabricated references, missing evidence, overconfident language and hypotheses with no traceable basis.
- Include transparent rationale and uncertainty. Preserve disagreement between sources.
- Add deterministic negative and edge-case tests and verify the full app/API integration.

### 4. Complete benchmark tooling and data integrity
- Make import, normalization, deduplication, quarantine, annotation, scoring and export reproducible.
- Validate DOI/URL normalization, source identity, duplicate conflicts, invalid labels and missing judgments.
- Support P@10, Recall@10, nDCG@10, evidence support and coverage only when the necessary labels exist; never treat unjudged records as irrelevant.
- Add an annotation workflow with explicit label definitions, reviewer identity separation, adjudication state, versioning and export/import validation.
- Ensure reports clearly distinguish metric unavailable, insufficient labels and measured scores.
- Add tests for each state and integrate the benchmark workflow into the project interface/CLI where appropriate.

### 5. Complete retrieval engineering
- Inspect lexical, TF-IDF and semantic paths, model loading, caching, fallbacks and configuration.
- Fix broken integration and configuration paths; provide deterministic fallback behavior when optional models are absent.
- Add a repeatable benchmark harness to compare retrieval modes on any available labelled fixtures. Do not fabricate expert results or change default ranking without evidence.
- Preserve source/rank provenance and prevent duplicate or stale results.

### 6. Complete persistence and operational reliability
- Trace project, chat, document, report, benchmark and monitoring persistence end-to-end.
- Fix data loss, race conditions, partial writes, stale caches, backup/restore defects, migration gaps, retry/deduplication errors and provider failure isolation that can be reproduced.
- Ensure new IASR/PRI/benchmark artifacts persist and reload correctly.
- Add migration/version handling where needed, with backward compatibility tests.

### 7. Complete UI/API integration and test infrastructure
- Ensure all implemented functionality is reachable from the Streamlit UI, REST API or documented CLI/MCP interface as appropriate.
- Add/repair Playwright tests and browser installation/setup automation; make browser tests runnable in CI where practical.
- Add missing PyMuPDF/OCR optional dependency groups and deterministic fixtures; do not make optional heavyweight dependencies silently required for core installs.
- Add clean-environment setup, package/build checks and reproducible CI dependencies.
- Fix all actual code/test failures that are not genuinely external. For external-only tests, separate the test selection clearly and provide a reproducible CI job or dependency setup.

## Validation expected for engineering completion
Run, fix and rerun:
- Focused unit/integration/security tests.
- Full deterministic suite with `DISABLE_EMBEDDINGS=1`.
- Compileall and `git diff --check`.
- Streamlit AppTest and Playwright E2E where installable.
- Package installation/build in a clean supported Python environment.
- Backup/restore and persistence tests.
- Static secret and generated-artifact scan.
- Regression on Python 3.11, 3.12 and 3.13 using GitHub Actions.

A test blocked only by unavailable external access can remain deferred, but the underlying implementation, deterministic tests and setup must be completed where possible. Do not count an environment-blocked test as passed.

## Explicitly deferred — do not block engineering completion
These may remain open with precise notes:
- Independent expert-labelled scientific relevance and synthesis validation.
- Human adjudication and inter-rater reliability.
- Live external provider/model quality validation requiring user credentials or external network access.
- Native Windows validation when no Windows runner is available.
- Production deployment, hosted multi-tenant operation and external security sign-off.
- Independent verification of a customer-managed egress proxy or infrastructure controls outside the repository.

Do not mark these independent validations as complete.

## Delivery
- Continue on `engineering/codex-backlog-handoff` and update PR #5.
- Make coherent commits; no force push, no history rewrite.
- Update all persistent project records and the PR description with implemented changes and exact test evidence.
- Do not merge, deploy production, provision paid infrastructure, add secrets, enable API-billed Codex workflows or weaken security.
- Do not stop after an audit or plan. Implement all feasible engineering work in this run.
- If a genuine blocker prevents an implementation, state the exact missing dependency and finish all other independent engineering tasks.
