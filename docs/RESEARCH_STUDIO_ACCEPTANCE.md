# Research Studio acceptance candidate

This candidate contains the latest Research Studio implementation on the ratification hotfix branch, including a regression fix ensuring simultaneous manuscript title/content autosaves do not overwrite revision history with stale project state.

Implemented features:
- Three-panel project-scoped Write workspace.
- Saved-paper newest-first library, editable research-question tags and bibliographic metadata persistence.
- PDF upload, validation, extraction, page-aware evidence chunks, source hash and highlighted page viewer.
- Manuscript autosave, explicit save and immutable revision history.
- Project-aware assistant context with bounded manuscript and extracted source excerpts.
- APA-style draft reference export with explicit missing-metadata warnings.
- Research task/sprint tracking and factual supervisor briefing.
- Owner-only local workspace directories and lock-file permissions on POSIX.

Tests include the combined manuscript title/body autosave regression to protect revision history.

Release remains gated on the full ratification workflow: Python 3.11/3.12/3.13 regression, Chromium E2E, dependency/fixture audit, compilation and wheel inspection. Filesystem permissions are not encryption-at-rest; this local workspace is not hosted multi-tenant isolation. No deployment or main merge is implied.
