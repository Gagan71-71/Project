# Research Studio validation handoff

The current hotfix branch contains the Research Studio Write page, project-aware assistant context, saved-paper question filters, manuscript autosave, revision history, source-linked citation placeholders and focused tests.

The validation candidate is this branch plus this handoff commit. The ratification workflow must validate the exact candidate SHA with:
- Full pytest suite on Python 3.11, 3.12 and 3.13.
- Streamlit/Chromium browser E2E.
- Dependency audit and benchmark-fixture security checks.
- Application compile and wheel build/inspection.

No result is assumed before the workflow reports completion. A successful CI result validates software regression and packaging on the configured hosted runners; it does not establish hosted multi-tenant isolation, encryption-at-rest, full-paper ingestion quality, citation-style completeness or multi-user real-time collaboration.

No merge to main or production deployment is authorized by this validation handoff.
