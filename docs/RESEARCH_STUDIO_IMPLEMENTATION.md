# Research Studio implementation

## Scope
This change adds a project-scoped Write workspace to the existing Streamlit application. It is intentionally implemented on the existing WorkspaceStore rather than introducing a parallel frontend or storage system.

## Implemented in this candidate
- Persistent three-column Write page: saved library, manuscript editor, research assistant.
- Saved papers ordered newest-first using their persisted `saved_at` timestamps.
- Question-aware filters using explicit paper tags/question metadata, with a fallback to the saved search question.
- Project-scoped manuscript artifacts with change-triggered autosave and an explicit Save action.
- Manuscript revisions retained through WorkspaceStore.update_artifact.
- Source-linked citation placeholders using only metadata already present on the selected saved paper; formal citation rendering is not fabricated when author metadata is missing.
- Project-aware assistant calls through the existing model orchestration interface.
- Tests for question tagging, stable paper keys, and manuscript autosave/revision persistence.

## Existing infrastructure reused
- WorkspaceStore JSON persistence with atomic replacement and a cross-process FileLock.
- Existing project boundaries and artifact event/revision history.
- Existing model client and project_chat_reply context builder.
- Existing dependency declarations for Streamlit, filelock, PDF parsing and tests. No additional runtime package is required for this initial UI slice.

## Explicit limitations / remaining work
- Saved search records currently include metadata and abstracts; the UI does not claim that every saved PDF has been fully extracted or indexed.
- Full-paper extraction, page-level highlights, evidence chunks and question-aware passage reranking must be connected to the existing Access & Evidence and evidence-intelligence pipelines before complete-paper coverage can be claimed.
- Citation placeholders are not yet a full CSL-compatible citation manager; complete author, title, venue, year and DOI metadata must be validated before producing a formatted reference.
- Real-time multi-user collaboration, operational task/sprint planning, supervisor briefing generation, project-wide search across every artifact type, and browser-based Word-like rich-text editing remain subsequent implementation work.
- Local project-folder persistence is not equivalent to hosted multi-tenant isolation or encryption-at-rest. Deployment security must be assessed separately before any hosted rollout.

## Validation
The candidate adds focused pytest coverage and extends the existing Streamlit navigation smoke test to include Write. Full regression, browser E2E, wheel build and dependency audit must pass in the ratification-hotfix workflow before this candidate is considered validated.
