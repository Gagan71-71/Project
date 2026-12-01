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


## Browser E2E — Chromium and WebKit — 2026-12-01

Branch `automation/qa-e2e-chromium-webkit` (base `automation/qa-release` @ `e6eb633`). Details: `docs/QA_BROWSER_E2E.md`.

**GitHub Actions, final harness commit `d340f7b`:**

| Workflow / job | Result | Environment (from `environment.json` and the install log) |
|---|---|---|
| [Browser E2E run 46715589057](https://github.com/Gagan71-71/Project/actions/runs/46715589057) — Chromium | **24 passed, 1 xfailed** (450 s) | Chrome for Testing 159.0.8154.6 (Playwright chromium v1255; headless runs use Chrome Headless Shell 159.0.8154.6) |
| Same run — WebKit | **24 passed, 1 xfailed** (465 s) | WebKit 27.2 (Playwright webkit v2388) |
| Both | | Playwright 1.65.2, Streamlit 1.67.0, Python 3.12.16, Ubuntu 24.04.5 LTS, runner image ubuntu24 20261122.23.1 |
| [Research Workspace CI run 46715589134](https://github.com/Gagan71-71/Project/actions/runs/46715589134) | **455 passed, 25 skipped** on Python 3.11, 3.12 and 3.13; compile, wheel and installed-wheel verification passed | The 25 skips are the E2E suite, which this workflow no longer runs |

The xfail on both engines is the strict known-defect test QA-D7 (research maps are not included in workspace backups). Each job uploaded artefact `browser-e2e-<engine>`: screenshots, traces, `diagnostics.json`, `environment.json`, JUnit, Playwright version and install log. The artefacts could not be downloaded into the authoring sandbox (its proxy blocks the blob host); the results above come from the job logs.

**CI history on this branch (not hidden):**
- [Run 46708072675](https://github.com/Gagan71-71/Project/actions/runs/46708072675) (`f9ee1dd`): Chromium 24 passed, 1 xfailed. WebKit had all 24 functional tests passing but 2 teardown errors: WebKit reports a refused connection as "Could not connect to 127.0.0.1: Connection refused", which the crash tests' allow-list did not cover. Fixed in `c4d57dc`, scoped to the two SIGKILL tests.
- [Run 46709301566](https://github.com/Gagan71-71/Project/actions/runs/46709301566) (`c4d57dc`): Chromium 1 failed (strict-mode duplicate `<summary>` after a rerun); WebKit 3 failed (save confirmations never appeared). Its WebKit dependency install took about 18 minutes against about 1 minute normally (Ubuntu mirror). A Playwright trace showed the root cause was in the harness: `wait_idle()` matched "running" in the status widget text, but Streamlit 1.67 shows only "Stop", so it never waited, and a Save click landed mid-rerun and was dropped. Fixed in `d340f7b` by waiting on `stApp[data-test-script-state]`, connection state and `data-stale` elements over consecutive checks, and by tolerating transient stale DOM copies.

**Local execution (authoring sandbox):** Linux x86_64, Ubuntu 24.04.5, Python 3.12.3, Playwright 1.65.2, Streamlit 1.67.0, preinstalled **Chrome for Testing 158.0.8127.88** via `SYCO_E2E_CHROMIUM_EXECUTABLE` (run as root with `--no-sandbox`).
- Full suite, first harness: 24 passed, 1 xfailed (twice).
- After the `wait_idle` fix: 24 passed, 1 xfailed.
- The run that exposed the race recorded 2 failures before the fix; its log is retained.
- Regression with `python -m pytest -q` as a non-root user: **454 passed, 26 skipped** on Python 3.11.18, 3.12.3 and 3.13.18. Baseline `e6eb633`: 454 passed, 2 skipped. `compileall` and wheel build passed.

**Could not execute:**
- **WebKit locally:** `cdn.playwright.dev` returned HTTP 403 from the sandbox proxy, so WebKit evidence is CI-only.
- **Playwright-managed Chromium locally:** blocked by the same 403.
- **Native macOS and Windows:** no such runners or machines were used.
- **Firefox:** no CI job.
- **Provider, model and OCR paths:** offline by design; Tesseract is not installed in the E2E jobs.
- **Uploads near 200 MB:** the limit was verified with a 1 MB configured limit.

These results do not establish release readiness, native-platform compatibility or scientific validity.
