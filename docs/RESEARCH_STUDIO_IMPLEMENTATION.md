# Research Studio — implementation and operational boundaries

## Implemented
- Project-scoped three-panel Write workspace: saved library, manuscript editor and research assistant.
- Saved-paper newest-first order, keyword filtering and research-question filtering.
- Project PDF upload, signature and size checks, extraction using the existing PDF extraction pipeline, page-aware evidence chunking, SHA-256 provenance and project persistence.
- Page viewer that highlights exact stored evidence chunks when their quote text is present in the extracted page.
- Manuscript autosave, explicit save and immutable revision history through WorkspaceStore.
- Project-aware assistant context with bounded manuscript/source excerpts and evidence chunk references.
- APA 7-style draft reference export based only on stored metadata, with explicit missing-field warnings; formal bibliographic metadata still requires authoritative verification.
- Project task tracking with owner, due date, sprint/milestone, priority and status.
- Supervisor project-status briefing generated from saved records, with evidence and metadata limitations stated.
- Local filesystem permissions tightened to owner-only for workspace directories and lock file (POSIX); document files are created with secure temporary-file permissions.

## Validation coverage added
- Manuscript persistence and revision history.
- Question tagging and stable paper identifiers.
- Assistant context includes manuscript and extracted source excerpts.
- APA metadata formatting and missing-field disclosure.
- PDF upload signature validation.
- Supervisor briefing content and local workspace permissions.
- Existing Streamlit navigation smoke test includes Write.

## Security and evidence limitations
- Filesystem permissions are not encryption-at-rest. Deployments needing encryption must use encrypted volumes or a separately reviewed key-management design.
- The local WorkspaceStore is not a multi-tenant hosted data isolation layer.
- Uploaded PDFs are not assumed to be lawfully redistributable; users must respect source licences and provider terms.
- Extraction coverage does not prove complete semantic recall. OCR output, page text and evidence quotes require researcher review.
- Citation formatting is a draft and does not replace authoritative metadata resolution or a CSL-compliant citation engine.
- Task planning is project-local; it is not yet a real-time multi-user collaboration or calendar integration service.

## Release gate
The ratification workflow is the required validation authority. The current candidate must pass the full Python regression matrix, Chromium browser E2E, dependency/fixture security checks, compile and wheel inspection. No merge or deployment is implied by this document.
