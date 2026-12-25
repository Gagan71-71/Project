# Test refactor log

The per-task workflow is in `AGENTS.md`. Add new entries at the top of "Done".

## In progress

Nothing.

## Next

Follow the module order in `TEST_AUDIT.md`, starting with whatever the current task touches. Known open items:

- Private calls remain in `tests/test_providers.py`, `tests/test_engine_model_cache_wiring.py` and `tests/causal_evidence/`.
- The dead-code list in `TEST_AUDIT.md` comes from name searches only. Confirm each item before removing it.
- The CI dependency audit ignores `pillow` CVE-2026-137940. Once Pillow 13.1.0 is on PyPI, require it, remove both `--ignore-vuln` flags and `tests/test_pillow_audit_exception.py`.

## Done

| Date | What | Verification |
|---|---|---|
| 2026-12-25 | Saved papers: Evidence integrity, Dataset provenance and Study appraisal tabs, receipts and per-tab entries in Review history, history kept on unsave, bookmark, developer log with local AI second opinions; Research Quality Check page removed (user request); Quality & integrity tab stays removed as in PR #360 | New `test_paper_record_tabs.py`. Contract change requested by the user: the two page tests in `test_streamlit_navigation.py` became one test that the page cannot be opened; page lists and tab lists updated in six other test files. Full suite excluding e2e before and after: only the 3 root-user failures in `test_autonomous_cycle.py`. Ollama judges tested with stubs only; browser tests not run |
| 2026-12-25 | Analyse full paper also reads figures: each is sent to Claude as a picture with its caption and mentions; estimates are kept apart from printed values (user request) | Three tests added to `test_paper_checks_and_analysis.py`; no existing assertion changed. Claude Code image input checked against a local stand-in server; real Claude not tried |
| 2026-12-25 | Quality & integrity tab removed from Saved Papers; Resolve asks one question with its choices inline (user request) | One AppTest added to `test_paper_checks_and_analysis.py`; no existing assertion changed |
| 2026-12-25 | The ⋯ menu also covers unfinished drafts, with restore from Trash; rebuilds the remaining part of PR #344 (user request) | New `test_draft_row_menu.py`; full local suite |
| 2026-12-24 | Back also keeps uploaded files, the open tab, edited pre-filled fields and an unsubmitted review protocol (user request); kept values are dropped when another user signs in on the tab; fixed a NameError on saving a protocol | New tests in `test_back_navigation.py`; no existing test changed; full local suite; tabs and upload checked in Chromium |
| 2026-12-24 | Paper checks with Resolve, review history with drafts, Analyse full paper; search keeps flagged and not-checked papers and drops only unverifiable ones (user request) | New `test_paper_checks_and_analysis.py`; no existing test changed. Full local suite excluding e2e and autonomy tests: 5841 passed, 19 skipped. Checked in Chromium with a stand-in model; real Claude and Crossref not tried |
| 2026-12-24 | A finished search reopens with its saved results after a refresh or restart, has a Re-run button, and opens from Recent research when it is not in the active project (user request) | New `test_app_saved_research.py`; 5 of its 6 tests fail without the change. No existing assertion changed. Full local suite before and after |
| 2026-12-24 | Back button at the top of every page (user request); typed text and paper ticks on evidence pages survive leaving the page | New `test_back_navigation.py`; the text-retention test fails with the keep step removed; full local suite before and after |
| 2026-12-24 | Licences looked up before the verdict shows; paywall panel, Full text only filter, arXiv PDF collection (user request) | New `test_licence_lookup.py`; two cases in `test_reuse_verdict.py` changed with the contract (arXiv default licence is now "Ask first", licence read from the abstract page). Live arXiv and Crossref run; OpenAlex not reachable. Full suite: only the 3 root-user failures |
| 2026-12-24 | Plan & Write is one view per deliverable (dropdown, brief, outline with drafts, Generate with the local model); deliverable controls removed from Saved Papers and search results (user request) | New `test_deliverable_workspace.py`. Contract changes requested by the user, assertions updated in `test_workspace_search_within.py`, `test_workspace_layout.py`, `test_ui_provider_status_and_role.py`; view label Write in the browser tests (not run). The gatekeeper-save source check in `test_causal_ingestion.py` now clicks the bookmark and checks the stored fields. Full local suite before and after: see the pull request. Generate tested with a stub, not a real Ollama |
| 2026-12-24 | Reuse verdict from recorded licences on results, Saved Papers and Find & collect; arXiv licence lookup; title search no longer takes a differently titled hit (user request) | New `test_reuse_verdict.py`; full local suite: only the 3 root-user failures in `test_autonomous_cycle.py`; no existing test changed |
| 2026-12-23 | Added test-planner and test-writer agents, `scripts/plan_tests.py` (local Ollama advice) and the "Latest behaviour wins" rule (user request) | New `test_plan_tests.py` with a stub model; not run against a real Ollama |
| 2026-12-23 | ⋯ menus on Recent chats and Recent research (research can go to Trash and back); Save bookmark is now a toggle | New `test_recent_row_menus.py` and an unsave test. Contract change requested by the user: the saved bookmark is no longer disabled. Full local suite before and after: only the 3 root-user failures in `test_autonomous_cycle.py` |
| 2026-12-23 | Causal terms box and offline causal ordering; NeuroSync defaults to Haiku | New `test_causal_term_ranking.py`; full local suite |
| 2026-12-22 | Roadmap no longer crashes on saved items whose tags are null, a single string or contain non-strings | New regression test in `test_workspace_store_roadmap.py` fails before the fix; selected tests run before and after |
| 2026-12-22 | NeuroSync moved from the search run to its own button; the tests that expected it to run with the search now check the new contract | Full local suite before and after, see the pull request |
| 2026-12-22 | Manuscript right panel is a plain chat (general answers labelled, contradiction and data-skew tools); the IASR form left New Research and its interpretation rule moved into the chat prompts | New `test_manuscript_chat.py`; heading and IASR-form assertions updated to the requested UI; streamlit floor raised to 1.43 |
| 2026-12-22 | App always runs semantic ranking and reranking; search control checkboxes and exact-query baseline removed from the UI; "Basic search mode" note added | Full local suite with models disabled: same counts before and after (3 root-user failures in `test_autonomous_cycle.py`); updated `test_both_ranking_models_are_on_by_default_in_the_app` fails when the new defaults are broken |
| 2026-12-22 | Workspace results keep the engine's diversified order; facet records are ranked with articles; an old `SYCO_PUBLIC_EGRESS_PROXY` line in `.env` is renamed at app start | New tests `test_workspace_result_ranking.py`, `test_env_migration.py`; selected tests run before and after |
| 2026-12-22 | Added `scripts/select_tests.py` and the per-task workflow | Compared with per-test coverage of one full run: no missed test files across 220 source files |
| 2026-12-22 | PR #313: six test files moved toward behavior checks, two cache sidecar tests, `TEST_AUDIT.md` | Old and new tests compared on broken code for selected safeguards; one lost check restored before merge |
| 2026-12-22 | Save bookmark next to each paper (results, Worth looking, Source Tools, collections, research map); "Save to deliverable" kept | New `test_app_save_bookmark.py`; full local suite before and after with model downloads unavailable |
| 2026-12-23 | LightGBM removed (user request); paper-tree adjudicator added | New `test_causal_adjudicator.py`, one app test for the field choice. Removed the two tests of the removed tree model and gate; reranker tests follow the rename. The unread-source test now uses a wording/number conflict (old and new both fail with the withholding guard removed). The rule-conflict test now expects a log entry, not a veto. Full local suite: only the 3 container and 1 OCR failures seen before |
| 2026-12-23 | Strict mode and unconfirmed warning; age-limit crash fixed | Three new tests in `test_causal_adjudicator.py`; no existing assertion changed. Scored on synthetic v1-v6 (not blind) |
| 2026-12-23 | Strict mode made default; negation, linking and safeguard gaps fixed | Contract change requested by the user: reading-logic tests in `test_structured_evidence.py` now pass `strict=False` with the same assertions; one collection test also asserts the strict result; one ranking fixture now states its safeguards. New tests in `test_causal_adjudicator.py` |
| 2026-12-23 | Full-text linked passages for NeuroSync and project chat | New `test_deep_reading.py` (offline, stub provider); no existing test changed. Full local suite: only the 3 container and 1 OCR failures |
