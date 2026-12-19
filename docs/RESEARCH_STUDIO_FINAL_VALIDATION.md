# Research Studio final validation candidate

This candidate extends the project-scoped Write workspace with:
- Saved-paper question tags that researchers can edit and persist.
- Bibliographic author, journal, venue, volume, issue, page and publisher metadata retained when papers are saved.
- Project-scoped PDF upload and extraction using the existing extraction pipeline, page-aware evidence chunks and source SHA-256.
- A source-page viewer that highlights exact stored passage text where present.
- Manuscript autosave and immutable revision history.
- Bounded assistant context containing saved papers, recent searches, manuscript excerpts, source-document excerpts and evidence chunk locators.
- APA-style draft reference and bibliography export, with missing metadata surfaced.
- Task and sprint tracking and a factual supervisor briefing generated from project state.
- Owner-only local workspace directory and lock-file permissions on POSIX.

Validation tests cover persistence, metadata updates, PDF signature rejection, citation completeness warnings, project assistant context, supervisor briefing content and local filesystem permissions.

Security boundaries remain explicit: local filesystem permissions are not encryption-at-rest; the current local workspace is not a hosted multi-tenant isolation boundary; extraction coverage is not semantic completeness; and draft citations need authoritative metadata verification.

The Ratification Hotfix Validation workflow is the release gate. Do not merge or deploy unless the full regression matrix, Chromium E2E, dependency/fixture audit, compile and wheel checks all pass.
