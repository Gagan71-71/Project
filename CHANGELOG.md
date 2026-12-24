# Changelog

## 2026-12-24 — A finished search stays on screen when you come back
- After a refresh or restart, New Research shows the last finished search with its saved results, without searching again. A different question typed since then is kept instead.
- Re-run search, above the results, runs the saved question with its saved settings. The earlier entry stays in Recent research, and a failed re-run leaves its results on screen.
- Fixed: a search saved before any project existed would not open from Recent research once a project was created.
- A search with no saved results says so and can be re-run. A failed new search no longer leaves the previous search's results below it.

## 2026-12-23 — Deep analysis and project chat read the full paper
- NeuroSync reads open-access full text (Europe PMC) for the top papers: linked passages chosen by rule from methods, results, limitations and conclusion, up to about 12,000 characters each. Introduction and discussion are left out. Other papers, and any that are not open access, are read from the abstract, and the answer says how many were read in full.
- The strict safeguard check now reads the methods and results text when it is available.
- Project chat adds passages from up to four saved papers closest to the question.
- Tried on three open-access trial papers: 21,000 to 61,000 characters became 7,000 to 12,000, and 9 of 10 sentences with a numeric effect were kept. No model was run on them.
- Needs `PUBLIC_EGRESS_PROXY`, as other outbound checks do.

## 2026-12-23 — Strict mode is the default
- A NeuroSync SUPPORTED or REFUTED answer is now withheld (shown as insufficient evidence, with what the papers pointed to) when no paper behind it states all three safeguards. Clinical: blinded or objective outcome, analysis by assigned group, concealed allocation. Model research: control or baseline, repeated runs or several models, held-out data (a chosen set, not an established standard). Verdicts resting on rated-up observational studies are exempt. This replaces the warning-only behaviour below.
- The offline rule reader is strict by default; `structured="lenient"` restores the old behaviour.
- Search tags show "(unconfirmed)" when the title and abstract do not state the safeguards.
- Fixed: "does not reduce" and "fails to raise" were read as changes; "allocation concealment was inadequate" and "not by intention to treat" counted as safeguards; a result in the next sentence was missed.

## 2026-12-23 — Unconfirmed causal claims are marked
- A NeuroSync SUPPORTED or REFUTED answer now warns when no top paper states all of: blinded or objective outcome, analysis by assigned group, concealed allocation. The verdict is unchanged; the check reads wording only and has not been measured on Claude verdicts.
- The offline rule reader has a `structured="strict"` mode that requires all three. On the 645 synthetic cases: wrong causal claims 68 of 205 (normal) to 3 of 29 (strict); correct statuses 391 to 310. These sets were used in earlier rule work, so they are not a blind test.
- Fixed a crash where text such as "below 0.05" was read as an age limit.

## 2026-12-23 — LightGBM removed; paper-tree adjudicator
- Removed the LightGBM gate (`structured_gate_model.py`, `TreeModel`, `mode="model"`), the optional LightGBM proposition reranker path, and the two benchmarks that trained or compared the gate (`structured_reader_evidence_inference.py`, `three_way_gate_vs_llm.py`).
- New `causal_adjudicator.py`: results matching your causal terms show direction, effect size and causal strength, read from the paper's tree (sections, and a following "This ..." sentence). No model call. It reads the title and abstract only, and has not been measured on labelled papers.
- New "Field" choice sets what counts as a large effect. Percentage limits are starting values, not research results; ratio limits are the engine's R3 limits.
- Cost: on the Evidence Inference clinical test split the opt-in structured reader was right on 62.4% of answers with rules alone and 88.5% with the gate (the gate answered far less often). That gate is gone.
- With `run(rule_reader=True)`, a rule reading that differs from Claude's is logged and no longer sets the statement aside.

## 2026-12-23 — Causal terms box
- New Research has a "Causal terms" box. Its terms add searches and move papers that report their own test, or claim a cause, up within their relevance band. No model call. Hedged, negated, survey and prior-work mentions do not move.
- It reuses the offline context reader (`scientific_context`). The check for a paper's own test is new and lexical; it has not been measured on labelled papers.
- NeuroSync now calls Claude Haiku by default (was Sonnet). Set `NEUROSYNC_CLAUDE_MODEL` to change it. Haiku's accuracy on NeuroSync has not been measured.

## 2026-12-22 — NeuroSync runs only on request
- A literature search now only searches and ranks. NeuroSync runs from the "Run NeuroSync deeper analysis" button, or on one paper from its NeuroSync tab.
- A question that is not causal shows a hint instead of an error.

## 2026-12-22 — NeuroSync: the LLM adjudicates by default
- The rule reader and LightGBM gate no longer take part in the NeuroSync verdict, so they can no longer set aside a Claude statement. Claude receives each top paper's sentences, with section labels where the source has headings.
- The deterministic floor is unchanged: cited sentence, number, direction and significance are still checked, and `llm_guardrails` still run.
- One independent second reading is gone as a result. `causal_llm_pipeline.run(rule_reader=True)` restores the earlier design.
- Added `benchmark/three_way_gate_vs_llm.py` to compare the two designs and Claude alone. It has not been run with a real model, so the new default is not yet shown to be more accurate.

## Source handoff integrity remediation
- Hardened autonomous workspace copies to omit secret/config files, local credential directories, private-key material and generated artifacts.
- Removed inherited credentials from agent/test subprocess environments, set child `HOME` to the isolated workspace, and changed agent invocation to parsed argv without shell execution.
- Added regression tests for copy exclusions, environment filtering and shell-free command parsing.
- Expanded `.gitignore` for environments, caches, generated builds, egg-info, logs and secrets while preserving `.env.example` and intentional fixtures.
- Marked both macOS `.command` launchers executable; updated them and the Windows launcher to install the package in editable mode.
- Corrected README install instructions, eight-section UI description, entry point list and validation wording; updated architecture, requirements, gaps, test plan, security review and handoff records.
- Generated `build/lib/` is treated as stale build output; `src/sycophancy_search/` remains authoritative.

## Phase 1.3.1 — Independent audit remediation
- Added strict generated project/chat ID validation before workspace filesystem access.
- Validated project existence before document persistence and project-linked chat creation.
- Added regression tests for path traversal in the workspace store and authenticated REST API.
- Aligned Python minimum and Streamlit app dependency declarations in `pyproject.toml` with launch scripts and `requirements.txt`.
- Excluded the reviewer unblinding key from the distributable application package.
- Added persistent project audit records and independent test evidence.

## Phase 1.3 — Integrated engineering release
- See `reports/ENGINEERING_COMPLETION_AND_VALIDATION_REPORT.md` and the release history below.

## Phase 1.4 — Access-aware evidence and currency workflows

- Added scholarly full-text access resolver using OpenAlex, Crossref, Europe PMC and optional DOI-specific Unpaywall API lookup.
- Added explicit access states and policy metadata that distinguish a listed location from actually read full text and legal reuse clearance.
- Added access-level and methodological-assessment fields to paper ranking output; missing full text is not treated as poor study quality.
- Added multi-PDF hierarchical map/reduce extraction with page-level coverage, unreadable-page reporting, stable evidence IDs and verbatim candidate passages.
- Added optional model synthesis with strict evidence-ID and exact-quote validation.
- Added on-demand Crossref/OpenAlex publication currency checks and bounded scheduled DOI checks.
- Added Access & Evidence application page and publication status results to Research Map.
- Added provider-mocked, PDF and ranking regression tests.

## Release validation
- Full automated suite: 357 passed.
- Python compilation and macOS shell syntax checks passed.
- Python wheel build succeeded.
- Live scholarly-provider checks and Streamlit browser execution remain blocked by this environment's outbound DNS/dependency installation restrictions; these are explicitly recorded in the completion report.

## Phase 1.4.1 — Local reliability and biomedical update coverage

- Added cross-process workspace locking for project, chat, document, monitor and backup operations.
- Added multiprocessing regression coverage proving concurrent chat writes are retained.
- Excluded internal lock files from workspace backups.
- Added PubMed E-utilities checks for DOI-linked correction/retraction notices and relevant publication types.
- Expanded the gap register and security review to distinguish local-release engineering from hosted multi-user architecture and deployment-only egress controls.

## Phase 1.4.2 — Persistent multi-document evidence
- Retained full extracted page text, extraction method, table output and embedded-image inventory in the hierarchical page ledger.
- Added project persistence for original uploaded PDFs, page-level extraction, evidence chunks and the complete multi-document evidence report from Access & Evidence.
- Added regression tests for source/report persistence and page text retention.


## 2026-11-30 — Browser audit request guard

- Moved Playwright request interception to browser-context scope so both synthetic-origin fetches and top-level navigation requests use the same HTTPS/exact-host allowlist and public-DNS checks.
- Added regression tests for request-policy edge cases and context-level guard registration.
- DNS connection pinning remains unresolved; this is not a closure of G-08.


## 2026-11-30 — Low-cost cloud execution
- Restricted regression CI triggers to pull requests targeting the active integration branches, pushes to `main`, and manual dispatch; removed runs on every engineering-branch push.
- Reduced test/build artifact retention from 14 to 7 days and documented GitHub Actions usage controls.
- Gated the API-billed Codex GitHub Action behind the explicit repository variable `ENABLE_PAID_CODEX_AGENT=true`; it remains disabled by default.
- Documented Pro-signed-in Codex Cloud as the no-API-key AI development path, with plan usage limits and manual task initiation.
- No schedule, persistent VM, API key, paid service, or auto-merge was enabled.

## 2026-11-29 — Issue #4 backlog engineering
- Restricted generic landing-page checks to an explicitly configured egress proxy, required HTTPS/default port/no URL credentials, checked public DNS answers, and revalidated every redirect. The proxy must enforce public-only egress; DNS pinning is still open.
- Changed autonomous agent, test and benchmark subprocesses to require Docker/Podman with no network, a read-only root, dropped capabilities, resource limits and only the isolated workspace writable; unavailable runtime/image now blocks without host fallback.
- Fixed the workspace copy filter to preserve `.env.example` while excluding `.env` variants.
- Added stable IASR evidence-unit IDs and source locators; model-assisted IASR validates paper/evidence IDs and verbatim excerpts and normalizes unsupported statuses to insufficient evidence.
- Model-assisted PRI now requires supporting passages and rejects explicit unsupported novelty/field-wide-absence language.
- Benchmark evaluation now requires explicit valid 0/1/2 labels, quarantines conflicting duplicate identities and normalizes DOI resolver URLs with DOI fields. Unjudged results are not treated as irrelevant; nDCG is withheld if top-k includes unjudged results.
- Redacted API key and contact query values from provider diagnostics and removed raw exception strings from model-provider errors.
- Redacted credential-like query parameters from link-validation diagnostic URLs; PRI now returns only paper IDs with exact verified passages.
- Excluded only the active autonomous-run report folder from its nested workspace copy, preventing recursive self-copy while retaining prior reports.
- Added synthetic adversarial tests and an offline Streamlit AppTest for all eight UI sections. Full evidence and blockers are in `TEST_EVIDENCE.md`.


## 2026-11-30 — Engineering CI activation
- Corrected the regression workflow's pull-request base-branch filter to include `engineering/cloud-autonomous-build-runner`, the target branch used by PR #5. This ensures the engineering PR receives the Python 3.11/3.12/3.13 regression matrix, compile check and wheel build instead of silently missing the CI workflow.

## 2026-11-30 — Expanded runtime validation setup
- Declared PyMuPDF as the optional `pdf` extra and Pillow/pytesseract as the optional `ocr` extra, so optional extraction capabilities are installable through project metadata rather than only the broad requirements file.
- Expanded GitHub Actions installation to include PDF, OCR and browser extras, install Playwright-managed Chromium and Tesseract, and then execute the existing full regression suite. Follow-up PR #5 CI completed all tests on Python 3.11, 3.12 and 3.13.


## 2026-11-30 — Autonomous container input hardening
- Require content-addressed SHA-256 digests for autonomous agent/test/benchmark images; reject mutable image tags.
- Validate the workspace is an existing directory and reject comma/newline path characters before building Docker/Podman mount arguments.
- Added regression tests for immutable image references and mount-path parsing. CI passed on Python 3.11, 3.12 and 3.13 (405 tests each) on PR head `02ce38c`.

## 2026-11-30 — Evidence identity validation
- Reject duplicate or blank evidence IDs before claim verifier calls and duplicate page IDs before scientific extraction model calls.
- Reject duplicate paper identifiers before IASR/PRI model calls so a later record cannot overwrite an earlier record's evidence map.
- Filter blank evidence passages and honor a zero candidate limit without promoting a result; reject negative and non-integer candidate limits.
- Added tests for duplicate source IDs, duplicate paper identities, empty passages and zero/invalid candidate limits.
- Backup restore now verifies all ZIP member CRCs before writing any files, rejects duplicate normalized paths and disallows backslashes in archive paths; tests verify corrupt archives cannot partially restore.

## 2026-11-30 — PR #5 independent pre-merge audit fixes

- Prevented title-only bibliographic metadata from grounding model-assisted PRI/IASR results and canonicalized common DOI/OpenAlex aliases for duplicate detection.
- Backup creation now rejects symlinks. Restore now rejects Unicode/case path collisions, Windows-reserved/non-portable names and archive file/ancestor conflicts, and preflights existing parent-file conflicts before writing.
- Regression coverage added for the discovered cases. Local environment and pending audited-head CI evidence are recorded in `TEST_EVIDENCE.md`; this entry does not claim the full suite passed locally.

## 2026-11-30 — Phase 2 egress and validation continuation

- Routed model, scholarly-provider, access-resolution, publication-currency, metadata, citation-integrity, browser-audit, benchmark and autonomous metadata requests through explicit proxy-managed transports; disabled ambient proxy inheritance and automatic redirects where credentials or fixed API origins are involved; added response-size limits and sanitized provider errors.
- Added egress configuration guidance and regression cases for no-proxy blocking, DNS resolution order, redirect behavior, response bounds, secret redaction and actual process-to-local-policy-proxy TCP routing.
- This hardening is partial: the actual policy gateway, its DNS rebinding enforcement, real model/provider requests, container runtime, independent research evaluation, representative PDF corpus and complete browser/platform workflows were unavailable. See `TEST_EVIDENCE.md`.

## 2026-12-01 — QA, browser and release evidence

- Made the three-way integrity benchmark fixture-driven with configurable input/output directories and an offline default that reports `not_tested`; live registry/URL checks require an explicit `--live` option.
- Added deterministic synthetic CSV fixture tests for Engine, Consensus and Scopus inputs, offline/no-network behavior, source immutability, live-mode dispatch and missing-input handling.
- Added a Playwright workflow against the actual Streamlit app covering all eight navigation sections, project creation, persistence after reload, project JSON export and Research Map navigation.
- Extended the Python 3.11/3.12/3.13 CI matrix with required browser execution and isolated wheel install/import/entry-point/package-data checks.
- Retained read-only CI permissions and seven-day test/build artifact retention. GitHub Actions run 46589602502 passed all three Python matrix jobs (3.11/3.12/3.13), each with 441 passed tests; compileall, wheel build, isolated wheel installation, entry-point and package-data checks also passed.


## 2026-12-01 — Cross-engine browser QA and CI hardening

- Extended the real Streamlit Playwright workflow to execute separately in Chromium and WebKit, including synthetic PDF extraction, evidence persistence, process restart, workspace backup/restore and restored-file hash verification.
- Added redacted browser diagnostics, per-engine Playwright traces and failure screenshots to the CI evidence artifact.
- Updated checkout, Python setup and artifact upload to verified Node 24 action releases; disabled persisted checkout credentials because the CI job does not require Git authentication.
- Preserved the workflow's `contents: read` permission boundary and offline synthetic test data. Cross-engine results remain pending the new GitHub Actions run.


## 2026-12-01 — Browser evidence gate and CI run de-duplication

- Added a post-test JUnit gate requiring successful Chromium and WebKit full-workflow cases, plus non-empty per-engine trace ZIPs and correctly identified diagnostics JSON.
- Validate Playwright trace ZIP CRCs before evidence upload and publish per-engine console/page error, failed-request and HTTP-error counts in the Actions step summary.
- Limited automation-branch validation to pull_request events and retained push validation for main, avoiding a duplicate three-version matrix for each PR update. Concurrency groups remain scoped by head repository and branch.
- Kept CI permissions read-only, checkout credentials disabled, and browser tests on deterministic synthetic/offline data. Validation of this follow-up is pending its own GitHub Actions run.



## 2026-12-01 — Final QA evidence gate and diagnostic redaction

- Required successful Chromium and WebKit JUnit cases, validated per-engine Playwright trace ZIP CRCs and diagnostics JSON, and published per-engine browser error counts in CI.
- Added regression coverage for redacting URL user-info/query/fragment and common JSON/header/assignment credential forms before browser diagnostics are persisted.
- Final head passed GitHub Actions run #254 on Python 3.11/3.12/3.13 with 460 tests per version, one existing PyMuPDF deprecation warning and zero skipped; browser evidence, compile, wheel, isolated install, entry points and SPDX package-data checks all passed.
- Kept the workflow read-only (contents: read), disabled persisted checkout credentials, retained offline synthetic browser/benchmark fixtures, and did not add secrets or deployment permissions.


## 2026-12-01 — Integrated research provenance, browser QA and workspace recovery

- Integrated the security, research-intelligence and QA workstreams on the release-candidate branch, retaining the original project handoff history and read-only CI permissions.
- Added deterministic evidence bundle export/import to the Projects UI, with canonical digest, passage hash, DOI/URL, document SHA-256, offsets and retrieval-score availability validation.
- Moved project research maps under the workspace root, included the research_maps path in secure restore validation, removed the map-backup expected failure and added required regression coverage.
- Enforced case-insensitive Unicode-normalized project-name uniqueness in WorkspaceStore, in addition to UI validation.
- Added separate Chromium and WebKit browser E2E jobs; moved the full Python matrix to browser-free regression and package verification.
- Integration CI is pending. Prior agent-specific CI results remain evidence for their respective pre-integration commits only; they are not substitutes for the release-candidate run.


## Final release-candidate result — 2026-12-01

Integrated security, research intelligence, provenance bundles and cross-browser QA. Research Workspace CI passed 738 tests (27 skipped) on Python 3.11/3.12/3.13; Security Platform CI passed 739 (26 skipped) on each version; Chromium and WebKit each passed 26 browser E2E tests. The Projects UI now imports/exports evidence bundles, Evidence Lab loads imported records after digest verification, research maps are backed up and legacy map data migrates safely, and project-name uniqueness is enforced in WorkspaceStore. Release PR #11 is open against main; no merge or deployment performed.


## Follow-on integration delta — 2026-12-01

- Added descriptor-relative, no-follow provider SQLite cache access with private ownership/modes and SQLite sidecar validation.
- Bounded cached provider payloads and validated cache body types, JSON object structure, duplicate keys, non-finite values and timestamps.
- Added raw/prepared provider-authority equality validation before cache access and outbound requests.
- Strengthened evidence ID, source location, document digest, passage hash and extra provenance validation; added deterministic ranking regression coverage.
- Validation is pending. GitHub Actions reported failed jobs but exposed no steps, logs or artifacts for the combined head; no test result is claimed.


## CI infrastructure correction — 2026-12-02

- Restored Research Workspace and Security Platform full Python matrices to GitHub-hosted Ubuntu runners with managed Python setup and Linux Tesseract installation.
- Added a dedicated GitHub-hosted macOS 14 regression job for the macOS descriptor and provider SQLite cache fixes, rather than running every full matrix on a self-hosted Mac runner.
- CI results for this workflow correction are pending; no passing result is claimed.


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


## 2026-12-03 — Descriptor inheritance for timeout cleanup
- Fixed runtime cleanup subprocesses to inherit the private `/dev/fd/N` directory descriptor via `pass_fds`, preserving descriptor-backed cwd/HOME access on macOS.
- Validated the defect from Security Platform CI logs across Python 3.11, 3.12 and 3.13; fresh post-fix CI is pending.


## 2026-12-09 — Conservative study-level synthesis

- Added study-level aggregation that collapses repeated passages/reports by study identity and retains conflicting passages within one study as mixed.
- Added cohort-ID safeguards: shared cohorts are treated as dependent; unknown cohort identity prevents a confirmed independence claim.
- Added deterministic regression coverage for duplicate records, cohort dependence, unknown identity, within-study disagreement, missing identity and outcome mismatch.

## 2026-12-09 — Study-level synthesis and appraisal guidance

- Added duplicate-study collapse, within-study mixed-direction retention, cohort dependence safeguards, invalid-direction rejection and conservative independence status.
- Mapped quote-validated scientific extraction into the comparison contract without inferring missing fields or effect direction.
- Added Evidence Lab reviewer controls for direction/cohort confirmation, study-level synthesis, JSON export and project artifact persistence.
- Added limited design-aware routing to RoB 2 / ROBINS-I guidance. The feature does not issue appraisal judgments.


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


## 2026-12-09 — Query-time causal intelligence integration

- Added an opt-in bounded causal extraction pass to New Research over retrieved abstracts.
- Added separate contextual Gatekeeper review with strict output validation and explicit model-adjudication status.
- Connected reviewed propositions to the existing search ranking pipeline.
- Prevented association-only, null, speculative, hedged, negated, reverse-ambiguous and unreviewed claims from receiving a causal-direction boost.
- Added researcher-facing claim, quotation, caveat and Gatekeeper explanations; preserved causal provenance in saved results.
- Abstract-only and non-expert-validation limitations are explicit in the interface and records.


- Extended the contextual Gatekeeper to uploaded-PDF causal extraction and ensured each verdict is based on the exact cited page/chunk.
- Separated quote-validated extraction counts from Gatekeeper-reviewed and pending/failed counts in the PDF research interface.


- Added neutral abstention when a paper contains both forward and reverse causal propositions; the ranker no longer forces a directional winner.


- Pinned hosted CI/debugger jobs to Ubuntu 24.04 after a moving ubuntu-latest image lacked the tesseract-ocr package required by the regression environment.

## Autonomous QA, parallel CI and event-driven debugging — 2026-12-09

- Added `Causal Engine Autonomous QA` as the single parallel gate for this branch; removed `Formidable Build CI`.
- Research Workspace CI: stopped duplicating QA on `feature/**`/`repair/**`; set `SYCO_BROWSER_E2E=1` so its browser job can no longer pass by skipping.
- Fixed `tests/e2e/test_causal_research_browser.py`: open the "Search controls" expander before asserting the causal toggle; also assert the toggle is opt-in. The test had never executed in CI before (skipped → false green).
- `evidence_pipeline.py`: SHA-1 used for evidence IDs marked `usedforsecurity=False` (identical output; clears bandit high-severity findings).
- Default scheduled QA target: the integrated release-candidate branch (override with `QA_TARGET_BRANCH`).

## 2026-12-10 — Causal evidence graph V1
- Added provenance-preserving causal graph projection, deterministic IDs, schema validation, JSON serialization and bounded multi-hop traversal.
- Integrated graph output into Gatekeeper adjudication and uploaded-PDF evidence UI.
- Added graph edge/path display and graph-specific test coverage.
- Added conservative lexical handling for common negated causal statements.
- Updated causal graph benchmark protocol and project status records.


## 2026-12-11 — CI failure debugger hardening

- Added explicit `synthetic_test_failure` classification for deliberate CI self-test markers and known synthetic fixture paths.
- Prevented intentional synthetic failures from being retried as infrastructure or dispatched to the optional repair agent.
- Added regression tests for single-job and multi-job precedence.
- Exact-head validation is pending.


## 2026-12-11 — Scientific assurance layer

- Added content-addressed reproducibility manifests with prompt hashes, model metadata, source/evidence hashes and configuration metadata.
- Added deterministic provenance validation, causal abstention policy, domain-specific appraisal validation and estimand alignment.
- Added DOI-grouped held-out split assignment/leakage audit and independent reviewer adjudication helpers.
- Added adjudicated-only classification, grounding, false causal-upgrade and optional calibration metrics.
- Added the Scientific Assurance Streamlit page and framework documentation. Exact-head validation pending; scientific accuracy remains unvalidated.


## 2026-12-11 — Assurance workflow integration

- Wired deterministic provenance/abstention policy into the uploaded-PDF causal workflow.
- Distinguished full-text availability from human full-text/limitations review.
- Added frozen DOI split-manifest validation and a minimum two-reviewer condition for held-out scientific acceptance eligibility.
- Added domain-specific appraisal validation to the Scientific Assurance workspace.


## 2026-12-11 — Assurance integration hardening

- Added mandatory source SHA-256 validation and optional character-offset checks.
- Made malformed claim objects and incomplete Gatekeeper assessments fail closed.
- Added claim-level deterministic assurance display to uploaded-PDF causal workflow.
- Added reviewer-entered estimand-level alignment to Evidence Lab cross-study comparison.


## 2026-12-11 — Scientific benchmark integrity

- Reject malformed DOI identifiers before held-out split assignment.
- Record reviewer qualification, independence and conflict-of-interest disclosure attestations.
- Require a distinct attested third reviewer to resolve disagreement.
- Gate scientific acceptance eligibility on complete reviewer attestations for every held-out real-paper case.


## 2026-12-11 — Scientific acceptance integrity gates

- Validate benchmark case evidence IDs, exact quotes, SHA-256 and page locators against supplied source records.
- Require frozen DOI-held-out test membership, real adjudication, reviewer qualification/independence/COI attestations, reviewer agreement reporting and complete calibration inputs before scientific acceptance eligibility.
- Support pairwise reviewer agreement reporting when multiple reviewer pairs overlap.


## 2026-12-11 — DOI-bound evidence provenance

- Bind each real-paper benchmark case to source passages carrying the same canonical DOI.
- Reject evidence with missing or mismatched source DOI even when quote and hash match.


## 2026-12-11 — Test harness symbol correction

- Corrected the scientific assurance test import from `validate_reproducibility_manifest` to the implemented `verify_reproducibility_manifest`.
- Root cause was test collection wiring, not a runtime/application defect.
- New exact-head full regression pending.


## 2026-12-11 — Gatekeeper test fixture correction

- Corrected hedged/negated tests to supply all required Gatekeeper boolean flags.
- Preserved fail-closed behavior for incomplete Gatekeeper assessments.
- Corrected benchmark UI examples to include DOI-bound source evidence and case-level evidence fields.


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

## 2026-12-12 — scientific adjudication dataset workflow

- Added DOI-held-out split freezing bound to case membership and evidence-source SHA-256.
- Added blind reviewer packet export that omits system predictions and confidence.
- Added strict review intake, two-reviewer/third-reviewer rules, source provenance checks and complete test-case adjudication gate.
- Included third-reviewer-resolved cases in scientific metrics.
- Added empty reviewer/adjudication templates and operating documentation. No real cases or human labels were fabricated.
- Added content-addressed model/prompt/config/software/code-revision/seed metadata to the scientific evaluation outputs.

## Release history (condensed)
The separate release notes and one-off build/QA reports were folded into this list. Their full text is in Git history: `git log --diff-filter=D --name-only`.

### Release 0.1.0 — Independent Integrated Research Workspace
- Persistent Saved Papers library in the main application.
- Research Map tab integrated into the main application with saved-paper roots, nested research directions, nested explorations, PRI imports under selected parents, status management, history and exports.
- Citation Integrity batch verification integrated into the workspace.
- Citation-context extraction with explicit heuristic-candidate labels.
- Claim-evidence adjudication workflow with evidence-ID validation and safe abstention by default; optional OpenAI-compatible model adapter.
- DOI-based Crossref/OpenAlex retraction and correction metadata lookup.
- Full-text PDF extraction and evidence retrieval retained from the existing Advanced Search module.

### Historical v2.5.0-dev — initial research dimensions increment
This file records the initial v2.5.0 development increment. The current development build is v2.5.1-dev; see the v2.5.1-dev entry below.

### v2.5.1-dev — Breadth-controlled retrieval and tiered relevance
- Two topic-anchored query variants per research dimension.
- Dedicated 11-dimension sycophancy taxonomy; generic 11-dimension framework for other research topics.
- Explicit tiered result ordering: direct/core, adjacent/supporting, screened-out.
- Citation counts cannot override relevance tiers; discovery provenance does not add relevance points.
- UI separates core, supporting and screened-out results.
- Existing OpenAlex backward/forward citation discovery and optional local semantic/cross-encoder scoring are surfaced as independent retrieval capabilities.
- Formal retrieval and ranking policy added.

### v2.6.0-dev — Advanced Search / Multi-Perspective Intent Alignment
- Added an optional Advanced Search panel, separate from the standard search page and ranking.
- Added independent Evaluation 1 and Evaluation 2 for alternative user interpretations.
- Added extractive candidate research-question generation from available title/abstract/full-text/methods/findings text.
- Added evidence-unit provenance and separate semantic, conceptual, intent, and relationship diagnostic scores.
- Added up to eight user-entered additional retrieval queries as separate branches.
- Added a separate advanced ranking that preserves the original relevance tier and score.
- Added JSON export of advanced alignment reports.
- Current offline question generation and scores are deterministic heuristics, not LLM judgments or calibrated probabilities.

### v2.6.1-dev — Evidence-grounded Advanced Search foundation
- Page-aware PDF extraction via PyMuPDF with pypdf fallback.
- Overlapping paragraph-oriented chunks with stable evidence IDs and source/page/character provenance.
- Local candidate passage retrieval using sentence-transformers embeddings when installed; optional FAISS inner-product indexing; TF-IDF cosine fallback otherwise.
- Advanced Search PDF upload and independent candidate passage retrieval for the standard question and each user interpretation.
- Provider-neutral model analysis adapter contract, prompt construction, strict output validation, and evidence-ID citation checks.
- Explicit separation between retrieval similarity and evidence support/contradiction.

### v2.6.2-dev — Proactive Research Recommendations
- Adds corpus-derived research-direction recommendations after the initial search.
- Recommendations include training/alignment, methodology/measurement, prevention, guardrails/robustness, mechanisms/triggers, contradictions/gaps and human–AI effects.
- Every suggestion includes corpus coverage, matched concepts, supporting paper references and proposed follow-up queries.
- Sparse coverage is labelled possible undercoverage, never a proven field-wide research gap.
- Users can opt into a selected direction; each selected direction runs as an independent retrieval branch and separate ranking.
- Standard search records, scores and ranking remain unchanged.
- Branch ranking preserves strict relevance tiers first, then dimension fit, then original relevance score.
- Current recommendation inference is deterministic corpus profiling, not LLM-generated analysis. Model-backed synthesis remains a future adapter and must cite the corpus evidence.

### v2.6.3-dev
- Corrected stale app caption and serialized engine version metadata.
- Repaired zero-overlap failure in pushback interpretation matching with explicit concept-normalized lexical groups.
- Added regression tests for both user interpretations.
- Added a 100-topic synthetic generic-query smoke suite and retained the separate 100 x 100 same-topic synthetic stress test.
- Prepared a 20-prompt benchmark (two prompts under each of the ten topic titles) and a human/two-LLM validation template.
- Added a validation/gap report. Live scholarly provider retrieval and browser UI testing remain unverified in this runtime.
- Frozen v2.4.1 core remains unchanged.

### v2.6.4-dev — Large-scale baseline harness
- Added a resumable 100-topic standard-search runner with per-topic and aggregate JSON/CSV exports.
- Added DOI registry audit output that is separate from ranking and never silently drops papers.
- Added blind human adjudication sheets with no automatically generated gold labels.
- Added provider/capability/error provenance and isolated topic failures.
- Added protocol defining the user's 100-topic baseline, 500 PRI cases and 500 IASR cases.
- Added tests for topic manifest integrity, stable blind IDs and export provenance.
- Frozen core v2.4.1 was not modified.

### v2.6.5-dev — PRI + IASR tester package
- Consolidates PRI research-direction recommendations and IASR paper-to-intent analysis in one Streamlit app.
- Adds a direct PRI JSON export.
- Adds an IASR JSON report and flat evidence-review CSV export.
- Updates the app identity and labels to name PRI and IASR explicitly.
- Adds an external tester guide and Streamlit Community Cloud deployment guide.
- Adds a minimal Streamlit server configuration.
- Existing standard search and ranking remain independent of PRI/IASR branches.

### v2.6.5-dev1 — Validation 1.3
- Fixed clean-checkout pytest import configuration.
- Hardened citation graph identifier normalization and reference input parsing.
- Corrected graph coverage diagnostics for duplicate records, duplicate references, self-citations and unresolved external references.
- Optimized bibliographic coupling using an inverted reference index.
- Hardened Graphviz string escaping in the Citation Network UI.
- Versioned citation graph output schema as 1.1.
- Added regression coverage for the defects above.
- Re-ran full tests, compilation, synthetic stress and import/CLI smoke checks.

### v2.6.5.dev2 — Validation 1.4
- Added scalable two-tier citation-link validation (HTTP prefilter + Playwright browser fetch and navigation).
- Added Chromium, WebKit, Firefox and Microsoft Edge channel targets.
- Added explicit allowlist, HTTPS-only, redirect and public-IP safety controls.
- Added systematic-review protocol, dual-screening and PRISMA arithmetic validation.
- Added descriptive dataset representation and missingness audit.
- Added Streamlit panels and `sycophancy-link-audit` CLI.
- Regression suite: 237 passed; wheel build and module inclusion verified.
- Browser binaries and Streamlit unavailable in build environment; live browser/UI checks remain outstanding.

### Autonomous Research Cycle v1.0 — Build and validation
- Prompt-driven research-to-release orchestrator.
- OpenAlex and Crossref metadata research adapters.
- Optional Semantic Scholar adapter.
- Provider-level status and raw literature evidence ledger.
- Metadata validation and research-gap/implementation report.
- Isolated workspace copy for coding-agent changes.
- Optional local coding-agent CLI adapter through RESEARCH_AGENT_COMMAND.
- Regression and benchmark gates.
- Local release-candidate packaging with SHA-256 manifest.
- Release policy blocks public deployment and automatic merge by default.
- Control Center action `cycle` and menu option 9.

### Research Disagreement Validation 1.1
- Approximate independent-effect difference testing using 95% CIs, with explicit abstention for dependent estimates or mismatched metrics.
- Benjamini-Hochberg p-value adjustment across the 30 Many Labs 2 effect comparisons.
- Reproducible article licence and selected full-text ingestion audit for Ibrahim et al. (2026), Nature, DOI 10.1038/s41586-026-10410-0.
- Article page provenance fixture and audit JSON output.
- Regression tests for CC BY 4.0 detection, third-party rights review, open-access-without-licence hold, page provenance, statistical assumptions and citation intelligence.
