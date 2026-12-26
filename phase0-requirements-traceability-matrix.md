# Phase 0 — Requirements Traceability Matrix

**Branch:** `feature/research-workspace-unified-ux` (merged to `main` at commit `46fb72c`)
**Audit date:** 2026-12-20
**Auditor:** Claude (Phase 0 of Master Execution Order)

---

## Status Key

| Status | Meaning |
|--------|---------|
| ✅ IMPLEMENTED | Fully present in code and functional |
| 🟡 PARTIAL | Code exists but incomplete or not fully wired |
| ❌ MISSING | Not implemented; needs new work |
| 🔧 NEEDS REDESIGN | Exists but requires UI/UX overhaul per spec |

---

## 1. Navigation Shell & Unified Layout

### Master Build Prompt §3: Product Information Architecture

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 1.1 | Sidebar with grouped navigation | ✅ | `workspace_sidebar.py:149-277` | 4 groups: Start, Evidence & Analysis, Plan & Write, Workspace |
| 1.2 | 15 pages defined in layout | ✅ | `workspace_layout.py:21-180` | All 15 `WorkspacePage` entries present |
| 1.3 | `GROUP_ORDER` navigation order | ✅ | `workspace_layout.py:16` | Start → Evidence & Analysis → Plan & Write → Workspace |
| 1.4 | `FLOW` research progression | ✅ | `workspace_layout.py:182-192` | Projects → New Research → … → Write |
| 1.5 | Project progress tracking | ✅ | `workspace_layout.py:230-280` | `project_progress()` with stage counts |
| 1.6 | Readiness vocabulary | ✅ | `workspace_layout.py:194-213` | `readiness_text()` with early/beta/stable |
| 1.7 | Per-page purpose and answers metadata | ✅ | `workspace_layout.py` | Each page has `purpose`, `answers`, `limits`, `needs` |
| 1.8 | New Chat button in sidebar | ✅ | `workspace_sidebar.py:189-191` | Creates chat via STORE |
| 1.9 | Projects expander in sidebar | ✅ | `workspace_sidebar.py:194-215` | With project actions (rename, notes, export, duplicate, trash) |
| 1.10 | Recent chats in sidebar | ✅ | `workspace_sidebar.py:217-250` | With chat actions (rename, notes, export, move, duplicate, trash) |
| 1.11 | Tester-view caption in local mode | ✅ | `workspace_sidebar.py:255-259` | Fixed in Phase 1 (commit `f8ad476`) |

### Master Build Prompt §4: UI/UX Design Requirements

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 1.12 | Research Command Centre layout | 🔧 | `app.py` | Spec calls for redesigned pages; current pages are functional but not redesigned to match the approved Command Centre mockups |
| 1.13 | Consistent page headings | ✅ | `app.py` | `page_heading()` used on all pages |
| 1.14 | Wide layout | ✅ | `app.py:52` | `layout="wide"` in `set_page_config` |
| 1.15 | Sidebar expanded by default | ✅ | `app.py:52` | `initial_sidebar_state="expanded"` |

---

## 2. Project & Chat Lifecycle

### Master Build Prompt §13: Project and Chat Lifecycle

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 2.1 | Create project with name/description | ✅ | `app.py:2016-2028` (Projects page) | Form-based creation with duplicate name check |
| 2.2 | Active project selector | ✅ | `app.py:2030-2035` | Selectbox with index tracking |
| 2.3 | Project detail view (searches, papers, notes, artifacts) | ✅ | `app.py:2037-2080` | Full project card with activity, saved papers, notes, artifacts |
| 2.4 | Project export (JSON) | ✅ | `app.py:2080` + `workspace_exports.py:100` | Download button on project page |
| 2.5 | Project export (ZIP with chats, documents, maps) | ✅ | `workspace_exports.py:155-172` | Full ZIP with symlink safety checks |
| 2.6 | Project export (RIS) | ✅ | `workspace_exports.py:131-148` | Standard bibliographic format |
| 2.7 | Project export (BibTeX) | ✅ | `workspace_exports.py:131-148` | LaTeX-compatible |
| 2.8 | Project export (CSV metadata) | ✅ | `workspace_exports.py:119-130` | Paper metadata fields |
| 2.9 | Project export (Markdown) | ✅ | `workspace_exports.py:106-118` | Structured project summary |
| 2.10 | Chat export (PDF) | ✅ | `workspace_exports.py:189` | Via `_pdf_bytes()` |
| 2.11 | Chat export (DOCX) | ✅ | `workspace_exports.py:187` | Via `_docx_bytes()` |
| 2.12 | Chat export (Markdown) | ✅ | `workspace_exports.py:183` | Via `chat_markdown()` |
| 2.13 | Chat export (TXT) | ✅ | `workspace_exports.py:185` | Plain text |
| 2.14 | Chat export (Sources ZIP) | ✅ | `workspace_exports.py:191-204` | Chat + project papers/artifacts/source docs |
| 2.15 | Project rename | ✅ | `workspace_sidebar.py:28-33` | Via sidebar popover |
| 2.16 | Project notes | ✅ | `workspace_sidebar.py:34-42` | Text area with artifact storage |
| 2.17 | Project duplicate | ✅ | `workspace_sidebar.py:67-72` | Via STORE.duplicate_project |
| 2.18 | Project trash | ✅ | `workspace_sidebar.py:73-78` | Via STORE.trash_project |
| 2.19 | Chat rename | ✅ | `workspace_sidebar.py:86-91` | Via sidebar popover |
| 2.20 | Chat notes | ✅ | `workspace_sidebar.py:92-100` | Text area |
| 2.21 | Chat move to project | ✅ | `workspace_sidebar.py:112-120` | Selectbox + move |
| 2.22 | Chat duplicate | ✅ | `workspace_sidebar.py:121-126` | Via STORE.duplicate_chat |
| 2.23 | Chat trash | ✅ | `workspace_sidebar.py:127-132` | Via STORE.trash_chat |
| 2.24 | Trash restore and permanent delete | ✅ | `app.py:2508-2541` | With confirmation checkbox for purge |
| 2.25 | Evidence bundle export/import per project | ✅ | `app.py:2082-2132` (Projects page) | Content-addressed, integrity-checked |
| 2.26 | WorkspaceStore persistence layer | ✅ | `workspace_store.py` (1774 lines) | JSON-file-based project/chat/document store |

---

## 3. New Research Page

### Master Execution Order §4: New Research

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 3.1 | Facet-based search with FACET_TREE categories | ✅ | `app.py:272-980`, `research_discovery.py` | 8 categories: articles, patents, datasets, clinical, citations, funding, identifiers, other |
| 3.2 | Discovery depth slider | ✅ | `app.py` (New Research section) | Configurable iterations |
| 3.3 | Records per provider slider | ✅ | `app.py` (New Research section) | Configurable per_provider count |
| 3.4 | Embedding search toggle | ✅ | `app.py` (New Research section) | `use_embeddings` checkbox |
| 3.5 | Reranker toggle | ✅ | `app.py` (New Research section) | `use_reranker` checkbox |
| 3.6 | Causal extraction toggle | ✅ | `app.py` (New Research section) | `use_causal` checkbox |
| 3.7 | Form-based query submission | ✅ | `app.py` (New Research section) | `st.form` with submit button |
| 3.8 | Redesigned UI per Command Centre mockup | 🔧 | — | Functional but not redesigned to match approved visual spec |

---

## 4. Research Facets Page

### Master Execution Order §5: Research Facets Redesign

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 4.1 | Multiselect facet filtering | ✅ | `app.py:982-1094` | Per-category facet selection |
| 4.2 | Query intent detection | ✅ | `app.py` + `facets/query_intent.py` | Intent-based query routing |
| 4.3 | Per-provider result display | ✅ | `app.py` (Research Facets) | Results grouped by provider |
| 4.4 | Result selection and saving | ✅ | `app.py` (Research Facets) | Save to project |
| 4.5 | Research Map integration | ✅ | `app.py` (Research Facets) | Link to map from results |
| 4.6 | Dataset upload panel | ✅ | `app.py` (Research Facets) | Via `ui_panels/dataset_panel.py` |
| 4.7 | Provider status diagnostics | ✅ | `app.py` (Research Facets) | Via `ui_panels/provider_status.py` |
| 4.8 | Restricted/embargoed record handling | ✅ | `app.py` (Research Facets) | Safety warnings for access-limited records |
| 4.9 | Redesigned UI per Command Centre mockup | 🔧 | — | Functional but not redesigned |

---

## 5. Find & Collect Sources (Access & Evidence)

### Master Execution Order §6: Find & Collect Sources

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 5.1 | Paper access resolver tab | ✅ | `app.py:1216-1270` | OpenAlex, Crossref, Europe PMC metadata |
| 5.2 | Unpaywall DOI lookup | ✅ | `app.py` (Access & Evidence) | Lawful access location check |
| 5.3 | Access safety warnings | ✅ | `app.py` (Access & Evidence) | Warnings for restricted content |
| 5.4 | Multi-document evidence extraction | ✅ | `app.py:1270-1308` | PDF upload with map-reduce analysis |
| 5.5 | Page-level coverage metrics | ✅ | `app.py` (Access & Evidence) | Coverage tracking per document |
| 5.6 | Evidence-grounded synthesis | ✅ | `app.py` (Access & Evidence) | Via OpenAICompatibleClient |
| 5.7 | Project persistence of documents and evidence | ✅ | `app.py` (Access & Evidence) | Save to project artifacts |

---

## 6. Extract & Examine Evidence (Evidence Lab)

### Master Execution Order §7: Extract & Examine Evidence

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 6.1 | Study corpus extraction from PDFs | ✅ | `app.py:1308-1370` | Upload or project-saved PDFs |
| 6.2 | Study disagreement investigation | ✅ | `app.py:1370-1420` | For exactly 2 studies |
| 6.3 | Reviewer-confirmed study-level synthesis | ✅ | `app.py:1420-1480` | With estimand alignment checking |
| 6.4 | Risk-of-bias framework recommendation | ✅ | `app.py` (Evidence Lab) | Framework selection |
| 6.5 | Claim assessment against passages | ✅ | `app.py:1480-1520` | Via EvidenceIntelligence |
| 6.6 | Atomic claim check with deterministic verifiers | ✅ | `app.py:1520-1545` | Deterministic verification |
| 6.7 | Contextual claim reading | ✅ | `app.py:1545-1564` | Via `interpret_record_claim` |
| 6.8 | Imported evidence bundle loading | ✅ | `app.py` (Evidence Lab) | Integrity-checked import |

---

## 7. Scientific Assurance (Research Quality Check)

### Master Execution Order §9: Research Quality Check

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 7.1 | Reproducibility manifest (content-addressed) | ✅ | `app.py:1564-1620` | SHA-256 hashing |
| 7.2 | Dataset source/transformation provenance | ✅ | `app.py:1620-1680` | Page-level lineage |
| 7.3 | DOI-held-out dataset split | ✅ | `app.py:1680-1720` | Salt-based assignment |
| 7.4 | Independent reviewer adjudication | ✅ | `app.py:1720-1780` | Disagreement handling |
| 7.5 | Evidence integrity profile (non-scalar) | ✅ | `app.py:1780-1850` | Diagnostics + sample-size distribution |
| 7.6 | Study appraisal validation | ✅ | `app.py:1850-1890` | Domain-specific validation |
| 7.7 | Adjudicated benchmark evaluation | ✅ | `app.py:1890-1924` | Accuracy, macro F1, false causal upgrade rate, grounding, calibration |

---

## 8. Systematic Review

### Master Execution Order §10: Systematic Review

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 8.1 | Protocol definition and validation | ✅ | `app.py:1924-1950`, `systematic_review.py` | With protocol freeze |
| 8.2 | Record deduplication from CSV | ✅ | `app.py:1950-1970` | Duplicate detection |
| 8.3 | Dual-review screening with adjudication | ✅ | `app.py:1970-1990` | Reviewer disagreement handling |
| 8.4 | Structured extraction validation | ✅ | `app.py:1990-2005` | Field-level checking |
| 8.5 | PRISMA-style flow reconciliation | ✅ | `app.py:2005-2015` | Arithmetic verification |

---

## 9. Research Map

### Master Execution Order §11: Research Map

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 9.1 | Research graph tab | ✅ | `app.py:2180-2210` | Via `research_map/streamlit_component.py` |
| 9.2 | Saved papers, searches and artefacts | ✅ | Saved Papers and Projects pages | Separate Research Map tab removed |
| 9.3 | Citation graph refresh | ✅ | `app.py` (Saved Papers) | Reconciled graph construction |
| 9.4 | Literature monitoring (live pub-status checks) | ✅ | `app.py` (Saved Papers) | Crossref/OpenAlex status checks |
| 9.5 | Saved collections tab | ✅ | `app.py` (Research Map) | Via `render_collections` |
| 9.6 | Deduplication | ✅ | `app.py` (Research Map) | Cross-provider dedup |

---

## 10. Manuscript Workspace (Write Page)

### Master Execution Order §12: Manuscript Workspace — Three-Panel Layout

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 10.1 | Project picker | ✅ | `app.py:2394-2410` | Active project selection |
| 10.2 | Output format selection (MODES/DELIVERABLES) | ✅ | `app.py:2410-2420` | From DELIVERABLES tuple |
| 10.3 | Roadmap builder | ✅ | `app.py:2420-2440` | AI-based source placement |
| 10.4 | Evidence inventory display | ✅ | `app.py` (Write) | Evidence references |
| 10.5 | Reference list | ✅ | `app.py` (Write) | From `reference_list()` |
| 10.6 | Manuscript outline export (Markdown, JSON, PDF) | ✅ | `app.py` (Write) | Via `manuscript_outline_markdown()` |
| 10.7 | **Three-panel layout** (sources / editor / preview) | ✅ | `app.py` (Write, Tab 1 "Manuscript") | **IMPLEMENTED in Phase 4 (commit 0450302).** Three-column layout: left (saved research library), centre (section-based manuscript editor with citation insertion and export), right (evidence assistant with paper Q&A and causal propositions). |
| 10.8 | Early-stage warning | ✅ | `app.py` (Write) | Explicit: "this workspace plans and outlines. It does not write manuscript text" |
| 10.9 | Full manuscript text generation | 🟡 | `app.py` (Write, Tab 1 "Manuscript") | **PARTIAL.** The manuscript editor provides section-based editing with text areas, citation insertion, and export. Users compose and edit text manually. AI-assisted full text generation (auto-drafting from outline) is not implemented. |

---

## 11. Audiobook Workflow

### Master Execution Order §13: Audiobook Workflow Preservation

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 11.1 | Audiobook as a deliverable type | ✅ | `workspace_sidebar.py:9` | In DELIVERABLES tuple |
| 11.2 | Audiobook generation workflow | 🟡 | `app.py` (Write) | Audiobook is listed as an output format option but the actual audio generation pipeline needs verification. The Write page can produce outlines for audiobook format, but the full TTS pipeline is unclear. |

---

## 12. NeuroSync / Causal Engine Integration

### Master Build Prompt §5: NeuroSync — Causal Engine Integration

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 12.1 | Causal engine entry point | ✅ | `causal_engine_service.py` (366 lines) | `answer_causal_question()` — full pipeline |
| 12.2 | Proposition extraction from question | ✅ | `causal_engine_service.py:46-58` | LLM-based with strict validation |
| 12.3 | Search term widening | ✅ | `causal_engine_service.py` | Via `causal_llm_pipeline.expand_question` |
| 12.4 | Drug synonym expansion (ChEMBL) | ✅ | `causal_engine_service.py` | Search-only, never evidence |
| 12.5 | Multi-provider scholarly search | ✅ | `causal_engine_service.py` | PubMed, Europe PMC, OpenAlex, Semantic Scholar, Crossref, arXiv |
| 12.6 | ClinicalTrials.gov registry check | ✅ | `causal_engine_service.py` | With PubMed NCT number lookup |
| 12.7 | Pipeline with guardrails and verifier (G16) | ✅ | `causal_engine_service.py` | Guardrails on, separate verifier call |
| 12.8 | Harm outcome analysis | ✅ | `causal_engine_service.py` | Beside benefit verdict, never mixed |
| 12.9 | `causal_llm_pipeline.py` (1308 lines) | ✅ | `src/sycophancy_search/causal_llm_pipeline.py` | Full LLM pipeline |
| 12.10 | `causal_ingestion.py` (590 lines) | ✅ | `src/sycophancy_search/causal_ingestion.py` | Evidence extraction |
| 12.11 | `causal_propositions.py` (444 lines) | ✅ | `src/sycophancy_search/causal_propositions.py` | Proposition handling |
| 12.12 | `causal_structure.py` (1139 lines) | ✅ | `src/sycophancy_search/causal_structure.py` | Graph construction |
| 12.13 | `causal_verdict.py` (939 lines) | ✅ | `src/sycophancy_search/causal_verdict.py` | Verdict computation |
| 12.14 | `causal_graph.py` (272 lines) | ✅ | `src/sycophancy_search/causal_graph.py` | Graph representation |
| 12.15 | `causal_semantic_match.py` (216 lines) | ✅ | `src/sycophancy_search/causal_semantic_match.py` | Semantic matching |
| 12.16 | `causal_precedents.py` (161 lines) | ✅ | `src/sycophancy_search/causal_precedents.py` | Precedent tracking |
| 12.17 | `causal_context.py` (702 lines) | ✅ | `src/sycophancy_search/causal_context.py` | Context management |
| 12.18 | `causal_paper_ranking.py` (364 lines) | ✅ | `src/sycophancy_search/causal_paper_ranking.py` | Paper relevance ranking |
| 12.19 | Do NOT replace with mock logic | ✅ | — | All 11 modules are real implementations (6,500+ lines total) |
| 12.20 | Do NOT create second competing engine | ✅ | — | Single canonical engine in `causal_engine_service.py` |
| 12.21 | Integration with New Research page | ✅ | `app.py` (New Research) | `use_causal` toggle |
| 12.22 | Integration with Saved Papers causal tab | ✅ | `app.py` (Saved Papers) | "Causal analysis" tab per paper |
| 12.23 | Integration with Evidence Lab | ✅ | `app.py` (Evidence Lab) | Claim assessment uses causal reasoning |
| 12.24 | Integration with Scientific Assurance | ✅ | `app.py` (Scientific Assurance) | Benchmark includes causal metrics |

---

## 13. Citation Intelligence

### Master Build Prompt §7: Automatic Citation Expansion

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 13.1 | Citation expansion module | ✅ | `citation_intelligence/expansion.py` (~21KB) | Full implementation |
| 13.2 | Citation reconciliation | ✅ | `citation_intelligence/reconciliation.py` (~23KB) | Cross-provider reconciliation |
| 13.3 | Citation identity resolution | ✅ | `citation_intelligence/identity.py` (~18KB) | DOI/PMID/title matching |
| 13.4 | Author disambiguation | ✅ | `citation_intelligence/authors.py` (~16KB) | Author identity resolution |
| 13.5 | Citation analysis | ✅ | `citation_intelligence/analysis.py` | Citation metrics |
| 13.6 | scite integration | ✅ | `citation_intelligence/scite.py` | Supporting/contradicting citations |
| 13.7 | Do NOT expose as user-facing toggle | ✅ | — | No UI toggle for citation expansion; runs internally |

---

## 14. Evidence Pipeline

### Master Build Prompt §8: Evidence Library and Paper Management

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 14.1 | `evidence_appraisal.py` (1184 lines) | ✅ | `src/sycophancy_search/evidence_appraisal.py` | Study quality appraisal |
| 14.2 | `evidence_intelligence.py` (529 lines) | ✅ | `src/sycophancy_search/evidence_intelligence.py` | Evidence extraction |
| 14.3 | `evidence_quality.py` (394 lines) | ✅ | `src/sycophancy_search/evidence_quality.py` | Quality metrics |
| 14.4 | `evidence_bundle.py` (382 lines) | ✅ | `src/sycophancy_search/evidence_bundle.py` | Bundle export/import |
| 14.5 | `evidence_pipeline.py` (268 lines) | ✅ | `src/sycophancy_search/evidence_pipeline.py` | Pipeline orchestration |
| 14.6 | `evidence_chain.py` (203 lines) | ✅ | `src/sycophancy_search/evidence_chain.py` | Evidence chain tracking |
| 14.7 | `evidence_integrity_profile.py` (173 lines) | ✅ | `src/sycophancy_search/evidence_integrity_profile.py` | Non-scalar diagnostics |

---

## 15. Saved Papers (Central Research Library)

### Master Execution Order §8: Saved Papers as Central Library

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 15.1 | Project-scoped paper library | ✅ | `app.py:1095-1216` | Paper list per project |
| 15.2 | Deliverable filtering | ✅ | `app.py` (Saved Papers) | Filter by deliverable type |
| 15.3 | Evidence & claims analysis tab | ✅ | `app.py` (Saved Papers) | Per-paper tab |
| 15.4 | Causal analysis tab | ✅ | `app.py` (Saved Papers) | Per-paper tab |
| 15.5 | Quality & integrity tab | ✅ | `app.py` (Saved Papers) | Per-paper tab |
| 15.6 | Review history tab | ✅ | `app.py` (Saved Papers) | Per-paper tab |
| 15.7 | Linked artifact display | ✅ | `app.py` (Saved Papers) | Via `analysis_refs`/`linked_artifacts` matching |
| 15.8 | Action buttons (Evidence Lab, Scientific Assurance) | ✅ | `app.py` (Saved Papers) | Navigate to analysis pages |
| 15.9 | Deliverable assignment popover | ✅ | `app.py` (Saved Papers) | Assign paper to deliverable |
| 15.10 | Project-level quality overview | ✅ | `app.py` (Saved Papers) | Aggregate quality metrics |
| 15.11 | Full paper view with all metadata | 🔧 | `app.py` (Saved Papers) | Exists but needs redesign per spec |

---

## 16. Security, Access Control & Data Provenance

### Master Build Prompt §15: Security and Data Provenance

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 16.1 | Role-based access control | ✅ | `access_control/` (1750 lines total) | roles.py, accounts.py, gate.py, etc. |
| 16.2 | `AccessControl.from_env()` | ✅ | `app.py:75` | Returns None in local mode |
| 16.3 | `has_permission()` checks | ✅ | `app.py` (multiple pages) | `can()` wrapper used throughout |
| 16.4 | Audit log with chain verification | ✅ | `app.py:2541-2545` (Access Admin) + `access_control/audit.py` | Chain integrity check |
| 16.5 | Tester/owner role distinction | ✅ | `ui_role.py` + `app.py:62-64` | FORMIDABLE_UI_ROLE env var |
| 16.6 | Tester filter (scrub diagnostics) | ✅ | `ui_role.py` | `install_tester_filters(st)` |
| 16.7 | Response guard | ✅ | `access_control/response_guard.py` | Output filtering |
| 16.8 | Workspace scoping | ✅ | `access_control/workspace_scope.py` | Project isolation |
| 16.9 | Abuse detection | ✅ | `access_control/abuse.py` | Rate limiting / abuse |
| 16.10 | Data retention policies | ✅ | `access_control/retention.py` | Retention rules |
| 16.11 | Credential safety (no API keys in UI/logs) | ✅ | `app.py` (Settings) | "API keys are not displayed in this interface" |
| 16.12 | Symlink safety in exports | ✅ | `workspace_exports.py:160-163` | Explicit symlink check and rejection |
| 16.13 | Path traversal protection in exports | ✅ | `workspace_exports.py:166-167` | Resolved path must be under project root |
| 16.14 | Evidence bundle size limit (256 MB) | ✅ | `app.py` (Projects) | `MAX_BUNDLE_BYTES` check |
| 16.15 | Non-finite JSON rejection | ✅ | `app.py` (Projects) | `parse_constant` rejection in evidence import |
| 16.16 | Backup restricted to administrators | ✅ | `app.py` (Settings) | `can("workspace.backup")` gate |
| 16.17 | Backup restore audit logging | ✅ | `app.py` (Settings) | `ACCESS.log("admin.change", ...)` |

---

## 17. Exports & Deliverables

### Master Execution Order §17: Exports and Deliverables

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 17.1 | PDF export (chat) | ✅ | `workspace_exports.py:189` | Via `_pdf_bytes()` |
| 17.2 | DOCX export (chat) | ✅ | `workspace_exports.py:187` | Via `_docx_bytes()` |
| 17.3 | Markdown export (chat + project) | ✅ | `workspace_exports.py:183,106` | Both paths |
| 17.4 | TXT export (chat) | ✅ | `workspace_exports.py:185` | Plain text |
| 17.5 | JSON export (project) | ✅ | `workspace_exports.py:103` | Full project JSON |
| 17.6 | CSV export (project metadata) | ✅ | `workspace_exports.py:119` | Paper metadata |
| 17.7 | RIS export (project) | ✅ | `workspace_exports.py:131` | Bibliographic |
| 17.8 | BibTeX export (project) | ✅ | `workspace_exports.py:131` | LaTeX-compatible |
| 17.9 | ZIP export (project with chats + docs + maps) | ✅ | `workspace_exports.py:155` | Full archive |
| 17.10 | Sources ZIP export (chat) | ✅ | `workspace_exports.py:191` | Chat + source docs |
| 17.11 | Deliverable types (Audiobook, Article, PPTX, Synthesis, Study Guide) | ✅ | `workspace_sidebar.py:9` | DELIVERABLES tuple |

---

## 18. Research Discovery & Provider Integration

### Master Build Prompt §6: Research Discovery

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 18.1 | FACET_TREE with 8 categories | ✅ | `research_discovery.py:12-120` | articles, patents, datasets, clinical, citations, funding, identifiers, other |
| 18.2 | Provider facet adapters | ✅ | `facets/search.py` | FACET_PROVIDERS registry |
| 18.3 | Field-scoped record filtering | ✅ | `research_discovery.py:160-203` | `field_scoped_records()` |
| 18.4 | Facet semantics subsystem | ✅ | `facet_semantics/` (8 modules) | causal_levels, confidence, contracts, contradictions, explanations, fragments, relationships, synthesis |
| 18.5 | Patent sources | ✅ | `facets/patent_sources.py`, `facets/patents.py` | Patent search |
| 18.6 | Dataset sources | ✅ | `facets/datasets.py` | Dataset discovery |
| 18.7 | Archive sources | ✅ | `facets/archive_sources.py` | Archive integration |
| 18.8 | Reference sources | ✅ | `facets/reference_sources.py` | Reference data |
| 18.9 | USPTO ODP | ✅ | `facets/uspto_odp.py` | Patent search |
| 18.10 | Plugins page (provider capabilities) | ✅ | `app.py:2495-2508` | Shows FACET_PROVIDERS per facet |

---

## 19. Settings & Configuration

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 19.1 | Research provider configuration | ✅ | `app.py:2457-2470` | Environment-based |
| 19.2 | AI model connection status | ✅ | `app.py:2470-2480` | 3-env-var check |
| 19.3 | Model feature description | ✅ | `app.py` (Settings) | Lists enabled features |
| 19.4 | Workspace backup/restore | ✅ | `app.py:2480-2500` | Admin-gated |
| 19.5 | Scheduled literature monitoring | ✅ | `app.py` (Settings) | Daily 7am local monitor |
| 19.6 | Research integrity disclaimers | ✅ | `app.py` (Settings) | Explicit caveats |

---

## 20. Access Admin

| # | Requirement | Status | Location | Notes |
|---|-------------|--------|----------|-------|
| 20.1 | Workspace/principal display | ✅ | `app.py:2541-2542` | Shows workspace_id |
| 20.2 | Audit log chain verification | ✅ | `app.py:2543-2545` | Entry count + chain intact/broken |

---

## SUMMARY: What Exists vs. What's Missing

### Fully Implemented (Ready — no new code needed)
- Navigation shell and sidebar (15 pages, 4 groups, flow, progress)
- Project lifecycle (create, rename, duplicate, trash, restore, purge)
- Chat lifecycle (create, rename, notes, move, duplicate, trash, export)
- All 10 export formats (PDF, DOCX, MD, TXT, JSON, CSV, RIS, BibTeX, ZIP, Sources ZIP)
- NeuroSync causal engine (11 modules, 6,500+ lines, fully integrated)
- Citation intelligence (8 modules, fully internal — not exposed as toggle)
- Evidence pipeline (7 modules, 3,133 lines)
- Research discovery with 8 facet categories
- Facet semantics subsystem
- Scientific Assurance (5 sections, all implemented)
- Systematic Review (5-step workflow)
- Saved Papers with 4 analysis tabs
- Evidence bundle export/import with integrity checks
- Access control (1,750 lines, roles, audit, scoping, abuse, retention)
- Security safeguards (symlink check, path traversal, credential safety, backup access gate)
- Research Map (3 tabs, citation graph, collections)
- Settings, Plugins, Trash, Access Admin pages

### Needs UI/UX Redesign (Code exists, visual overhaul required)
- **All research pages** need redesign to match the approved Research Command Centre mockups
- Specific pages flagged: New Research (3.8), Research Facets (4.9), Saved Papers full paper view (15.11)
- The spec references screenshots from a prior conversation showing "old Research Facets vs new shell" — these screenshots were NOT provided to this session

### Missing (New implementation required)
- **10.7: Three-panel manuscript layout** (sources / editor / preview) — the Write page is currently a single-panel roadmap/outline tool
- **10.9: Full manuscript text generation** — the Write page explicitly disclaims this capability ("does not write manuscript text")

### Needs Verification
- **11.2: Audiobook generation pipeline** — Audiobook is listed as a deliverable type but the actual TTS/audio generation workflow needs verification of completeness

---

## Critical Overclaim Prevention

The spec explicitly warns against overclaiming. Here are the key distinctions:

1. **Write page**: Produces outlines and roadmaps, NOT manuscript text. This is clearly stated in the UI itself.
2. **NeuroSync**: The engine exists and is integrated, but its integration is primarily on the New Research page (via `use_causal` toggle), Saved Papers (causal analysis tab), Evidence Lab (claim assessment), and Scientific Assurance (benchmark metrics). It is NOT a standalone user-facing feature with its own page.
3. **Citation expansion**: Runs internally. NOT exposed as a user-facing toggle (per spec constraint).
4. **Audiobook**: Listed as a deliverable format option. The roadmap/outline can target audiobook format, but whether a full audio file is generated from the outline requires pipeline verification.
5. **Research Map**: Has a Streamlit component (`research_map/streamlit_component.py`) and three tabs. The actual graph rendering and interaction model inside the component was not fully audited in this pass.

---

## Next Steps (Phase 1 onwards)

1. **Create a new feature branch** from `main` (since PR #265 was merged)
2. **Request screenshots** of the approved Research Command Centre design from the user
3. **Begin Phase 1** (Unified shell and lifecycle) — navigation is largely done; focus on any Command Centre visual changes
4. **Phase 2** (Research pages redesign) — the most significant new work
5. **Phase 4** (Manuscript workspace) — implement three-panel layout
6. **Phase 7** (Regression testing across Python 3.11, 3.12, 3.13)
7. **Phase 8** (GitHub Actions verification)
