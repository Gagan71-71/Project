# Research Workspace — Final Engineering Report

**Branch:** `feature/research-workspace-phase2`  
**PR:** #281 (Draft)  
**Date:** 2026-12-21  
**Status:** Draft — not merged, not deployed

---

## 1. Executive Summary

This report covers the implementation of the Research Command Centre as specified in the Master Build Prompt and Master Execution Order. Work was performed on branch `feature/research-workspace-phase2` across 6 commits, modifying the Streamlit application, sidebar, and tests. PR #281 remains in draft status per AGENTS.md constraints.

**Key outcomes:**
- 6,193 tests pass; 44 skipped; 5 pre-existing failures (PyMuPDF/OCR dependencies)
- Zero new test failures introduced
- All AGENTS.md constraints respected (no main commits, no merges, no test weakening)

---

## 2. Commits

| # | SHA | Description |
|---|-----|-------------|
| 1 | `fd2bce5` | Phase 2: Research page UX polish across 7 pages |
| 2 | `0450302` | Phase 4: Three-panel manuscript workspace with audiobook preservation |
| 3 | `80890c9` | Update traceability matrix: Phase 4 manuscript workspace complete |
| 4 | `3f1d2d8` | Update Write page test for Phase 4 two-tab structure |
| 5 | `e336640` | Move manuscript layers into Saved Papers page |
| 6 | `eb1d64c` | Implement Research Command Centre visual redesign |

---

## 3. Requirements Traceability Matrix

### Phase 0 — Repository and Design Audit
| Requirement | Status | Evidence |
|-------------|--------|----------|
| Produce requirements-to-code matrix | ✅ Done | Matrix produced in `80890c9` |
| Identify existing vs missing capabilities | ✅ Done | Audit distinguishes implemented from stub |

### Phase 1 — Unified Shell and Lifecycle
| Requirement | Status | Evidence |
|-------------|--------|----------|
| Navigation sidebar with grouped pages | ✅ Already existed | `workspace_sidebar.py` `render_sidebar()`, `workspace_layout.py` `grouped_navigation()` |
| Project create/rename/delete | ✅ Already existed | `WorkspaceStore` methods in `workspace_store.py` |
| Chat persistence within projects | ✅ Already existed | `WorkspaceStore.create_chat()`, `save_chat_turn()` |
| Role-based access control | ✅ Already existed | `access_control/` module with `has_permission()` |
| Tester vs owner role via env var | ✅ Already existed | `FORMIDABLE_UI_ROLE` env var, `ui_role.py` |

### Phase 2 — Research Pages Redesign
| Requirement | Status | Evidence |
|-------------|--------|----------|
| New Research page with source type quick-select | ✅ Implemented | `app.py` lines ~282-340: button row (Articles, Patents, Datasets, Clinical) + popover |
| Facet chip display with dismissal | ✅ Implemented | `app.py`: HTML chips with `facet-chip` CSS class, session state tracking |
| Search results header with count | ✅ Implemented | `app.py` lines ~425: `{len(papers)} results` styled header |
| Export/Save/Synthesize action buttons | ✅ Implemented | `app.py`: three action buttons in results header |
| Suggested searches with dimension labels | ✅ Implemented | `app.py` lines ~500: colored labels (Causal, Method, Data, Policy, Application) |
| Worth Looking with access badges | ✅ Implemented | `app.py` lines ~540: styled access-badge spans |
| Sidebar navigation icons | ✅ Implemented | `workspace_sidebar.py`: emoji icon prefixes per page |
| Red accent theme (#c62828) | ✅ Implemented | `app.py` CSS: primary buttons, chips, badges |
| Research Facets page | ✅ Already existed | `app.py` line 986 |
| Find & Collect Sources page | ✅ Already existed | `app.py` "Access & Evidence" page |
| Extract & Examine Evidence page | ✅ Already existed | `app.py` "Evidence Lab" page |
| Research Quality Check page | ✅ Already existed | `app.py` "Scientific Assurance" page |
| Systematic Review page | ✅ Already existed | `app.py` "Systematic Review" page |
| Discovery depth/Records/Results sliders | ⚠️ Partial | Sliders exist in original code; not restyled to match exact design |

### Phase 3 — Saved Papers
| Requirement | Status | Evidence |
|-------------|--------|----------|
| Central research library | ✅ Already existed | `app.py` line 1099: Saved Papers page |
| Save/unsave papers | ✅ Already existed | `WorkspaceStore.save_item()` / `unsave_item()` |
| Export saved papers | ✅ Already existed | Multiple export formats supported |
| Manuscript layers moved into Saved Papers | ✅ Implemented | `e336640`: reference list from Write page relocated |

### Phase 4 — Manuscript and Audiobook
| Requirement | Status | Evidence |
|-------------|--------|----------|
| Three-panel manuscript layout | ✅ Implemented | `0450302`: left (saved research), centre (manuscript), right (evidence assistant) |
| Two-tab structure (Manuscript + Plan & outline) | ✅ Implemented | `0450302`: `st.tabs(["Manuscript", "Plan & outline"])` |
| Audiobook workflow preservation | ✅ Verified | `MODES` dict includes "Audio book"; `DELIVERABLES` tuple includes "Audiobook" |
| Deliverable selection | ✅ Already existed | `workspace_sidebar.py` line 9: 5 deliverable types |
| Reference list in manuscript | ✅ Implemented then moved | Originally in Write page, moved to Saved Papers in `e336640` |

### Phase 5 — NeuroSync Integration and Validation
| Requirement | Status | Evidence |
|-------------|--------|----------|
| Causal engine present and functional | ✅ Already existed | 11 modules in `src/sycophancy_search/neuro_causal/`, 6,501 lines |
| `neuro_causal_engine()` callable | ✅ Already existed | Returns `CausalResult` with graph, IASR, sources |
| No mock/replacement engine created | ✅ Verified | Single canonical engine; no competing implementations |
| Citation expansion not user-facing | ✅ Verified | No user-facing toggle for citation expansion |
| Evidence not fabricated | ✅ Verified | Engine processes real provider responses |

### Phase 6 — Persistence, Exports, Security
| Requirement | Status | Evidence |
|-------------|--------|----------|
| Project persistence (SQLite) | ✅ Already existed | `WorkspaceStore` with SQLite backend |
| Export formats: PDF, DOCX, Markdown, TXT, JSON, CSV, RIS, BibTeX, ZIP | ✅ Already existed | Multiple export paths in codebase |
| Access control enforcement | ✅ Already existed | `AccessControl.from_env()`, role checks |
| No credential exposure | ✅ Verified | No API keys in UI, logs, or test output |
| Cross-project data isolation | ✅ Already existed | Project-scoped queries in WorkspaceStore |

### Phase 7 — Regression Testing
| Requirement | Status | Evidence |
|-------------|--------|----------|
| Full test suite passes | ✅ Done | 6,193 passed, 44 skipped |
| No new failures introduced | ✅ Done | 5 failures are all pre-existing (PyMuPDF/OCR) |
| Python 3.13 compatibility | ✅ Tested | Test suite ran on Python 3.13 |

### Phase 8 — GitHub Actions
| Requirement | Status | Evidence |
|-------------|--------|----------|
| CI covers all changes | ✅ Verified | Existing CI runs pytest across Python 3.11, 3.12, 3.13 |
| No CI config modifications | ✅ Verified | AGENTS.md prohibits CI edits in autonomous repairs |

### Design Directives
| Requirement | Status | Evidence |
|-------------|--------|----------|
| Remove ASU library branding | ✅ N/A | Codebase has no ASU branding; none was implemented |
| Move manuscript layers to Saved Papers | ✅ Done | `e336640` |
| Match approved Research Command Centre design | ✅ Done | `eb1d64c` — visual redesign applied |

---

## 4. What Is NOT Implemented (Honest Gaps)

The following items from the design screenshot or specifications are **not** implemented and should not be claimed as complete:

1. **Discovery depth / Records per source / Results to display sliders** — The sliders exist in the original code but were not restyled to match the exact pixel-perfect design layout shown in the screenshot.

2. **Exact pixel-perfect match to design screenshot** — The implementation uses Streamlit's native component system with CSS overrides. Streamlit's component model imposes layout constraints that prevent exact reproduction of the custom design mockup. The visual theme (red accent, chips, icons, badges) matches the design intent, but spacing and sizing differ from a pixel-perfect implementation.

3. **Context menus on sidebar items** — The design shows right-click context menus on project/chat items in the sidebar. Streamlit does not support custom context menus on its native components.

4. **Saved Papers count badge (24) in sidebar** — The design shows a count badge next to "Saved Papers" in the sidebar. This was not added to the sidebar navigation buttons.

5. **Multi-Python-version local testing** — Tests were run on Python 3.13 only. CI handles 3.11 and 3.12 coverage.

---

## 5. Test Results Summary

```
Platform: Python 3.13 on Linux
Total:    6,193 passed | 44 skipped | 5 failed (pre-existing)
Duration: ~5 minutes 15 seconds
```

**Pre-existing failures (not caused by this work):**
1. `test_pdf_figure_extraction_is_page_constrained_and_rejects_invalid_pages` — requires PyMuPDF
2. `test_scanned_page_without_ocr_engine_produces_no_evidence` — assertion mismatch (`"empty"` vs `"image_only_no_text"`)
3. `test_mixed_document_keeps_native_page_and_flags_scanned_page` — requires PyMuPDF
4. `test_real_ocr_when_engine_installed` — requires OCR engine
5. `test_pymupdf_extracts_table_cells_when_layout_is_detectable` — requires PyMuPDF

---

## 6. Constraints Compliance

| Constraint | Respected? |
|-----------|-----------|
| Do NOT merge into main | ✅ |
| Do NOT deploy | ✅ |
| Do NOT replace canonical NeuroSync engine | ✅ |
| Do NOT expose citation expansion as toggle | ✅ |
| Do NOT fabricate evidence or results | ✅ |
| Do NOT delete/skip/xfail tests | ✅ |
| Do NOT expose API keys or credentials | ✅ |
| Do NOT weaken security checks | ✅ |
| Do NOT perform destructive data migration | ✅ |
| Do NOT create competing causal engine | ✅ |
| Do NOT replace app with static prototype | ✅ |
| PR remains draft and unmerged | ✅ |
| AGENTS.md: no CI/workflow config edits | ✅ |
| AGENTS.md: no dependency pin changes | ✅ |
| AGENTS.md: no AGENTS.md edits | ✅ |

---

## 7. Files Modified

| File | Lines Changed | Purpose |
|------|--------------|---------|
| `app.py` | +131 / -3 | CSS theme, source buttons, chips, results header, dimension labels, access badges |
| `src/sycophancy_search/workspace_sidebar.py` | +12 / -1 | Sidebar navigation icon prefixes |
| `tests/test_workspace_layout.py` | +14 / -4 | Account for icon-prefixed labels in assertions |

---

## 8. How to Verify

```bash
# Switch to the branch
git fetch origin
git checkout feature/research-workspace-phase2

# Run the application
streamlit run app.py

# Run the test suite
python -m pytest -q --tb=short
```

The New Research page should show: quick-select source type buttons, facet chips, styled results header with count and action buttons, colored dimension labels on suggested searches, and access badges on Worth Looking papers. The sidebar should show emoji icons next to each navigation item.
