# Browser End-to-End QA — Research Workspace

Status: integrated on integration/release-candidate-2026-12-01, 2026-12-01.
Scope: the real Streamlit application driven by real Chromium and WebKit browser engines, offline, on Linux.
For executed results see TEST_EVIDENCE.md. Latest cross-engine run: https://github.com/Gagan71-71/Project/actions/runs/46747900942, with 26 passed on Chromium and 26 passed on WebKit. Research-map backup is a required passing scenario; no expected failures remain. This suite does not establish release readiness on its own (see §6).

## 1. Running it

```bash
python -m pip install -e ".[app,test,pdf,ocr,browser]" -r requirements.txt
python -m playwright install --with-deps chromium webkit

# One engine
SYCO_BROWSER_E2E=1 python -m pytest tests/e2e --e2e-browser chromium
# Both engines (each test runs once per engine)
SYCO_BROWSER_E2E=1 python -m pytest tests/e2e --e2e-browser chromium --e2e-browser webkit
# Use an already-installed browser binary instead of Playwright's download
SYCO_BROWSER_E2E=1 SYCO_E2E_CHROMIUM_EXECUTABLE=/usr/bin/google-chrome python -m pytest tests/e2e
```

Without `SYCO_BROWSER_E2E=1` the suite is collected and skipped, so `python -m pytest` stays fast and browser-free.

| Variable | Effect |
|---|---|
| `SYCO_E2E_BROWSERS` | Comma list of engines when `--e2e-browser` is not given (default `chromium`) |
| `SYCO_E2E_<ENGINE>_EXECUTABLE` | Launch a specific browser binary |
| `SYCO_E2E_TRACE=always` | Keep Playwright traces for passing tests (failures always keep them) |
| `SYCO_E2E_SCREENSHOTS=always` | Keep a final full-page screenshot per test (failures always capture) |
| `SYCO_E2E_TIMEOUT_MS` | Default action/assertion timeout (30 000 locally, 45 000 in CI) |
| `SYCO_E2E_ARTIFACTS` | Artefact root (default `test-results/e2e`) |

## 2. Harness design (`tests/e2e/conftest.py`, `tests/e2e/e2e_support.py`)

* **Real process, isolated data.** Each test starts `streamlit run app.py` as a separate process in its own temporary working directory, so the workspace (`data/workspace`), research maps, PDF and extraction caches are all private to that test. `StreamlitServer.stop()` is a graceful SIGTERM; `kill()` is SIGKILL (crash simulation); every start uses a new port.
* **Offline by construction.** Model variables are set to empty strings, so `app.py`'s `load_dotenv` cannot fill them from a developer `.env`; `DISABLE_EMBEDDINGS=1`. No test triggers provider search, access resolution or model features. One test asserts that an empty search submits no provider requests.
* **Deterministic fixtures.** PDFs are generated with ReportLab `invariant=1`. The large fixture uses a seeded PRNG, so its bytes and every asserted SHA-256 are identical across runs and machines.
* **Outcome assertions.** Tests assert persisted state on disk (project JSON, stored PDF bytes and hashes, chat records, research-map files), downloaded file contents, and specific success or error messages. Button visibility alone never counts as success.
* **Diagnostics.** Each test records console messages, uncaught page errors, failed requests, HTTP ≥ 400 responses and step timings in `diagnostics.json`. Uncaught page errors, console errors and HTTP 5xx **fail the test**. Only the tests that deliberately kill a server with a page open allow Streamlit's disconnect messages, by exact pattern. On failure: full-page screenshots of every open page, `trace.zip` and the Streamlit server log. `environment.json` records the engine, browser version and executable, Playwright, Streamlit, Python, platform and OS release, plus GitHub runner image identifiers when in CI.

### Synchronising with Streamlit

`wait_idle()` waits on `stApp`'s `data-test-script-state` (not `running`), `data-test-connection-state` (`CONNECTED`) and the absence of `data-stale="true"` elements. The idle state must hold over consecutive checks, because a rerun triggered by the preceding action starts asynchronously. The status widget's text is **not** used: in Streamlit 1.67 it shows only "Stop", which made the first harness version's wait a no-op and caused intermittent CI failures (see `TEST_EVIDENCE.md`). `expand()`, `upload()` and `alert()` also wait until exactly one matching element remains, because a rerun can briefly leave a stale copy, and `alert()` reopens a collapsed expander that hides its message.

## 3. Coverage

| Area | Test (tests/e2e/…) | What is verified |
|---|---|---|
| Startup and all 8 sections | `test_e2e_sections.py::test_startup_and_navigation_across_all_eight_sections` | Server health, first render; for each section the sidebar's *active* (primary) button changes and no `stException` renders; reload returns to the default section |
| New Research | `…::test_new_research_rejects_an_empty_query_without_calling_providers` | Empty query gives a warning; no results; no provider traffic |
| Projects | `…::test_projects_create_validate_reject_duplicates_and_export_empty_project` | Empty name rejected with nothing written; creation persisted; case-insensitive duplicate rejected; empty project export has no artefacts; sidebar picker value |
| Access & Evidence | `…::test_access_and_evidence_multi_document_analysis_persists_documents` | Two PDFs analysed; metrics; downloaded report hashes equal the input files; both PDFs stored with matching on-disk SHA-256; report artefact persisted |
| Evidence Lab | `…::test_evidence_lab_claim_assessment_abstains_without_a_model`, `…rejects_malformed_evidence_json` | Without a model: `insufficient_evidence`, abstained, candidate-retrieval mode; download and save persisted; malformed JSON gives specific errors |
| Systematic Review | `…::test_systematic_review_deduplication_and_prisma_reconciliation` | DOI-URL duplicate removed (3 to 2); consistent PRISMA flow reconciles; inconsistent flow errors; artefacts persisted |
| Chats | `…::test_chats_create_and_persist_notes_across_restart` | Unlinked and project-linked chats; explicit "not linked" and model-unavailable system notes; messages and project links persist across a process restart |
| Research Map | `…::test_research_map_create_edit_export_and_persist_inside_workspace` | Map created from a saved paper; node added (1 to 2 nodes, 1 link); JSON export; files stored under the app's working directory, **not** the repository; survives restart |
| Settings | `…::test_settings_reports_offline_model_status_and_produces_a_valid_backup` | Model "Not configured"; backup ZIP passes CRC and contains the project; restore disabled without a file |
| Upload, extraction, evidence, restart | `test_e2e_documents_persistence.py::test_pdf_upload_extraction_evidence_persistence_and_graceful_restart` | 2-page PDF extracted; text download; stored hash, page-level evidence chunks; no temp-file leak; workspace byte-identical across graceful restart; recovered export identical |
| Duplicate action | `…::test_repeated_save_does_not_duplicate_the_document` | Second save gives an info message; one artefact, one stored PDF |
| Crash after save | `…::test_sigkill_after_save_recovers_a_consistent_workspace` | SIGKILL then restart: all JSON parses, document hash matches, no orphan temp files, export intact |
| Crash during save | `…::test_sigkill_during_save_never_leaves_corrupt_records` | SIGKILL immediately after clicking Save: 0 or 1 complete documents, never partial; app usable |
| Interrupted operation | `…::test_interrupted_extraction_does_not_persist_partial_state` | Navigating away mid-extraction (150 pages) persists nothing; app recovers and re-extraction completes |
| Invalid uploads | `…::test_invalid_pdf_uploads_fail_clearly_and_persist_nothing` (×2), `…disallowed_file_type…` | Non-PDF bytes and a truncated PDF give "Extraction failed" with no save control and no writes; `.txt` rejected by the uploader |
| Large file / limits | `…::test_large_pdf_within_configured_limit_round_trips`, `…upload_above_configured_limit_is_refused` | ~13 MB, 301-page PDF extracted, stored and hash-verified; with `server.maxUploadSize=1` a 3.9 MB file is refused before reaching the app |
| Missing document | `…::test_missing_stored_document_does_not_break_projects_or_backup` | Stored PDF deleted out of band: project export, Settings backup (valid ZIP without the PDF) and Research Map render without exceptions |
| Backup → separate workspace | `test_e2e_backup_restore.py::test_backup_restores_into_a_separate_workspace_with_identical_hashes` | Every archive member's SHA-256 equals the live file; restore into a second, independent server reports the full file count; restored workspace is per-file hash-identical; PDF hash and chat recovered; survives restart |
| Restore modes | `…::test_restore_skips_existing_files_unless_overwrite_is_selected` | Without overwrite all files are skipped and local edits kept; with overwrite the backup's bytes are restored |
| Corrupted / malicious backups | `…::test_corrupted_or_malicious_backups_are_rejected_without_any_write` | CRC-corrupted, truncated, non-ZIP, `../` traversal and unsupported-root archives: an error each time, workspace hash snapshot unchanged, nothing written outside |
| Known defect | `…::test_workspace_backup_includes_research_maps` (strict xfail) | Documents QA-D7; turns into a failure when fixed so the marker is removed |

`tests/test_browser_workflow.py` (the previous single Chromium scenario) was removed. Every step it performed is covered above, now per engine and with diagnostics.

## 4. CI (`.github/workflows/browser-e2e.yml`)

* Two **separate jobs**, `Browser E2E (chromium)` and `Browser E2E (webkit)`, on `ubuntu-24.04` with Python 3.12, `fail-fast: false`, and `contents: read` permission only.
* Each job installs only its own engine (`playwright install --with-deps <engine>`), saves the Playwright version and install log, runs the suite with traces and screenshots always kept, writes the environment and JUnit totals to the job summary, and uploads `test-results/e2e/<engine>/` as artefact `browser-e2e-<engine>` (14-day retention).
* Triggers: pushes to `main` and `automation/**`, PRs into `main`, `automation/**` and `engineering/**`, and manual dispatch.
* The Python 3.11/3.12/3.13 regression workflow no longer runs browser E2E (it skips the suite) and now also runs for PRs into `automation/**`.

## 5. Defects found and status

| ID | Defect | Status |
|---|---|---|
| QA-D1 | Evidence Lab "Assess claim" failed outright without model credentials, contrary to FR-07 (abstain when no verifier) | Fixed: falls back to candidate-retrieval abstention |
| QA-D2 | Duplicate project names allowed; sidebar and project pickers key by name, so one project became unselectable | Fixed in UI: case-insensitive duplicate rejected. Store-level enforcement is open for integration |
| QA-D3 | Re-saving the same PDF created a second source-document record | Fixed: the existing record is reused and an info message shown |
| QA-D4 | A damaged PDF that "extracts" to 0 pages was reported as a successful extraction and could be saved | Fixed: reported as "Extraction failed: … no readable PDF pages" |
| QA-D5 | Every New Research / Evidence Lab extraction left a copy of the uploaded PDF in the system temp directory | Fixed: temp file removed after extraction |
| QA-D6 | Research maps and the extraction cache were written beside `app.py` (install directory), not beside the workspace; tests and multiple workspaces shared them | Fixed: stored under the working directory's `data/` |
| QA-D7 | Research maps were outside the workspace backup root | Fixed and verified: maps are stored under data/workspace/research_maps, legacy maps migrate without overwrite, secure restore allows the dedicated root, and both unit and browser backup tests pass |
| QA-O1 | Leaving a section discards that section's uploaded file (Streamlit removes state for widgets that are not rendered) | Observation; documented in the interrupted-operation test |
| QA-O2 | The reason an over-limit upload was refused is shown only as a hover tooltip | Observation (Streamlit behaviour) |

## 6. Not executed, and why

| Item | Reason |
|---|---|
| WebKit locally | The sandbox's egress proxy blocks `cdn.playwright.dev` (HTTP 403), so no WebKit build could be installed. WebKit evidence comes only from the GitHub Actions WebKit job |
| Playwright-managed Chromium locally | Same block. Local runs used the preinstalled Chrome for Testing 158.0.8127.88 via `SYCO_E2E_CHROMIUM_EXECUTABLE` with Playwright 1.65.2. CI uses Playwright's own Chromium build |
| Firefox | Not requested; the harness accepts `--e2e-browser firefox`, but no CI job runs it |
| Native macOS and Windows | No macOS or Windows runners or machines were used. Ubuntu results do not establish native behaviour (file dialogs, path semantics, launcher scripts, Safari as opposed to Playwright WebKit) |
| Provider search, access resolution, model features (IASR/PRI, chat replies, scientific extraction, figure analysis, synthesis) | Require live network services or credentials; deliberately excluded to keep CI deterministic and offline |
| OCR of scanned pages | Tesseract is not installed in the E2E jobs; OCR paths are not exercised |
| Uploads near the 200 MB default limit | The configured-limit behaviour is tested with a 1 MB limit; files approaching 200 MB were not generated |
| Concurrent multi-user sessions | Not covered; each test drives one browser context |


## Additional provenance bundle UI coverage

- The E2E suite exports a bundle from a real saved PDF through the Projects UI, validates the downloaded bundle digest and document SHA-256 values, imports it through the UI, and checks the persisted project artefact.
- Bundle round-trip coverage complements the unit-level tamper, schema, duplicate-ID, score-status and provenance checks.


## Final integrated verification — 2026-12-01

- Release-candidate head: a08f5fd5c710770a90f4bc2b9ac401efd87aabf4.
- Browser E2E run 46747900942: Chromium 26 passed; WebKit 26 passed.
- The suite requires research-map backup, verifies migration from the legacy data/research_maps location, tests evidence-bundle export/import and loading imported records into Evidence Lab, and has no xfailed tests.
- Browser evidence remains Linux-only, offline and based on deterministic synthetic PDFs. It is not native Safari/macOS/Windows or live-service evidence.
