# Phase 1.4.2 — Persistent Multi-document Evidence Workflow

**Build scope:** Local single-user Research Intelligence Workspace.

## Changes implemented

1. Multi-document PDF mapping now retains the extracted page text in the page ledger, rather than retaining only page counts and candidate passages.
2. Page ledgers retain extraction method, table extraction output and embedded-image inventory when the PDF backend provides them.
3. The Access & Evidence UI now offers a project destination for multi-document analysis.
4. When a project is selected, the workflow stores each original PDF with SHA-256 identity, page text, page-level extraction metadata and evidence chunks.
5. The workflow stores the complete multi-document evidence report, coverage ledger, evidence register, query and source-artifact references as a project artifact.
6. The report is versionable through the existing project artifact/revision mechanism and is included in workspace backup/export.
7. Tests cover extracted page text retention and end-to-end persistence of original PDF, source extraction and collection evidence report.

## Verification executed

- Baseline before changes: 360 tests passed.
- Focused new/updated tests: 14 passed.
- Full regression after changes: 362 passed.
- Python compilation: see final test evidence.
- ZIP integrity: see final release evidence.

## Scope boundaries that remain explicit

This build does not claim that every engineering feature in a possible hosted research SaaS has been implemented. Hosted multi-tenant identity, authorization, database migration, deployment, secrets management and load/security engineering are a separate architecture. DNS connection pinning for arbitrary URL fetches is not implemented; the current generic URL audit must remain restricted and must not be exposed as an arbitrary public fetch endpoint. Publisher-specific correction/retraction notice coverage is not exhaustive. Semantic retrieval and cross-encoder reranking remain optional local model capabilities and can fall back to lexical retrieval. Figure interpretation requires a configured model and human review; embedded-image inventory is not figure understanding.

## Acceptance outcome

The previously non-persistent multi-document extraction workflow is now project-persistent for the local application. No claim is made that semantic recall, scientific correctness, external provider coverage, browser behavior, native OS compatibility or hosted deployment is certified by this engineering build.
