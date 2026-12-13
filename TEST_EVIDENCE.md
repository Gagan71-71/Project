# Test Evidence — Independent Audit

**Audit date:** 2026-11-28

## Reproduced
- Release archive integrity: `unzip -t` passed.
- Original release SHA-256: `d025b0c9cdc54d34c057f762393ae256eeaf05e5ffa04a6f5d6799a472fd8964`.
- Original baseline suite before remediation: 339 passed in 27.34s.
- Post-remediation full suite: 343 passed in 27.51s.
- Python AST parsing: 47 source/entrypoint files parsed without errors.
- `compileall`: passed for app, API, MCP, source, tests and scripts.
- macOS shell syntax: passed for launch and daily-monitor install/uninstall scripts.
- API traversal regression: malicious project ID rejected with HTTP 400; outside JSON file remained unchanged.
- Store traversal regression: invalid project/chat identifiers rejected; outside file remained unchanged.
- Release packaging regression: private reviewer unblinding key absent from distributable project.

## Not run / not established
- Streamlit install: failed because package-index DNS resolution failed (`Temporary failure in name resolution`).
- Streamlit interactive runtime and browser E2E: not run.
- Native macOS/Windows execution: not run.
- Live provider, DOI and publisher network tests: not run.
- Live model endpoint calls: not run; no credentials supplied.
- Independent expert scientific validation: not run.
- `pip check` in shared audit environment reports an unrelated preinstalled `moviepy 2.2.1` vs `Pillow 12.3.0` conflict; Pillow is not pinned by this project's core dependency set.

Synthetic and directional benchmark results inherited from the release report are described there with their limitations. They are not treated as independent scientific certification by this audit.

## Source handoff integrity remediation (2026-11-28)

- Runtime: Python 3.13.7. No dependency installation was attempted.
- Full suite attempt: `python3 -m pytest -q` could not start because this environment has no `pytest` module. The complete pytest suite is **not verified in this handoff**.
- Targeted checks: 11 functions from `tests/test_autonomous_cycle.py` and `tests/test_release_packaging.py` were invoked directly with a standard-library harness; all 11 passed. This is targeted execution, not a pytest suite run.
- Python syntax: 126 non-generated Python source, test and utility files parsed with `ast.parse`; no parse errors.
- Package wiring: all 48 `sycophancy_search` package modules were represented in the static module map; no unresolved internal imports were found.
- Configuration: `pyproject.toml` parsed as TOML; test extra and Python minimum checked.
- macOS launchers: `bash -n` passed for `RUN_RESEARCH_WORKSPACE.command` and `CONTROL_CENTER.command`; both have executable mode. Windows batch file was inspected but not run on Windows.
- Secret handling: workspace-copy exclusion and allowlisted child environment checks passed; no credential-like literals matched the targeted source scan. `.env.example` is not ignored; local env/secrets, build/egg-info, logs and output artifacts are ignored; tests and intentional research fixtures are not blanket-ignored.
- Static checks do not establish application installation or launch. Streamlit and multiple runtime dependencies are unavailable in this environment. Native OS launch, browser E2E, network-backed provider tests and live model tests remain not run.
- Staged whitespace check: `git diff --cached --check` reported trailing whitespace in imported CSV rows and historical Markdown hard-break lines, plus an extra blank line at EOF in an existing test file. These pre-existing handoff artifacts were retained without normalization to preserve the imported datasets and reports.
- Scope is source handoff/integrity remediation only; project-level scientific, hosted-security, native-platform and live-service validation remains open.

## Phase 1.4 additional evidence
- Full suite after Phase 1.4 implementation, UI/monitor integration and additional access-state tests: 357 passed.
- New access/evidence/currency tests cover DOI parsing, provider response contracts, OA location semantics, multi-document page provenance, no automatic contradiction inference, Crossref correction signal handling, and separate discovery/access/methodology states.
- Model synthesis test confirms unknown evidence IDs and altered quotations are rejected.
- App integration tests verify Access & Evidence page wiring and bounded scheduled DOI checks.
- Live provider attempts to OpenAlex, Crossref and Europe PMC failed at DNS resolution in this environment; mocked provider tests passed.
- Streamlit remains unavailable in this environment; app source compiles, but interactive browser operation has not been executed.

## Phase 1.4.2 regression evidence (2026-11-28)
- Baseline Phase 1.4.1 full suite reproduced: 360 passed in 29.55s.
- Added regression coverage for page-text retention and project persistence of source PDF, page-level extraction, evidence chunks and multi-document evidence report.
- Focused access/evidence/currency suite: 14 passed.
- Full post-change regression suite: 362 passed in 29.36s.
- `python -m compileall -q app.py api_server.py mcp_server.py src scripts tests`: passed.
- These are software regression results. They do not establish live provider behavior, semantic recall, scientific correctness, browser behavior, native OS compatibility or hosted security.

## Issue #4 backlog execution (2026-11-29; local macOS execution)

- Starting state: branch `engineering/codex-backlog-handoff`, clean at `6bea6cb`; Python 3.14.6 environment. Baseline before this work: `DISABLE_EMBEDDINGS=1 python -m pytest -q` produced 366 passed, 1 skipped and 4 failed (2 loopback socket sandbox denials; 2 PyMuPDF tests because `fitz` was unavailable).
- Final full suite: `DISABLE_EMBEDDINGS=1 python -m pytest -q -rs` — **391 passed, 1 skipped, 4 failed**. The two API tests fail to bind loopback under the sandbox; rerun outside the sandbox: **2 passed**. The other two fail because PyMuPDF (`fitz`) is absent: table extraction returned no tables and figure extraction raises its documented missing-dependency error. No dependency was installed. A suite run excluding those four tests reported **391 passed, 1 skipped, 4 deselected**; together with the separate API run this means 393 passed across available tests, 1 skipped, and 2 still unavailable.
- `python -m compileall -q app.py api_server.py mcp_server.py src scripts tests`: passed. `git diff --check`: passed.
- `tests/test_streamlit_navigation.py`: AppTest exercised all eight sections in a temporary copied app with no `.env`; **1 passed**. This is Streamlit UI integration, not browser E2E. Browser smoke was attempted and skipped because the managed Chromium executable is missing.
- Real-data integrity check read (without writing) 57 Engine, 50 Consensus, 133 Scopus records and 131 blind-review rows. The review file has 131 `unreviewed` rows and zero labels, so Engine-vs-review relevance metrics correctly report `unavailable_no_validated_labels`; all 57 returned records remain unjudged. Consensus/Scopus contain historical prior screening labels, but not independent expert adjudication; their existing self-ranking figures are circular and are not reported as validation scores.
- Synthetic validation covers mixed public/private DNS answers, loopback/private IPv4 and IPv6, unsafe redirect rejection, absent-proxy fail-closed behavior, secret query redaction, missing/conflicting/fractional benchmark labels, DOI vs DOI-URL duplicate normalization, unjudged-result metric handling, stable IASR evidence IDs, model quote/ID validation, insufficient-evidence abstention, mention-only/unaddressed classification, PRI unsupported novelty rejection, `.env.example` copy retention, and active autonomous-report self-copy exclusion.
- Live provider/model checks were not run; network credentials were not used. PyMuPDF table/figure validation remains unavailable. Docker and Podman are absent, so autonomous agent execution and containerized tests are intentionally blocked; no host fallback was used. Expert labels, external proxy policy verification, live-model adversarial evaluation, full browser E2E and native Windows execution remain open.

## PR #5 GitHub Actions regression — 2026-11-30

- Workflow run: [46472577069](https://github.com/Gagan71-71/Project/actions/runs/46472577069), head commit `3d9ab792e245312ad998483b84a4fcf94f7ffd1b`.
- Python 3.11: **397 passed** (23.80s); Python 3.12: **397 passed** (30.83s); Python 3.13: **397 passed** (24.17s).
- Each matrix job completed the full `python -m pytest -q --junitxml=test-results/junit.xml` suite, `compileall`, and wheel build successfully.
- CI installed the project extras including PDF/OCR/browser dependencies, Playwright Chromium and Tesseract before running the suite.
- The workflow proves deterministic automated regression and package/build checks on the three configured Python versions. It does **not** prove native macOS/Windows operation, real publisher/provider network reliability, egress proxy enforcement/connection pinning, hosted tenant isolation, independent scientific relevance, expert adjudication, or live model quality.
- The log includes a PyMuPDF `fitz` deprecation warning and GitHub Actions Node 20 deprecation warnings; no test failures were reported.

## PR #5 local engineering continuation — 2026-11-30

- Starting point was fast-forwarded to the actual open PR #5 head `676069c2d07fe870c2937cbab8ca77b92a827fd4`; no existing commits were reset or rewritten.
- Focused evidence and model-orchestration regressions: **33 passed, 1 deselected**. Coverage includes duplicate evidence IDs, duplicate IASR/PRI paper IDs, source page provenance ambiguity, empty passages, zero candidate limit and invalid limits.
- Persistence and concurrency regressions: **16 passed**. New restore tests corrupt a later ZIP member and verify that no earlier member was written; duplicate paths and backslash paths are rejected before writing.
- Streamlit navigation, browser smoke, workspace persistence and concurrency: **15 passed, 1 skipped**. The navigation test uses Streamlit AppTest across all eight sections. Browser smoke skipped because Playwright-managed Chromium is not installed locally.
- Full deterministic local suite excluding two loopback API tests (sandbox socket restriction) and two PyMuPDF-dependent extraction tests: `DISABLE_EMBEDDINGS=1 python -m pytest -q -rs -k 'not test_api_health_and_bearer_auth and not test_api_rejects_project_path_traversal and not test_pymupdf_extracts_table_cells_when_layout_is_detectable and not test_pdf_figure_extraction_is_page_constrained_and_rejects_invalid_pages'` — **400 passed, 1 skipped, 4 deselected**. The two API tests were run separately outside the socket sandbox: **2 passed**. Thus 402 locally executable test cases passed; the two fitz-dependent cases remain unexecuted in this environment.
- `python -m compileall -q app.py api_server.py mcp_server.py src scripts tests`: passed. `git diff --check`: passed.
- `python -m pip wheel --no-deps --no-build-isolation --wheel-dir /private/tmp/research-workspace-wheel .`: wheel build passed. The default isolated build was also attempted but could not download build dependencies because `pypi.org` DNS is unavailable; the offline wheel build used installed setuptools 83.0.0.
- GitHub Actions on the prior PR head passed all three supported CI Python versions. The current continuation commit results are recorded below.
- Synthetic performance/scale scripts passed: `tests/stress_test_100x100.py` scored 10,000 generated records over 100 corpora with zero failures; `tests/stress_test_100_topics.py` passed all 100 synthetic topic anchors. These measure deterministic ranking behavior only, not real-world retrieval recall or semantic generalization.
- No live providers/models, proxy-policy checks, container runtime, browser E2E, OCR accuracy benchmark, expert adjudication or native Windows validation was performed.

## PR #5 follow-up GitHub Actions — 2026-11-30

- Workflow run: [46479021180](https://github.com/Gagan71-71/Project/actions/runs/46479021180), head commit `02ce38c99454cf836000613590e75d5859318f21`.
- Python 3.11: **405 passed** (27.01s); Python 3.12: **405 passed** (22.76s); Python 3.13: **405 passed** (24.23s).
- All three CI jobs completed the full pytest suite, `compileall`, and distributable wheel build. CI installed optional PDF/OCR/browser dependencies, managed Chromium and Tesseract, so the PyMuPDF-dependent cases and browser smoke were executed in CI.
- The only annotations were GitHub Actions Node.js 20 deprecation warnings; no test, compile or wheel failures were reported.
- These results validate deterministic software regression on the configured Ubuntu/Python matrix. They do not close external scientific, live-provider/model, network-egress, container-runtime, native macOS/Windows, or hosted-tenancy validation gaps.

## PR #5 independent pre-merge audit reproduction — 2026-11-30

- Audited source head `45c9df2` and the complete PR change set/commit history. The previously cited 405-test matrix run is for an earlier commit and does not validate these audit changes.
- New focused model/evidence and backup/concurrency regression run: **55 passed, 1 failed**. The only failure is an existing PDF figure test that requires optional PyMuPDF (`fitz`), absent in this local environment; the added audit regression cases passed.
- Full local pytest attempt: `DISABLE_EMBEDDINGS=1 python -m pytest -q -rs` — **406 passed, 1 skipped, 4 failed**. The two API failures are loopback bind `PermissionError` from the sandbox. The two PDF extraction failures require missing optional PyMuPDF. Rerunning the API tests outside the sandbox: `DISABLE_EMBEDDINGS=1 python -m pytest -q tests/test_api_server.py` — **2 passed**. The browser runtime smoke test skipped because Playwright-managed Chromium is absent. Thus 408 test cases passed locally across those runs; the two PyMuPDF cases remain unavailable locally.
- Suite excluding the two sandbox-blocked API tests and two unavailable PyMuPDF tests: **406 passed, 1 skipped, 4 deselected**.
- `python -m compileall -q app.py api_server.py mcp_server.py src scripts tests`: passed. `git diff --check`: passed. Offline/no-isolation package wheel build: passed (`sycophancy_ai_research_search-2.6.5.dev4-py3-none-any.whl`).
- These local outcomes do not establish the complete suite on this machine. The audited commit's GitHub Actions matrix, which installs PDF/browser extras, is pending and must be inspected before the review is complete. Live services, expert scientific validation, native platforms, and real browser interaction remain unverified.

### Audited head CI — 2026-11-30

- GitHub Actions run [46482188482](https://github.com/Gagan71-71/Project/actions/runs/46482188482), audited branch head `3537e1795b3f7d3d2624e26bf9ee7f1b67086132` (all three jobs checked against this SHA).
- Python 3.11: **411 passed, 1 warning** (27.52s); Python 3.12: **411 passed, 1 warning** (29.00s); Python 3.13: **411 passed, 1 warning** (23.48s).
- All jobs succeeded. Each ran the full pytest suite, `compileall`, and distributable wheel build. CI installed the optional PyMuPDF, browser, OCR dependencies and Playwright Chromium; CI test logs show no browser smoke skip and the full 411 tests include both local PyMuPDF-blocked tests.
- The test warning is PyMuPDF's deprecated `fitz` import API. GitHub Actions also reported Node.js 20 deprecation notices for the workflow actions; neither affected job conclusions.
- This confirms deterministic CI coverage on Ubuntu/Python 3.11–3.13 for the audited head. It does not establish native macOS/Windows behavior, live provider/model security, enforced egress policy, runtime container isolation or scientific validity.

### Final branch head documentation-only CI — 2026-11-30

- After recording the audited implementation results, documentation commit `0b189ba73d1c6831996b609476accaf58b9770dd` was pushed. Its CI run [46482853570](https://github.com/Gagan71-71/Project/actions/runs/46482853570) also passed all three matrix jobs: Python 3.11 **411 passed, 1 warning** (26.98s), Python 3.12 **411 passed, 1 warning** (28.32s), Python 3.13 **411 passed, 1 warning** (19.30s). `compileall` and wheel build passed in each job. This is the final branch head; code content is unchanged from the audited implementation commit `3537e17`.

### Phase 2 local execution evidence — 2026-11-30

**Environment:** macOS 27.0.0 arm64; Python 3.14.6; pytest 9.0.3. Docker, Podman, system Chromium, managed Playwright browser binaries and Tesseract were unavailable. PyMuPDF was initially absent; it was installed from PyPI (`PyMuPDF 2.2`) so its declared PDF test dependency could run. No scholarly PDF/image gold corpus was found. `data/gold_labels.csv` contains 12 provisional title-level labels, and existing reviewer rows are unreviewed; these are not independent ground truth.

**Commands and results:**

- `python -m pytest -q tests/test_secure_egress.py` outside the socket-restricted sandbox: **8 passed**. This includes local TCP fake-proxy integration checks. The process opened CONNECT requests to the configured proxy fixture; the fixture rejected the request. This proves routing to that fixture, not the behavior of an external policy gateway.
- Focused managed-egress, provider, citation, model and access/currency set (command grouped these test modules and deselected the figure-rendering test): **113 passed, 2 skipped, 1 deselected**. The two loopback integration tests skip in the default sandbox and passed in the standalone elevated execution above.
- Initial full suite before installing PyMuPDF: **422 passed, 1 skipped, 2 failed** for table and page-constrained figure tests blocked by missing `fitz`. After installation, the focused PDF set passed **5/5** (8 third-party deprecation/future warnings), and the final `python -m pytest -q` with loopback permission passed **425 tests, 1 skipped** (8 warnings). The earlier non-elevated full run had two additional API integration failures because the sandbox denied localhost bind; `python -m pytest -q tests/test_api_server.py` with loopback permission then passed **2/2**.
- `python -m compileall -q src/sycophancy_search autonomous_cycle validation_1_7 benchmark` and `git diff --check`: passed.
- Browser UI smoke: local Streamlit app loaded at `127.0.0.1:8799`, displayed the Research Workspace screen, and navigated to Access & Evidence with the paper access resolver visible. No provider lookup, upload or search was submitted. This is a local rendering/navigation check, not complete browser E2E.

**Network attack checks:** tests cover absent-proxy fail-closed behavior (including proving DNS is not called first), environment proxy bypass resistance (`trust_env=False`), mixed public/private DNS rejection, private IP/model endpoint rejection, disabled redirects, bounded model responses and secret-bearing provider error sanitization. Controlled local TCP proxy fixtures prove requests reach the configured proxy and reject requests themselves. They do not demonstrate actual gateway-side blocking of private, loopback, link-local, reserved or metadata destinations. Application DNS validation is not connection pinning.

**Real external validation:** live unauthenticated OpenAlex and Crossref connection attempts failed before HTTP because this environment could not resolve external DNS (`NameResolutionError`). No credentials, paid APIs or model calls were used. Docker and Podman were not installed, so container flags, image digest and host-boundary attacks were not run. No independent annotators/corpus were available; P@5/P@10, Recall@10, nDCG@10, support precision, unsupported-claim rate, duplicate precision/recall and inter-annotator agreement are **not measured**. Document accuracy is **not measured**; synthetic generated PDFs exercise code paths only. Full Chromium/WebKit, upload-to-export/persistence/recovery, Windows installer and native macOS installation tests are **not run**.

**CI for Phase 2 commit:** [run 46497006032](https://github.com/Gagan71-71/Project/actions/runs/46497006032) completed successfully on Python 3.11 (**426 passed**, 22.35s), 3.12 (**426 passed**, 23.82s) and 3.13 (**426 passed**, 26.70s). All three jobs passed the full test step, compile/package step, wheel build and evidence upload. The job logs show one PyMuPDF `fitz` deprecation warning per matrix job. CI ran the browser runtime smoke test successfully; local execution skips that single test because Playwright-managed Chromium is not installed. CI passing still does not satisfy real gateway enforcement, container runtime, independent science or representative PDF corpus criteria above.

## QA / integration / release CI evidence — 2026-12-01

- Workflow: [Research Workspace CI run #98](https://github.com/Gagan71-71/Project/actions/runs/46589602502)
- Head commit: `daa09a2d25da5dbccc7e05621746345da2d82a77` on `automation/qa-release`; draft PR #8 targets `engineering/codex-backlog-handoff`.
- Matrix jobs: Python 3.11, 3.12 and 3.13 — all three jobs completed successfully.
- Test result: **441 passed, 1 warning** in each Python version. The one warning is the existing PyMuPDF `fitz` API deprecation warning; no test failures or collection errors remained.
- Browser workflow: passed in each matrix job. It launched the real Streamlit app under Playwright Chromium, visited all eight navigation sections, created a project, reloaded the browser and confirmed the project remained persisted, opened the project card, downloaded and parsed its JSON export, and opened Research Map.
- Benchmark harness: fixture-driven Engine, Consensus and Scopus cases passed. The default path was verified offline, with explicit `not_tested` outcomes and no call to live registry/URL audit; `--live` dispatch was exercised only through a stub.
- Packaging: `compileall` passed; the wheel built; ZIP integrity passed; the wheel installed into an isolated target; import origin, both console entry points and licensing package data were verified.
- Evidence artifacts: JUnit and wheel artifacts uploaded for all three Python versions with seven-day retention. Artifact names: `research-workspace-python-3.11-evidence`, `research-workspace-python-3.12-evidence`, `research-workspace-python-3.13-evidence`.
- Remediation trail: run #92 exposed an inherited indentation error in `tests/test_providers.py`; the provider test methods and unittest guard were corrected. Run #94 then exposed a browser reload expectation; run #96 exposed an ambiguous `Open` locator. Both browser assertions were corrected, and run #98 passed all jobs.
- This is Linux CI evidence only. It does not close full upload/extraction/evidence/recovery acceptance, WebKit, native macOS/Windows, live provider/model, container isolation, or expert scientific validation.


## QA browser backup/restore and release validation — 2026-12-01

- Workflow: [Research Workspace CI run #177](https://github.com/Gagan71-71/Project/actions/runs/46651750286), head commit [255facdd4b5fddd111cbaec3da3a45edd8b10b95](https://github.com/Gagan71-71/Project/commit/255facdd4b5fddd111cbaec3da3a45edd8b10b95) on `automation/qa-release`; draft PR #8 targets `engineering/codex-backlog-handoff`.
- Python matrix: 3.11, 3.12 and 3.13 — all three jobs succeeded. Each reported **448 passed, 1 existing PyMuPDF `fitz` deprecation warning**. I inspected the completed job steps and logs for all three versions; the browser/regression, compile/package, wheel build, isolated install/verification and evidence-upload steps all succeeded.
- Browser workflow: Playwright Chromium launched the real Streamlit app; visited all eight navigation sections; created a project; uploaded a synthetic PDF; extracted and saved page-level evidence; verified extracted-text download and project JSON export; restarted the Streamlit process against the same workspace and confirmed persistence; downloaded a complete workspace backup; checked ZIP CRC, project manifest and original PDF bytes; restored the backup through Settings into a separate clean workspace; then reloaded the app and verified the restored project export, on-disk PDF bytes and SHA-256.
- Packaging: `compileall`, distributable wheel build, ZIP integrity, isolated target installation, import-origin verification, both console entry points and installed SPDX package-data validation passed. The installed SPDX 3.25.0 catalog contained **666 unique licenses**.
- Evidence artifacts: JUnit/wheel artifacts uploaded for Python 3.11, 3.12 and 3.13 with seven-day retention. Artifact digests are recorded by GitHub Actions; all three artifacts were associated with run #177 and head SHA above.
- This is Ubuntu CI with Playwright Chromium and synthetic/offline data. It does not establish WebKit behavior, native macOS/Windows launch or filesystem semantics, live provider/model behavior, container isolation, gateway enforcement or expert scientific validity. No live provider/model request was made.


## QA full Chromium upload/extraction/recovery and packaging CI — 2026-12-01

- Workflow: [Research Workspace CI run #208](https://github.com/Gagan71-71/Project/actions/runs/46686209302), head commit [e6eb6336013140c433a49fee1a6baca7ab4c2534](https://github.com/Gagan71-71/Project/commit/e6eb6336013140c433a49fee1a6baca7ab4c2534) on `automation/qa-release`; draft PR #8 targets `engineering/codex-backlog-handoff`.
- Python matrix: 3.11, 3.12 and 3.13 — all three GitHub Actions jobs completed successfully. Each full regression/browser step reported **456 passed, 1 existing PyMuPDF `fitz` deprecation warning**. I inspected all three completed job records and logs.
- Browser workflow: Playwright Chromium ran against the actual temporary Streamlit application with `SYCO_BROWSER_E2E=1`. It covered all eight navigation sections, project creation, synthetic PDF upload, extraction, page-level evidence save, extracted-text download, Streamlit process shutdown/restart, project persistence, Research Map, project JSON export, page-level provenance, workspace backup ZIP CRC, manifest/source-PDF contents, restore through Settings into a separate clean workspace, and restored PDF byte/SHA-256 equality.
- Packaging: `compileall`, wheel build, wheel ZIP integrity, isolated target installation, installed import-origin verification, both console entry points and SPDX package-data validation passed. The installed SPDX 3.25.0 catalog contained **666 unique licenses**.
- Evidence: JUnit/wheel artifacts were uploaded for all three Python versions with seven-day retention. Artifact names are `research-workspace-python-3.11-evidence`, `research-workspace-python-3.12-evidence` and `research-workspace-python-3.13-evidence`; all are associated with run #208 and the head SHA above.
- Scope: this run verifies Linux/Ubuntu with Playwright Chromium and deterministic synthetic/offline data. It does not establish WebKit, native macOS/Windows, live provider/model behavior, container runtime isolation, external gateway enforcement, representative PDF/OCR accuracy or expert scientific validity.
- The run emitted GitHub Actions Node 20 deprecation notices for checkout/setup-python/upload-artifact. The next QA commit updates these actions to their verified Node 24 releases and adds WebKit plus browser failure diagnostics; that new behavior remains pending its own CI run.


## QA Chromium + WebKit cross-engine CI — 2026-12-01

- Tested commit [`67d5a39`](https://github.com/Gagan71-71/Project/commit/67d5a395821653453140117135b5b96977dd6f4d) on `automation/qa-release` in both [push run #217](https://github.com/Gagan71-71/Project/actions/runs/46699498265) and [PR run #218](https://github.com/Gagan71-71/Project/actions/runs/46699514268). Both runs completed successfully; all six Python matrix jobs were inspected.
- Python 3.11, 3.12 and 3.13 each reported **457 passed, 1 existing PyMuPDF `fitz` deprecation warning, 0 skipped** in both runs. The previous Chromium-only baseline was 456 passed. The test source parameterizes the same full Streamlit workflow for `chromium` and `webkit`; CI set `SYCO_BROWSER_E2E=1` and installed both managed browsers. The browser installation logs show Chromium 159.0.8154.6 and WebKit 27.2.
- The full workflow covers all eight navigation sections, project creation, synthetic PDF upload/extraction, evidence save, process restart, project JSON export, workspace backup, CRC validation, restore into a separate clean workspace and restored PDF byte/SHA-256 equality.
- Each job completed compileall, wheel build, wheel ZIP integrity, isolated target installation, import-origin verification, both console entry points, SPDX package-data verification (666 unique SPDX 3.25.0 licenses), and evidence artifact upload.
- Both runs uploaded per-version JUnit/wheel/browser evidence artifacts. The browser source saves a per-engine trace and diagnostics JSON, and a failure screenshot when the workflow fails. A subsequent CI gate is being added to explicitly require both JUnit browser cases and validate the trace ZIP CRC and diagnostics structure before packaging; that gate is not covered by runs #217/#218.
- Runs #217 and #218 duplicated the same matrix because push and PR refs had different concurrency keys. Follow-up commits change automation branches to PR-triggered validation only, retaining push validation for `main`. The new JUnit/trace/diagnostics gate awaits its own CI run.
- This is Linux CI with synthetic/offline data. It does not establish native macOS/Windows behavior, live provider/model behavior, external egress policy, container runtime isolation, representative PDF/OCR accuracy or independent expert scientific validity.



## QA final browser evidence gate and diagnostic redaction — 2026-12-01

- [Research Workspace CI run #233](https://github.com/Gagan71-71/Project/actions/runs/46709750610) passed at commit 2f6abdf17b93c2c40c023065b06ee9e96d270118. Python 3.11, 3.12 and 3.13 each reported **457 passed, 1 existing PyMuPDF fitz deprecation warning, 0 skipped**. The post-pytest gate required one successful Chromium and WebKit browser workflow case, validated both Playwright trace ZIP CRCs and diagnostics JSON, and reported zero console errors, page errors, failed requests and HTTP errors for both engines. Compileall, wheel build, ZIP integrity, isolated installation, import origin, console entry points, SPDX 3.25.0 validation (666 unique licenses) and evidence uploads passed in all three jobs.
- Added three deterministic browser-diagnostic redaction tests covering URL user-info/query/fragment removal, JSON/header/assignment credential forms, and embedded URLs. The helpers now remove URL user-info, query and fragment components and redact common authorization, API-key, access/refresh-token, client-secret, password and token forms before diagnostic JSON is persisted.
- [Research Workspace CI run #254](https://github.com/Gagan71-71/Project/actions/runs/46722177478) passed at final code head e0d7a5cc5c210c15c333ac902167e303653f3f65. Python 3.11, 3.12 and 3.13 each reported **460 passed, 1 existing PyMuPDF fitz deprecation warning, 0 skipped**. All three jobs were inspected and completed successfully.
- Run #254's browser-evidence gate again required both Chromium and WebKit full-workflow cases, verified both trace ZIP CRCs and diagnostics JSON, and reported **0 console errors, 0 page errors, 0 failed requests and 0 HTTP errors** for each engine. Compileall, wheel build, wheel ZIP integrity, isolated target installation, installed import-origin verification, both console entry points, and SPDX 3.25.0 validation (666 unique licenses) passed in all three jobs.
- Per-version evidence artifacts were uploaded for seven days: research-workspace-python-3.11-evidence (SHA-256 577d3306041a7aefc5e8698c1c8c0754392d10b5f6b4bd8777a046379794ce14), research-workspace-python-3.12-evidence (SHA-256 95bd09003fa8798767c079b45251099b22f027c8d03a77d004fca798e523b949), and research-workspace-python-3.13-evidence (SHA-256 ca5cbdb20eabde3bd73f38b331d2feff065a535a2feb293cb109ae2fd9d1c41c).
- The workflow retains contents: read, checkout credentials are not persisted, browser data is synthetic/offline, and no secrets or deployment permissions are added. This remains Linux CI evidence only: native macOS/Windows, live scholarly provider/model behavior, production egress gateway/DNS-rebinding enforcement, Docker/Podman runtime isolation, representative PDF/OCR accuracy and independent expert scientific validation remain open.


## 2026-12-01 — Cross-engine E2E integration

- Agent 3 final pre-integration run [46717698411](https://github.com/Gagan71-71/Project/actions/runs/46717698411): Chromium 24 passed, 1 xfailed; WebKit 24 passed, 1 xfailed. The expected failure was research-map backup coverage.
- Integration changes move research-map storage under `data/workspace/research_maps/<project-id>`, allow that root in the descriptor-relative restore validator, and remove the strict xfail so map backup is now required in both browser jobs.
- Added store-level case-insensitive project-name uniqueness. New CI on the integration branch must pass before these changes are accepted.


## Final release-candidate CI evidence — 2026-12-01

All three workflows below ran against release-candidate commit a08f5fd5c710770a90f4bc2b9ac401efd87aabf4.

| Workflow | Run | Result |
|---|---|---|
| Research Workspace CI | 46747915444 | 738 passed, 27 skipped on Python 3.11/3.12/3.13; one warning and 28 subtests |
| Security Platform CI | 46747915501 | 739 passed, 26 skipped on Python 3.11/3.12/3.13; one warning and 28 subtests |
| Chromium + WebKit Browser E2E | 46747900942 | 26 passed on Chromium and 26 passed on WebKit |

The browser suite exercises the real Streamlit app in isolated processes with deterministic synthetic PDFs and offline providers/models. It includes the required research-map backup/restore and evidence-bundle UI round trip. These results are not live scholarly-provider, model-quality, native desktop, OCR-accuracy or independent scientific-ground-truth validation.


## Follow-on integration validation — 2026-12-01

Combined head: `92b581a6e058e4854b7cff087b5ef7d49f7cfb99` on `automation/release-integration-2026-12-01`; PR #15.

| Workflow | Run | Reported result | Inspectable evidence |
|---|---:|---|---|
| Browser E2E | 46756574094 | Failed | Both job step lists empty; log downloads returned BlobNotFound; no artifacts |
| Research Workspace CI | 46756574101 | Failed | All three job step lists empty; log downloads returned BlobNotFound; no artifacts |
| Browser E2E | 46756720950 | Failed | Rerun; WebKit job step list empty and log download returned BlobNotFound; Chromium retry was queued/completing when inspected |
| Security Platform CI | 46756720953 | Failed | All three job step lists empty; log downloads returned BlobNotFound; no artifacts |
| Research Workspace CI | 46756720965 | Failed | All three job step lists empty; log downloads returned BlobNotFound; no artifacts |

The failed-job reruns were accepted by GitHub, but the same missing-log/empty-step condition persisted. The workflow conclusion is therefore recorded as **execution evidence unavailable**, not as a confirmed product regression. No test pass is claimed for the integration delta. The parent release-candidate runs remain separately valid evidence for commit `a08f5fd5c710770a90f4bc2b9ac401efd87aabf4` and its documentation-only follow-up.



### Rerun completion addendum

The Chromium retry for run 46756720950 subsequently completed as failed. All eight jobs across runs 46756720965 (Research Workspace), 46756720953 (Security Platform) and 46756720950 (Browser E2E) were then checked individually: every job-step endpoint returned an empty list. Representative log downloads from all three workflows returned `BlobNotFound`; the workflow artifact lists were empty. The failed conclusions therefore remain un-attributable to a test or code path. No automated pass is claimed for the follow-on integration head.


## PR #15 CI infrastructure remediation — 2026-12-02

- The failed Research Workspace CI and Security Platform CI workflows were inspected. Their job endpoints returned empty step arrays and log downloads returned `BlobNotFound`; therefore the exact failing command could not be established from GitHub's retained execution evidence.
- Workflow source inspection found both full Python matrices had been moved from GitHub-hosted Ubuntu runners to a self-hosted macOS ARM64 runner and depended on Homebrew bootstrapping. This created a shared runner/dependency-bootstrap failure domain for all six Python matrix jobs. This is a strong infrastructure risk and the remediation target, not a proven root cause for the unavailable logs.
- Remediation commit(s) restore the full Python 3.11/3.12/3.13 regression matrices to GitHub-hosted Ubuntu runners using setup-python and apt-managed Tesseract. The security workflow adds a separate GitHub-hosted macOS 14 job running the descriptor and provider-cache regression suites on Python 3.12, preserving explicit coverage for the macOS-specific fixes without making the entire release matrix depend on the self-hosted Mac runner.
- These workflow changes have been committed to the PR #15 branch. At the time of this record, no completed run for the new workflow definitions has been retrieved. **This is a CI configuration remediation, not a test pass.** Await and inspect the new Research Workspace, Security Platform (including macOS job) and Browser E2E results before merge.


## Runner-path correction — 2026-12-02

- The attempted GitHub-hosted Ubuntu matrix produced immediate failed jobs with no step records, no job logs (`BlobNotFound`) and no artifacts. The same pattern occurred on all three Python versions; the dedicated macOS-hosted job was cancelled. This did not execute a visible test step and therefore supplied no code-level diagnostic.
- Browser E2E #118 on the same PR head completed successfully on the repository's self-hosted macOS ARM64 runner in both Chromium and WebKit. This is direct evidence that the self-hosted runner path is currently operational for browser jobs.
- To restore an executable and platform-relevant diagnostic path, both full regression workflows now target the same known self-hosted macOS ARM64 runner used by Browser E2E. A first-step runner diagnostic records macOS version, architecture, Homebrew availability, disk capacity and memory pressure. Dependency installation has bounded pip timeouts/retries. The three-version matrix is retained, so the macOS-specific path fixes are exercised on the target OS.
- This is a diagnostic correction, not a passing result. The next runs must expose the runner-diagnostic step and then test logs/artifacts. If they again fail before steps, the remaining blocker is runner registration/availability or Actions execution infrastructure and cannot be fixed by changing application tests alone.


## macOS descriptor-relative cidfile regression — 2026-12-02

- Research Workspace CI #380 executed on the self-hosted macOS runner. Python 3.11, 3.12 and 3.13 each reported 5 failures, 763 passes and 27 skips. The five failures were the same in all three versions and were limited to the container timeout/cleanup tests in `tests/test_autonomous_cycle.py`.
- Root cause confirmed from job logs: `run_container_process` passed Docker/Podman a cidfile pathname of `/dev/fd/N/container.id`. macOS accepts the inherited directory descriptor as the process working directory, but does not reliably permit traversing the devfs descriptor alias as a pathname prefix. The cidfile creation therefore failed with `FileNotFoundError`; the path-anchoring test also attempted `readlink(/dev/fd/N)` and received `EINVAL`.
- Code correction: the runtime CLI now receives the relative cidfile name `container.id` and executes with cwd set to the inherited descriptor-backed control directory. This lets the CLI resolve the cidfile against the already-open directory descriptor, preserving resistance to replacement of the original output pathname. The test fakes now resolve the relative path against the supplied child cwd; the path-replacement test identifies the private control directory before renaming its parent rather than relying on macOS `readlink(/dev/fd/N)`.
- Fix committed in `d25015a62455ce2833c652ba1746f7e3f7d6fba1` and test changes in `0438a1819e70b0a56c5cbad828306897783586be`. New PR checks Research Workspace CI #381, Security Platform CI #284 and Browser E2E #134 were queued after the fix. **The fix is implemented; passing regression evidence is pending.**


## Follow-up: macOS cidfile test-harness correction — 2026-12-02

- The first rerun after switching the production cidfile argument to the relative name `container.id` still failed on Python 3.13. The job log showed the production command was now correctly passing the relative name, but the test doubles still prefixed it with `/dev/fd/N`, and the path-replacement test still called `readlink(/dev/fd/N)`. Those were stale test assumptions, not a new production failure.
- Updated `tests/test_autonomous_cycle.py` to model the CLI's descriptor-backed working directory without traversing the macOS devfs alias: test fakes locate the private control directory before the simulated parent rename, and the path-replacement case writes into the renamed original directory. The symlink-tampering test continues to verify the outside sentinel is not modified.
- Follow-up test-harness commit: `be7eb5676ae1c5f53c0a4bded2b52f8cbf97b631`. The previous run #381 is stale and failed on its earlier commit; no passing result is claimed for the new head yet. Fresh validation on the new head is outstanding.


## macOS timeout regression follow-up — 2026-12-02

- Security Platform CI run #294 on head `1c99aebcc0b59a9fd6d2ea67fc370c0af733535e` exposed two remaining failures in `tests/test_autonomous_cycle.py`; Python 3.11 and 3.13 both reported 2 failed, 766 passed, 27 skipped, 33 subtests passed. Python 3.12's corresponding job was also failing; see run evidence.
- Actual logs showed these were stale test-double assumptions, not a production regression: the test helper compared `HOME=/dev/fd/N` to the resolved temporary pathname, and one fake attempted to write `/dev/fd/N/container.id`, recreating the macOS devfs traversal failure inside the test itself.
- Corrected the descriptor assertions to verify the inherited fd is present in `pass_fds`, its `fstat` type is a directory, and HOME/cwd both refer to the descriptor alias. The fake now writes its simulated cidfile into the private control directory discovered under the test output directory. Production code remains unchanged.
- Test correction committed as `90327ba69b8fcf4ebb3a4d045f29e3ac48b1dac7`. Fresh full-suite validation on this commit is pending; earlier run results must not be treated as current-head passes.
- Evidence: [Security Platform CI #294](https://github.com/Gagan71-71/Project/actions/runs/46960639141); job logs identify the two failing assertions. Artifact uploads were generated for Python 3.11, 3.12 and 3.13; no artifact indicated a separate product/runtime failure.


## Fresh CI rerun diagnosis — 2026-12-03

- Latest inspected PR head before this note: `2d2cb7599f58c63ffe894a3251b278b17c9817fe`.
- Research Workspace CI #401 and Security Platform CI #303 remained queued with no jobs started and no artifacts. This blocks fresh verification of the descriptor-relative cidfile code fix.
- Browser E2E #159 did execute, but both Chromium and WebKit failed during `actions/checkout@v4`, before test setup. Job logs show Node.js v24.22.1 failing to spawn the self-hosted runner's Git executable with `Error: spawn Unknown system error -86`. The checkout failure was followed by secondary diagnostics failing because the per-browser output directory had never been created. No browser tests ran.
- This is distinct from the previously fixed five Python test failures. It points to a runner Git/Node architecture or executable compatibility issue on the self-hosted Mac host; the logs do not yet identify which binary or architecture mismatch is responsible.
- Added a pre-checkout diagnostic step to Browser E2E to record OS architecture, Git path/version/file type, Node version/architecture/executable/file type, and test Git initialization in a temporary directory. This should establish whether Git itself or the Node action process cannot spawn the configured Git binary.
- Added pre-checkout diagnostics in commit `9e658e029458936be42d73acf6793258e2cb5c2d`. The new run result is pending. No Browser E2E pass is claimed for #159.
- Immediate host-side investigation required: run `uname -m`, `file "$(command -v git)"`, `node -p 'process.arch'`, `file "$(node -p 'process.execPath')"`, and run a direct `git --version` from the same shell/session used by the Actions runner. If the binaries are mismatched or corrupted, repair/reinstall the matching Git and Actions runner for the Mac architecture, then restart the runner service.


## CI regression follow-up — 2026-12-03
- Security Platform CI run `47027845273` failed on Python 3.11, 3.12 and 3.13 at `test_timed_out_container_is_killed_and_cleanup_is_verified` (`KeyError: 'pass_fds'`); each environment reported 767 passed, 1 failed, 27 skipped and 33 subtests passed.
- Root cause: timeout cleanup invokes the runtime CLI with `/dev/fd/N` as its working directory, but `_runtime_cli` did not pass the close-on-exec directory descriptor to the child process. This both contradicted the regression assertion and prevented reliable descriptor-backed cleanup on macOS.
- Correction: `_runtime_cli` now recognizes the exact `/dev/fd/N` cwd form and explicitly supplies that descriptor through `pass_fds`; ordinary cwd values retain the prior subprocess options.
- The existing timeout/cleanup regression asserts descriptor inheritance for run, inspect and kill subprocess calls. Fresh full-matrix validation is pending; no pass is claimed for this correction yet.


## Causal study-level synthesis — 2026-12-09

- Added `tests/test_causal_study_synthesis.py` with six deterministic tests covering duplicate-report collapse, shared-cohort dependence, unknown-cohort abstention, within-study directional disagreement, missing identity and outcome mismatch.
- Added `synthesize_study_findings` to `src/sycophancy_search/disagreement_engine.py`.
- **Execution status:** not yet run in this environment. GitHub Actions validation is requested through the feature PR; no test pass is claimed here.
- These synthetic contract tests do not validate cohort linkage accuracy or scientific contradiction accuracy on real papers.


## Causal study-level synthesis CI validation — 2026-12-09

- GitHub Actions PR validation: [Research Workspace CI run 48417363835](https://github.com/Gagan71-71/Project/actions/runs/48417363835), head `0dab93b2be8c3edb1c658ffafd7ae17e7539a5fb` (`feature/causal-study-level-synthesis`).
- Focused causal retrieval job: **43 passed**. The full pytest regression ran on Python 3.11, 3.12 and 3.13: **807 passed, 27 skipped, 1 warning per version**.
- All four jobs completed successfully: focused tests, Python 3.11 regression, Python 3.12 regression and Python 3.13 regression. Each full-regression job also completed compile/package checks, wheel build and isolated wheel-install smoke.
- Three evidence artifacts were uploaded: `research-workspace-python-3.11-evidence`, `research-workspace-python-3.12-evidence`, and `research-workspace-python-3.13-evidence`; retained until 2026-12-16 per artifact metadata.
- The six `test_causal_study_synthesis.py` cases are included in the full pytest run (the focused workflow selects a narrower file list). This validates the deterministic software contract only; it does not validate automatic cohort linkage or real-world causal accuracy.

## Causal study-level synthesis / Evidence Lab integration — 2026-12-09

- Earlier PR head 3169132501985d9ce5b54826b799095d427ff21e: GitHub Actions passed 807 tests, 27 skipped, 33 subtests on Python 3.11, 3.12 and 3.13; focused causal tests passed 43; compile and wheel build/install smoke passed.
- Since that passing head, added extraction-to-study mapping, validation for invalid directions and conflicting cohort identifiers, a reviewer-confirmed Evidence Lab UI, and narrow design-aware appraisal framework routing.
- Added corresponding regression tests, including six study-synthesis cases, two extraction-mapping cases, two invalid-input/cohort-conflict cases, and six appraisal-routing cases.
- Current-head result: pending at time of documentation. Do not transfer the earlier pass to later code. Inspect PR #25 checks before treating current implementation as validated.
- Real-paper scientific validity, cohort overlap accuracy and human risk-of-bias judgments are not established by synthetic tests.


## PR #25 final engineering continuation — 2026-12-09

- Evidence Lab now includes reviewer-confirmed study-level synthesis, source-hash-derived default study IDs, editable cohort identifiers and effect direction, JSON export, and project artifact persistence.
- Quote-validated extraction is mapped into the comparison model without inventing absent fields. Direction is explicitly human supplied.
- Study aggregation rejects invalid directions, preserves within-study descriptor disagreements as unknown rather than choosing a first record, retains within-study directional disagreement as mixed, and excludes contradictory cohort identity groups from counts.
- Appraisal routing recommends RoB 2 for supported randomized intervention designs and ROBINS-I for supported non-randomized intervention designs. It is a framework selector only; no risk judgments are generated. Unsupported designs/question types abstain.
- Additional tests cover mapping, invalid directions, cohort conflicts, descriptor conflicts, non-randomized routing, framework abstention, and UI wiring.
- The last known green CI head predates these additions (807 passed, 27 skipped, 33 subtests on Python 3.11–3.13; 43 focused causal tests). Current-head validation is pending; earlier green evidence must not be treated as validation of this head.
- Remaining: real cohort-overlap resolution, full instrument signalling-question workflow and reviewer adjudication, broader design support, multi-study statistical synthesis/heterogeneity, browser interaction tests of the new controls, and DOI-held-out expert gold validation.


## Current-head CI validation — 2026-12-10

- PR #26 branch head before this documentation-only update: ec6f1966d83c301ea7976491830d1e50fc6bf5ba.
- GitHub Actions run [48439516212](https://github.com/Gagan71-71/Project/actions/runs/48439516212) completed successfully. Python 3.11, 3.12 and 3.13 each: **821 passed, 27 skipped, 33 subtests passed**, with one existing PyMuPDF/fitz deprecation warning.
- Focused causal retrieval tests: **43 passed**.
- Compile/package checks, wheel build, isolated wheel installation and import/entry-point smoke checks succeeded in all three Python jobs.
- The new Streamlit AppTest exercises the Evidence Lab workflow with synthetic, explicitly supplied study records: reviewer direction/cohort inputs, synthesis action and pairwise result assertion. This is UI integration testing with synthetic records, not a real-PDF scientific validation.
- Evidence artifacts uploaded: research-workspace-python-3.11-evidence, research-workspace-python-3.12-evidence and research-workspace-python-3.13-evidence.
- No live scholarly API or model calls were made. Real-paper accuracy, cohort overlap resolution, human appraisal judgments, native macOS/Windows and browser-engine E2E remain open.


## Multi-study corpus UI continuation — 2026-12-10

- Evidence Lab now accepts two or more PDFs in one corpus upload, extracts each document separately, preserves each file digest and page/evidence records, and presents reviewer inputs for every study.
- Study-level synthesis now evaluates all pairwise combinations across the corpus. The existing two-study AI explanatory hypothesis action remains available only when exactly two studies are loaded; multi-study synthesis itself is deterministic and does not call an additional model.
- AppTest now seeds a three-study corpus and exercises reviewer direction/cohort entry and the synthesis action, asserting shared-cohort dependence and unknown-cohort abstention.
- The previous CI pass (821 passed per Python version) predates this multi-study UI/test update. Fresh CI on the current feature head is required.


## Query-time causal integration — validation status 2026-12-09

- Added deterministic tests for query-time abstract extraction, contextual Gatekeeper review, forward causal alignment, reverse-direction penalty and association-only abstention.
- These tests use fake model clients; they do not call a live model provider and do not establish scientific accuracy.
- Execution status: not yet verified on the final release-candidate head. The earlier 821-passed Python matrix belongs to the preceding PR #26 head and must not be reused as evidence for these new commits.
- Required evidence: fresh focused causal run; full Python 3.11/3.12/3.13 regression; application integration; compile/package; dependency audit; isolated wheel installation; uploaded artifacts and run SHA.


### First focused run and fixture correction

- Run 48442167453 on the preceding candidate head executed the focused causal suite: **47 passed, 2 failed**.
- Both failures were in new test fixtures: the fake model returned the hard-coded page-1 ID even though abstract ingestion correctly generated a content-derived evidence ID for a page without a page number. The tests were corrected to echo the evidence ID actually supplied to the model.
- No product-code failure was identified by those two assertions. A fresh run on the corrected head is required; no pass is claimed until it completes.
- A later run on an intermediate head was cancelled during concurrent push/PR workflow events. It is not counted as a test result.


- Added mixed-direction abstention tests at both proposition-alignment and ranker integration levels, plus exact-page Gatekeeper context coverage. These additions require fresh CI on the final head.


### Hosted-runner dependency failure and remediation — run 48442951199

- Focused causal tests completed successfully on the release-candidate head.
- Python 3.11 failed during environment setup, before test execution. The exact log shows Python package installation succeeded, then the Ubuntu runner's apt sources could not locate package tesseract-ocr. The job ran on the moving ubuntu-latest image and apt output exposed only the Microsoft package feed.
- This is a runner-image/package-source setup failure, not a Python 3.11 application test failure. No 3.11 regression result is claimed from this job.
- Remediation: pin Research Workspace CI and Formidable Build CI to ubuntu-24.04; the main-branch QA and failure-debugger workflows are pinned likewise. A fresh exact-head run is required to verify the fix.


- Added a native Playwright Chromium smoke test for the New Research causal-analysis control and Evidence Lab multi-PDF upload UI. The Formidable Build CI app-integration job installs Chromium and executes it. This browser test has not yet run on the final branch head.


- The native Playwright smoke is explicitly gated by RUN_NATIVE_BROWSER_E2E=1 so the existing full regression matrix does not fail due to a missing browser binary. The dedicated Formidable Build CI app-integration job installs Chromium and sets this flag.


- The native browser test is now wired into the existing Research Workspace CI as a parallel Ubuntu 24.04 job, in addition to the Formidable Build CI app-integration job. It remains unexecuted until the next validation run.


## Verified integrated application source — 2026-12-10

Research Workspace CI run 48443437968 on validation-only branch feature/formidable-validation-2026-12-09 validated the same application source incorporated into the integrated release candidate. A GitHub compare from that tested source revision to the release-candidate source showed only subsequent workflow/documentation changes; no application source changes.

- Focused causal suite: **53 passed**.
- Python 3.11: **831 passed, 28 skipped, 33 subtests passed**.
- Python 3.12: **831 passed, 28 skipped, 33 subtests passed**.
- Python 3.13: **831 passed, 28 skipped, 33 subtests passed**.
- Compile, wheel build, isolated wheel installation, entry-point and package-data smoke checks passed for all three Python versions.
- Three version-specific test/build evidence artifacts were uploaded and unexpired at inspection.
- Hosted runner: Ubuntu 24.04. The previous tesseract-ocr apt setup failure on ubuntu-latest was resolved by pinning the image.

This is software verification using the repository's test suite; it is not independent scientific validation. Native Chromium E2E has been added to CI but remains unexecuted pending workflow activation.

## Autonomous QA, parallel CI and event-driven debugging — 2026-12-09

Live GitHub Actions evidence. Self-test branches only; deliberate failures never touched an application branch. Debugger runs were dispatched with `run_id` from the self-test branch because `workflow_run` executes only the default-branch file (the previous responder on `main` also reacted to these runs and commented on #21).

| # | Test | Run | SHA | Result |
|---|---|---|---|---|
| 1 | Push-triggered QA | [48453292461](https://github.com/Gagan71-71/Project/actions/runs/48453292461), [48454870660](https://github.com/Gagan71-71/Project/actions/runs/48454870660) | 369febb6, 6a169bde | all 10 jobs success; browser: 27 executed, 0 skipped |
| 2 | Pull-request-triggered QA (draft PR #37, synthetic failure) | [48454727684](https://github.com/Gagan71-71/Project/actions/runs/48454727684) | 359f5c16 | regression ×3 failed as intended; incident [#40](https://github.com/Gagan71-71/Project/issues/40) |
| 3 | Manual dispatch, default target at the time (integration branch) | [48451381535](https://github.com/Gagan71-71/Project/actions/runs/48451381535) | b85e4d9 | real failures: causal modules absent, bandit SHA-1 → led to target change |
| 4 | Scheduled execution | — | — | **not verified**: schedules run only from `main`; previous hourly cron fired once in ~26 h ([48298584896](https://github.com/Gagan71-71/Project/actions/runs/48298584896)) |
| 5 | Concurrency | 48453292461 | 369febb6 | all 9 test jobs started 02:03:14–02:03:16 UTC; resolve 02:03:06–02:03:11; summary after 02:10:56 |
| 6 | Synthetic failure → debugger | QA [48453440984](https://github.com/Gagan71-71/Project/actions/runs/48453440984) → debugger [48454716697](https://github.com/Gagan71-71/Project/actions/runs/48454716697) | 359f5c16 | incident [#38](https://github.com/Gagan71-71/Project/issues/38), product_code_defect, failing test id, SHA link |
| 7 | Incident evidence on a real defect | QA [48451264941](https://github.com/Gagan71-71/Project/actions/runs/48451264941) → debugger 48454902775 | 247d8c13 | [#36](https://github.com/Gagan71-71/Project/issues/36): failing browser test id, traceback, run and commit links |
| 8 | Deduplication | debugger runs 48452910131, 48453137237, 48453301750, 48454902775 (same run ID) | — | one issue (#36) updated in place each time; category label replaced on re-classification |
| 9a | Transient retry | QA [48454913909](https://github.com/Gagan71-71/Project/actions/runs/48454913909) → debugger 48456076437 → attempt 2 → debugger 48456685913 | c1001187 | [#39](https://github.com/Gagan71-71/Project/issues/39): infrastructure_transient, one re-run of the 3 failed jobs, attempt 2 success recorded (`retry-passed`), incident left open |
| 9b | Retry bound | QA [48456333229](https://github.com/Gagan71-71/Project/actions/runs/48456333229) → debugger 48457325433 (re-run) → attempt 2 failed → debugger [48457801091](https://github.com/Gagan71-71/Project/actions/runs/48457801091) | ebeb6a2d | [#41](https://github.com/Gagan71-71/Project/issues/41): "no retry: the single transient retry was already used (attempt 2)" |
| 10 | Repair agent disabled | [48454905717](https://github.com/Gagan71-71/Project/actions/runs/48454905717) | — | gate success, notice "ENABLE_CLAUDE_REPAIR is not 'true'"; agent/publish/report skipped |
| 11 | Repair agent enabled | — | — | **not run**: no Anthropic credential secret (previous agent: [48454572603](https://github.com/Gagan71-71/Project/actions/runs/48454572603) "CLAUDE_CODE_OAUTH_TOKEN is not set") |
| 12 | Repair PR without auto-merge | — | — | not run (depends on 11); workflow opens a draft PR only, no merge call exists |
| 13 | Re-run after a repair | fail [48451264941](https://github.com/Gagan71-71/Project/actions/runs/48451264941) → fix e2e test → [48453292461](https://github.com/Gagan71-71/Project/actions/runs/48453292461) | 247d8c13 → 369febb6 | green; repair made in this engineering session, not by the autonomous agent |
| 14 | Artifacts | 48453292461 | — | focused, regression ×3, app-integration, browser-e2e, dist uploaded; expire 2026-12-24 (14 days) |
| 15 | Secrets isolation | static | — | QA and debugger: 0 `secrets.` references; repair: 3, all in gate/agent jobs; agent job token read-only |

Debugger unit tests: 24 passed locally and in the `Debugger classifier unit tests` job.
Regression on supported Pythons: 3.11/3.12/3.13 success in runs 1 and 9a attempt 2.
Browser E2E: 27 Chromium tests executed and passed (run 48453292461). The causal browser test had previously been skipped in Research Workspace CI (run 48444598384: "1 skipped") — a false green, now fixed.
Scientific accuracy is not established by these tests.

## 2026-12-10 evidence entry — graph integration
- New tests: `tests/test_causal_graph.py`, expanded `tests/test_causal_propositions.py`, and expanded `tests/test_causal_ingestion.py`.
- New focused workflow inclusion: `tests/test_causal_graph.py`.
- PR #45: https://github.com/Gagan71-71/Project/pull/45
- Latest code commit at time of this update: `7650b267a1e1243e5d4ad2785c9576d1be210174`.
- CI execution is pending/queued for the latest code head; no graph test pass count is claimed here.
- Local container clone could not be obtained because outbound DNS/network access to github.com is unavailable. GitHub-hosted Actions is the execution environment for this branch.


## CI classifier repair evidence — 2026-12-11

Implementation commit(s) on `repair/formidable-integrated-ci-classifier-2026-12-11` add `synthetic_test_failure` and three regression cases covering the previously misclassified deliberate assertion, synthetic/network signature precedence, and aggregate precedence over a transient-looking job.

**Validation state: PENDING.** The first CI run on the earlier intermediate commit was cancelled when the branch advanced; it is not a pass or a product failure. Evidence must be recorded only from the final branch head after all jobs complete. No test result is inferred from a queued or cancelled run.


## Scientific assurance feature evidence — 2026-12-11

Feature branch `feature/formidable-scientific-assurance-2026-12-11` is based on the passing integrated candidate SHA `fc9e8637004fa17dda70f569dcfc3cb05c9c5e05`. It adds the assurance module, dedicated tests, a Streamlit Scientific Assurance page and the framework document.

**Validation status: PENDING.** The new exact-head CI run must complete before reporting test counts or a release-gate pass. Existing PR #49 green runs validate only SHA `fc9e8637004fa17dda70f569dcfc3cb05c9c5e05`, not this feature branch. No scientific accuracy claim is made.


## Assurance wiring status — 2026-12-11

The feature branch now includes uploaded-PDF deterministic policy display, DOI-manifest-gated benchmark eligibility, reviewer-count gating and appraisal validation UI. These are implementation facts only. Exact-head CI is pending; no test pass or scientific acceptance is claimed for this branch yet.


## Final feature head — 2026-12-11

Final current branch head: `091711c0010f372b7e958a996e58120c8b397f9b`. New push run [48701205304](https://github.com/Gagan71-71/Project/actions/runs/48701205304) is pending at the time of this record; no job pass/failure is inferred. Earlier runs on SHAs `726795ca`, `dff36c16` and `347933c0` were cancelled or superseded during branch updates and are not evidence for this final head. Do not reuse their partial green jobs as final validation.


## Final reviewer safeguards — 2026-12-11

Added DOI syntax validation and reviewer qualification/independence/COI-disclosure attestations. Third-reviewer resolution requires a distinct reviewer ID and all attestations. These latest code changes require a fresh exact-head CI run; previous candidate runs are superseded and do not validate the current head.


## Final benchmark gate status — 2026-12-11

The benchmark evaluator now verifies each case against supplied evidence source records and requires DOI-held-out membership, reviewer adjudication/attestations, reviewer agreement and complete calibration coverage before setting scientific acceptance eligibility. These controls are implemented but require exact-head CI and a real-paper independent gold set. No scientific accuracy claim is made.


## Source DOI check pending exact-head validation — 2026-12-11

Benchmark cases now require the cited evidence record's canonical DOI to match the case DOI, in addition to evidence ID, exact quote, source hash and page. Exact-head CI is pending.


## CI incident and repair — 2026-12-11

On candidate SHA `b07f972c9df80fb1ee30c55e4b24a92e8a9538e7`, Python 3.11 and 3.12 failed at collection because the assurance test imported the wrong verifier symbol. Logs confirmed `ImportError: cannot import name 'validate_reproducibility_manifest'`; the module exports `verify_reproducibility_manifest`. Test import/calls corrected in commit `643eb317d16e3a5a538b990f7465623982ce1799`. This was deterministic test wiring, not an application failure. Fresh exact-head validation is pending.


## Gatekeeper fixture failure and repair — 2026-12-11

Python 3.13 reported two failures: hedged and negated test cases supplied partial Gatekeeper dictionaries, but production policy correctly required all three booleans and returned `pending_review`. Corrected test fixtures in commit `5d42c22078118363be640157d123f4c2f3e547a8`; retained the incomplete-assessment negative test. The app benchmark placeholder was also corrected to include case evidence ID/quote/hash/page and source DOI. Fresh exact-head CI is pending.


## 2026-12-11 — Orchestration-only QA target scope (PR #46 incident)

- Exact target: `repair/formidable-ci-classifier-and-responder-2026-12-11` @ `a8a202c88f5773d5a503af8b79d8f800854a9473`; push run [48698396211](https://github.com/Gagan71-71/Project/actions/runs/48698396211), attempt 1, conclusion `failure`.
- This target is an orchestration-only branch based on `main`, not the Formidable application source. The debugger classifier unit-test job passed. App-specific gates failed before tests because setup-python pip caching found neither `requirements.txt` nor `pyproject.toml`; the dependency audit rejected absent requirements input; package build reported no `pyproject.toml` or `setup.py`. No application tests ran on this SHA. These failures are a deterministic validation-scope mismatch, not an application regression; no retry was made.
- Isolated workflow-scope repair: PR #52, branch `repair/qa-workflow-app-scope-2026-12-11`, initial commit `6db4999ba5f90854e4011724916b57e0d9aee051`. It detects application project files on the exact resolved SHA, skips only application-specific gates for orchestration-only targets, and keeps debugger classifier tests plus `.github/ci` compilation required. The new exact-head run [48721411586](https://github.com/Gagan71-71/Project/actions/runs/48721411586) was pending when recorded; no result is claimed until inspected.
- PR #46 remains open. No merge, deployment, or PR closure was performed.


## 2026-12-11 — DOI-bound PDF provenance hardening (isolated repair branch)

- Code now requires a valid DOI on both the uploaded-PDF claim and its source evidence record, with canonical identity equality. Missing, malformed or mismatched DOI metadata abstains.
- For page-grounded PDF claims, eligibility now requires matching positive page number, non-unknown section identity, and exact character start/end offsets whose source slice equals the exact quote. Missing or inconsistent locators abstain.
- The uploaded-PDF UI collects the DOI as uploader-supplied metadata and binds it to claim/evidence records. This is not external DOI verification; independent reviewers must confirm that the DOI identifies the uploaded document. Reviewer attestations remain declarations, not external credential checks.
- Abstract-only scope remains distinct: it requires DOI/source identity, exact quote and source hash, but does not claim PDF page/offset or full-text review.
- Regression coverage added for missing/malformed DOI, DOI mismatch, missing/unknown/mismatched section, missing page/offsets and incorrect quote spans. Synthetic tests are software evidence only.
- Branch: `repair/causal-provenance-doi-locator-2026-12-11`. Commits: `9c93cf430f2cd3cc991cca20f44a3cf26033f4d1` (policy), `fb0d73fec762424c0f86c3263375d49ea35ffb0d` (tests), `b948ea3fa11403809c66d762750f32c7b6209249` (uploaded-PDF DOI binding). Exact-head CI is pending; no pass is claimed.


## 2026-12-11 — Evidence Integrity research and first implementation slice

- Audited the uploaded Evidence Integrity pipeline, both code versions, 100-row synthetic benchmark, paywall queue and report. The proposed universal score is rejected: the CSV target is constructed from substantially the same inputs/formula, producing Spearman 0.9964378851 with the score; this is circular synthetic agreement, not expert scientific validity.
- H-index and FWCI are bibliometric context only; sample size is contextual and design-dependent; a single p-value near .05 is not a p-hacking diagnosis. No universal evidence weight is emitted.
- Added a deterministic multidimensional profile with design-specific appraisal-framework recommendations, total/analysed/effective sample-size context, effect/CI validation, source-backed post-publication status, and domain-level reviewer risk-of-bias fields. Added a corpus size-distribution diagnostic that never reweights studies.
- Added Scientific Assurance UI access to the profile. Added 12 tests including 100 adversarial synthetic records. Local isolated run: 12 passed. Synthetic results are software evidence only, not scientific acceptance.
- Rejected the uploaded v2 behaviour that forwards Elsevier/Wiley TDM tokens to Crossref/OpenAlex. Publisher credentials must be isolated to their authorized endpoints. Paywall sample rows contain synthetic metadata and must not be represented as real contact/license information.
- Open research gaps: expert-labelled appraisal benchmark; framework-specific signalling questions; verified retraction feed; safe provider-specific metadata client; multi-hop primary-source attribution; semantic synthesis benchmark; PDF table/chart end-to-end extraction benchmark; frozen search snapshots; reviewer calibration.
- Branch: `research/evidence-integrity-appraisal-v1-2026-12-11`; exact-head CI and full integration validation remain pending. No merge/deployment or scientific accuracy claim.


## 2026-12-11 — Evidence Integrity validation refinement

- Expanded profile validation to separate event and cluster counts, avoid arbitrary 50% attrition thresholding, recommend ROBINS-E for relevant exposure studies, and require DOI-matched source identity plus timestamp for retraction source attestation.
- A retraction source record is explicitly an input attestation, not independent verification. The profile does not automatically exclude papers; it surfaces a candidate block for human confirmation.
- Updated adversarial regression suite: 15 tests pass locally, including 100 synthetic records. Synthetic tests remain software evidence only. Exact-head GitHub QA is pending; no pass is claimed.


## 2026-12-11 — Evidence Integrity test-fixture incident

- PR #57 combined exact head 49444d9bf844a625667dcadc3d31a845d0c2440a, pull_request run 48730690537: static/security job failed at Compile all Python sources. Python reported a literal backslash-n in tests/test_evidence_integrity_profile.py line 11 (fixture string), a test-file syntax defect; debugger classifier job passed. No product-code defect was established by this run.
- Fixed the fixture newline in isolated branch commit 7a0ced3051206d4543d054a54dd16b5367f3affb. Earlier head's failure is not retried or counted as a pass. Fresh exact-head validation is required; no pass is claimed.


## 2026-12-11 — Appraisal and bibliometric interpretation refinement

- Clarified framework distinctions: result-specific RoB 2 (with cluster variant), ROBINS-I for non-randomized interventions, ROBINS-E for non-randomized exposures, QUADAS-2, PROBAST; AMSTAR 2 and ROBIS are complementary, not interchangeable.
- FWCI is normalized citation attention, not internal validity, and is cautioned for individual papers/small sets; H-index remains author-career context only.
- Local isolated regression suite now has 16 passing tests, including 100 adversarial synthetic records. This is software evidence only; exact-head full QA remains required.


## 2026-12-11 — Held-out benchmark fixture regression

- Exact head 9782835bfd90292b82004289273bb0cdfb5d50a4, push run 48731081746, Python 3.13 full regression: 897 passed, 28 skipped, 1 failed. Failure: test_heldout_benchmark_requires_all_real_cases_in_frozen_test_dois asserted grounding_complete, but its synthetic claim fixtures omitted section and exact character offsets now required by the strict PDF provenance validator.
- The production validator's fail-closed requirement is correct; no production policy was weakened. Fixed both synthetic claim fixtures with matching section and exact quote offsets in commit 795c44576b60e08b207d7afc4d0e19a43e2c29b9.
- On that exact head, static/security, app integration (43 tests), focused causal/Gatekeeper (91 tests), debugger classifier and package/wheel jobs passed; Python 3.11/3.12 and Chromium were still running at inspection. Artifacts and SHA-256 digests were inspected. Fresh CI on the corrected head is required; no full-matrix pass is claimed.


## 2026-12-11 — Question-specific appraisal routing correction

- Review of ROBINS-E official scope found the initial mapping too broad. It is now recommended only for follow-up cohort studies with question_type=exposure_effect; cohort intervention_effect selects ROBINS-I; absent/other question types abstain from automatic selection. Case-control studies require manual tool selection; ROBINS-E is not automatically assigned.
- This is framework recommendation routing only, not a completed risk-of-bias appraisal. Local isolated suite: 18 passing tests, including 100 synthetic adversarial records. Exact-head CI is pending; no pass claimed.

## 2026-12-11 — Evidence-chain exact-head CI triage

- Exact head `363f94e880eea53e806488c1a9e1b390d87b3c20` failed push run [48735596549](https://github.com/Gagan71-71/Project/actions/runs/48735596549) and pull-request run [48735602934](https://github.com/Gagan71-71/Project/actions/runs/48735602934). Both events independently exercised this source SHA; Python 3.11, 3.12 and 3.13 each reported 6 failed tests, 918 passed, 28 skipped and 33 subtests passed. AppTest, focused causal/Gatekeeper, Chromium E2E, static/security, package/wheel and debugger jobs passed.
- Failure triage found deterministic test-fixture/expectation drift: the second attribution-hop fixture declared `supports` while the path declared `contextualizes`; four single-source semantic mismatch assertions expected the older reason string; the missing-field assertion expected the older unannotated reason rather than the current incomplete-source reason.
- Correct the fixture and align assertions with the validator's fail-closed reason contract. Do not retry these deterministic failures. Focused evidence-chain tests and the complete exact-head matrix must pass before software acceptance.
- Synthetic adversarial records remain software evidence only; they do not provide expert-adjudicated DOI-held-out scientific validation, reviewer credential verification or full-text extraction accuracy evidence.

## 2026-12-12 — DOI-held-out adjudication workflow evidence

- Added tests for blinded packet redaction, split-manifest tampering, frozen case membership/DOI reassignment and third-reviewer metric inclusion.
- Prior code head 1e197a09d1f6f829be6b3db9c02ebbc63db6ba17 passed Python 3.11 and 3.12 with 929 passed, 28 skipped and 33 subtests on each version. Static/security, focused causal, Streamlit, debugger and package checks also passed.
- That run's Python 3.13 and Chromium jobs were cancelled when a newer code commit arrived. The later DOI-to-case mapping integrity change is on code head 42d3eb9a3f9a57f710543b1234cbb33989d938ce; the complete matrix must rerun on the current PR head. No complete green claim is made.
- Human scientific acceptance is not demonstrated: dataset templates are empty and no independent reviewer adjudication has been supplied.
- Added reproducibility output binding model ID, model-config SHA-256, prompt SHA-256, software/package version, code revision, random seed and model-run timestamp. Exact-head validation remains pending after this latest change.
