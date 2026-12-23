# Handoff — Phase 1.4 Access-aware Evidence and Research Currency

> Historical Phase 1.4 handoff and validation details are retained below. Current source handoff and security remediation results are recorded at the end of this file and in `TEST_EVIDENCE.md`.

## Release
- Build: Research Workspace Phase 1.4
- Based on the independently audited Phase 1.3.1 source tree.
- New modules: `access_resolver.py`, `hierarchical_evidence.py`, `research_currency.py`.
- Application: new Access & Evidence page; paper cards show access and methodological-assessment states; Research Map has DOI publication-status checks.
- Scheduled runner: bounded Crossref/OpenAlex checks for up to 50 saved DOI papers per project run.

## Validation performed
- `python -m compileall -q app.py api_server.py mcp_server.py src scripts tests`: passed.
- `pytest -q`: 355 passed.
- Tests cover DOI normalization, mocked provider responses, OA location semantics, page-level multi-document evidence, coverage, no automatic contradiction/consensus inference, quote/ID validation, Crossref update signals, access-vs-methodology separation, UI wiring and scheduled monitor wiring.
- Release ZIP integrity and SHA-256 are recorded in `reports/PHASE_1_4_COMPLETION_REPORT.md`.

## Current limitations
- Outbound DNS in the build environment cannot resolve OpenAlex, Crossref or Europe PMC; provider behaviour is validated with deterministic mocks, not live endpoint calls.
- Streamlit is not installed in this build environment; interactive browser testing has not run.
- Native macOS and Windows launcher execution has not been performed.
- Full-text access resolution discovers lawful locations; it does not bypass authentication or download arbitrary publisher content.
- Hierarchical map stage is lexical candidate retrieval; semantic recall is not guaranteed.
- Optional model synthesis requires user-configured HTTPS endpoint credentials. Quote/ID checks prove provenance, not scientific correctness.
- Currency checks use Crossref/OpenAlex metadata; complete publisher notices and real-time detection are not guaranteed.

## Next external validation
Run on a network-enabled Mac/Windows environment, configure optional model credentials, and use a curated set of real papers with known OA/paywall states, corrections/retractions and expert-labelled relevant passages.

## Phase 1.4.1 handoff

The Phase 1.4 codebase received a further engineering pass. Workspace JSON read-modify-write operations are now guarded by a cross-process `filelock`, and backups omit internal lock files. PubMed E-utilities checks were added to the DOI currency workflow to identify linked correction/retraction notices and publication-type signals. The full suite passed 360 tests after the changes. Remaining G-08 and G-10 entries are explicit security/deployment architecture boundaries, not hidden local feature placeholders: no arbitrary public URL audit endpoint is supported, and the product remains a local single-user workspace rather than a hosted multi-tenant service.

## Source handoff and integrity remediation

- Handoff branch: `engineering/source-integrity-remediation` (source remediation only; not full project completion).
- The initial local import contained 385 non-Git files. The application package under `src/sycophancy_search/`, application/service entry points, tests, source documentation, configuration and validation records are the reviewed source handoff. Existing data, fixtures and reports are retained.
- GitHub handoff includes source and documentation; generated `build/`, egg-info, caches, local logs, environment files and credentials are excluded. `src/sycophancy_search/` is authoritative; the pre-existing `build/lib/` copy was stale in three modules and is not source-of-truth.
- Autonomous copies omit environment/secrets and common credential files. Configured child commands use shell-free argv and a credential-free allowlisted environment; this does not sandbox the process from host files allowed by OS permissions.
- Setup instructions install the project editable with `.[app]`, then add the broader `requirements.txt`; both macOS launchers are executable and macOS/Windows launcher commands use editable installation.
- Current verification: 11 focused security/packaging test functions passed through a standard-library harness; 126 non-generated Python files parsed; package import graph, pyproject TOML, launcher shell syntax, ignore behavior and credential-literal scan checked. Full pytest suite was attempted but could not start because pytest is not installed; Streamlit and other runtime dependencies are also unavailable. See `TEST_EVIDENCE.md` for exact scope.
- Native macOS/Windows launch, installed application execution, live provider/model tests, and untrusted-agent OS sandboxing remain external/open work. This handoff does not complete the full Research Workspace engineering project.

## Issue #4 engineering continuation — 2026-11-29

- Continued from `engineering/codex-backlog-handoff` at the repository's existing commit; did not repeat or rewrite source handoff history.
- Security changes: outbound generic link checks fail closed without `PUBLIC_EGRESS_PROXY`; redirects are manually revalidated. Autonomous agents, tests and benchmarks require a no-network Docker/Podman container and isolated workspace mount; the host fallback is removed. `.env.example` is preserved in workspace copies. Provider diagnostics redact sensitive query values.
- IASR/PRI changes: evidence units have stable IDs and available locators; model responses must cite exact supplied text; PRI rejects explicit unsupported novelty/field-absence claims. The deterministic IASR remains lexical and uncalibrated; these controls do not establish scientific support.
- Benchmark: explicit labels are required for relevance metrics; bad/conflicting labels are excluded and DOI URLs normalize. Real fixture inventory found 57 Engine, 50 Consensus and 133 Scopus rows plus 131 blind-review records, all unreviewed. There is no expert ground truth for relevance evaluation; vendor prior labels are not presented as validation.
- UI integration: Streamlit AppTest covered eight sections in a temporary copy with no `.env`. Browser E2E was not run because Playwright Chromium is not installed. No provider/model API, paid workflow or production action was used.
- Exact regression commands and results, synthetic versus corpus checks, and blockers are recorded in `TEST_EVIDENCE.md`. PyMuPDF, Docker/Podman, browser runtime, expert labels, verified proxy policy and live-provider access remain blockers for their respective validation layers.
- Delivery: commits and a reviewable pull request must be created from `engineering/codex-backlog-handoff` against `engineering/cloud-autonomous-build-runner`; do not merge or deploy. The coding environment is local macOS, not Codex Cloud.

## PR #5 continuation — evidence identity validation (2026-11-30)

- Continued on the current PR #5 head (`engineering/codex-backlog-handoff`) after fast-forwarding the local checkout; existing work and branch history were preserved.
- Claim assessment, scientific extraction, IASR and PRI now fail closed on ambiguous duplicate identifiers before model calls. Blank passages are excluded from claim verification, and a zero candidate limit no longer returns one passage.
- Backup restore preflights CRCs and rejects duplicate or non-portable paths before filesystem writes, preventing a late archive error from leaving a partial restore.
- Exact tests and limitations are recorded in `TEST_EVIDENCE.md`. External scientific validation, browser E2E without a local Chromium binary, and local PyMuPDF-dependent execution remain separate from passing deterministic software tests.
- Synthetic stress checks scored 10,000 records over 100 corpora without failures, and all 100 generated topic anchors passed. These are performance/smoke checks, not live retrieval or scientific validation.

## PR #5 independent pre-merge audit continuation (2026-11-30)

Audit fixes currently on `engineering/codex-backlog-handoff`: title-only evidence excluded from model-assisted PRI/IASR grounding; common DOI/OpenAlex aliases canonicalized for duplicate detection; backup symlinks refused; restore path collision/portability and pre-write destination checks strengthened. Local deterministic run: **406 passed, 1 skipped, 4 deselected** when excluding two loopback API tests blocked by the local socket sandbox and two PyMuPDF tests blocked by missing optional `fitz`. Full suite: **406 passed, 1 skipped, 4 failed** for the two sandbox-denied loopback binds and two unavailable PyMuPDF (`fitz`) cases; rerunning the API file outside the sandbox gave **2 passed**. An exclusion run yielded **406 passed, 1 skipped, 4 deselected**. Compileall, diff check and offline wheel build passed. The earlier 405-test CI predates the audit fixes. GitHub Actions runs 46482188482 (audited implementation) and 46482853570 (final branch head) each passed all 411 tests on Python 3.11/3.12/3.13 and built wheels. Remaining external security, scientific and platform checks are documented in `TEST_EVIDENCE.md`; keep PR #5 in draft and do not merge/deploy.

## Phase 2 independent validation continuation (2026-11-30)

Managed egress enforcement is implemented across outbound application clients and partially verified with controlled local proxy TCP tests. Full local suite with loopback access, after installing the declared PyMuPDF dependency: **425 passed, 1 skipped** (managed Chromium missing). Focused managed-egress/provider/citation/model/access-currency set: **113 passed, 2 skipped, 1 deselected**; `tests/test_secure_egress.py`: **8 passed** with loopback access. Local Streamlit UI smoke showed Research Workspace and Access & Evidence resolver. GitHub Actions run [46497006032](https://github.com/Gagan71-71/Project/actions/runs/46497006032) passed all 426 tests on Python 3.11/3.12/3.13 and completed compile/package and wheel builds; browser runtime smoke passed in CI. See `TEST_EVIDENCE.md` for initial dependency failures and limits. Maintain draft status; do not merge/deploy.

## QA / integration / release handoff — 2026-12-01

- Branch: `automation/qa-release`; draft PR #8 targets `engineering/codex-backlog-handoff`.
- The benchmark harness accepts fixture input/output directories and stays offline unless `--live` is explicitly selected. Synthetic tests verify output schema/counts and that fixture source files remain unchanged.
- Playwright now drives the actual Streamlit app through all eight navigation sections, creates a project, verifies persistence after reload, downloads/parses its JSON export, and opens Research Map. This avoids provider/model calls.
- CI keeps `contents: read` permissions, tests Python 3.11/3.12/3.13, uploads JUnit/wheel artifacts for seven days, and verifies the built wheel from an isolated target directory.
- CI run 46589602502 on commit daa09a2d25da5dbccc7e05621746345da2d82a77 completed successfully. All three Python jobs passed all 441 tests; compileall, wheel build, archive validation, isolated target installation, import, both console entry points and licensing package data passed. The job logs and uploaded artifacts were inspected.
- The bounded browser smoke does not close G-28 or establish full upload/evidence/recovery, WebKit, native macOS/Windows, live-provider/model, container-runtime or expert-science acceptance. Do not merge or deploy.


## Unified release candidate — 2026-12-01

- Integration branch: integration/release-candidate-2026-12-01.
- Integrated QA foundation, security hardening, research-intelligence integrity work and evidence provenance bundle work without merging to main.
- Added Chromium/WebKit E2E harness and separate browser workflow, with all eight sections, PDF extraction, persistence/restart, backup/restore and malicious archive checks.
- Fixed the research-map backup omission by placing maps under the workspace root and allowing the dedicated root in secure restore validation. Removed the strict expected-failure marker and added required unit/E2E coverage.
- Added storage-layer case-insensitive project-name uniqueness.
- Wired evidence bundle export/import into the Projects UI and added a browser E2E round trip.
- Final integration CI and PR review are still required. The prior Agent 3 final run passed Chromium and WebKit 24/1-xfail each; that was pre-integration evidence. Native macOS/Windows, live provider/model, OCR corpus, real egress gateway, Docker/Podman runtime and independent expert gold validation remain external.


## Final handoff — 2026-12-01

- Release candidate branch: integration/release-candidate-2026-12-01.
- Release PR: https://github.com/Gagan71-71/Project/pull/11 (open against main).
- Research Workspace CI: run 46747915444 — 738 passed, 27 skipped on Python 3.11/3.12/3.13.
- Security Platform CI: run 46747915501 — 739 passed, 26 skipped on Python 3.11/3.12/3.13.
- Browser E2E: run 46747900942 — 26 Chromium passed and 26 WebKit passed.
- Agent PRs #6, #7, #8 and #9 were integrated. Agent PR #10 was closed as superseded after its changes were integrated manually and improved; PR #11 contains the consolidated release candidate.
- Automated engineering work is complete for the local single-user evaluation scope. No merge to main or deployment occurred.
- External validation still required: live providers/models via configured public egress proxy, independent expert gold labels, representative scanned-PDF/OCR corpus, native macOS/Windows, Firefox, near-200 MB uploads, concurrency, production DNS/IP pinning and Docker/Podman runtime.


## Follow-on integration handoff — 2026-12-01

- Stable parent release candidate: `integration/release-candidate-2026-12-01` at `82ecf37928a16483e4e05782f439537033c7144d`; its Research Workspace, Security Platform and Chromium/WebKit CI runs are green.
- Follow-on branch: `automation/release-integration-2026-12-01`, head `92b581a6e058e4854b7cff087b5ef7d49f7cfb99`.
- Validation PR: https://github.com/Gagan71-71/Project/pull/15 (draft, not merged).
- This branch contains the newer provider cache hardening, prepared-authority equality check, evidence provenance validation and focused regression tests. Security review and all persistent status records were updated.
- Draft PRs #12 and #13 were closed as superseded after their distinct changes were carried into the integration branch. PR #14 was closed and replaced by PR #15.
- Combined-head GitHub Actions runs #46756574094, #46756574101, #46756720950, #46756720953 and #46756720965 report failures, but job-step lists are empty, log downloads return BlobNotFound and artifacts are absent. Retrying did not restore logs. The integration delta is not verified; do not merge it until execution evidence becomes available and tests pass.
- No merge to main, deployment or auto-merge occurred.


## PR #15 CI remediation handoff — 2026-12-02

- Workflow source inspection found the Research Workspace and Security Platform Python matrices had been moved to a self-hosted macOS ARM64 runner with Homebrew-based Python setup. The failed run APIs exposed empty job steps and log downloads returned BlobNotFound; the exact runtime failure could not be determined.
- Both full Python matrices have been returned to GitHub-hosted Ubuntu runners. Security Platform CI now adds a dedicated GitHub-hosted macOS 14 Python 3.12 job for the descriptor and provider-cache regression files.
- This separates reliable cross-version CI from focused macOS platform validation. New workflow results remain pending. Do not merge PR #15 until Research Workspace CI, Security Platform CI (including macOS), and Browser E2E complete with inspectable passing evidence.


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


## CI recovery update — 2026-12-03
- Latest examined PR head `60b07426d49d99af7db457ea6db9df315d469bca` had Security Platform CI run `47027845273` fail on Python 3.11/3.12/3.13: 767 passed, 1 failed, 27 skipped, 33 subtests passed per environment.
- Failure: `test_timed_out_container_is_killed_and_cleanup_is_verified` detected that timeout cleanup subprocess calls omitted `pass_fds` while using `/dev/fd/N` as cwd. The private directory descriptor was opened close-on-exec and was not inherited by cleanup commands.
- Fix: `_runtime_cli` now explicitly inherits the numeric descriptor for an exact `/dev/fd/N` cwd. Existing regression assertions cover the run/inspect/kill subprocess path.
- Research Workspace CI on this head was cancelled/queued during concurrency replacement; Browser E2E remained queued. No complete green validation exists. Re-run all required checks on the corrected head before release.


## Causal study-level synthesis continuation — 2026-12-09

- Feature branch: `feature/causal-study-level-synthesis` (based on the causal retrieval first-slice branch, including merged PDF integration PR #24).
- Added `synthesize_study_findings` and six deterministic tests. The implementation collapses repeated records within a study, preserves within-study directional disagreement as mixed, excludes shared known cohorts from independent comparisons, and abstains from confirmed independence when cohort IDs are missing.
- CI and integration validation are pending. The API is not yet wired into the user-facing study-comparison/report flow. No real-paper scientific validation is claimed.
- Next bounded work: integrate this API into the existing study-disagreement workflow, then implement design-specific appraisal and DOI-held-out adjudicated benchmark harness.


## Study-level synthesis CI evidence — 2026-12-09

- PR #25 head `0dab93b2be8c3edb1c658ffafd7ae17e7539a5fb` passed [Research Workspace CI run 48417363835](https://github.com/Gagan71-71/Project/actions/runs/48417363835).
- Focused causal suite: 43 passed. Full regression: 807 passed, 27 skipped, 1 warning on each of Python 3.11, 3.12 and 3.13. Compile/package checks, wheel build and isolated wheel-install smoke passed on all three versions.
- Three version-specific evidence artifacts were uploaded; expiration is 2026-12-16.
- Continue with user-facing study-comparison integration and design-specific appraisal. Do not describe cohort IDs as proof of non-overlap; unknown identity remains non-independent/unverified. Real-world causal accuracy remains unvalidated pending DOI-held-out independent expert adjudication.

## PR #25 continuation — Evidence Lab integration and appraisal routing (2026-12-09)

- Branch: feature/causal-study-level-synthesis; PR #25 remains draft/open and is not merged.
- Integrated reviewer-confirmed study-level synthesis into Evidence Lab, including PDF-digest-derived default study identity, editable cohort ID and finding direction, JSON export and project artifact persistence.
- Added extraction mapping and input validation. Unknown fields remain unknown; effect direction is not model-inferred.
- Added framework routing to RoB 2 / ROBINS-I only for supported intervention-effect designs. This is guidance selection, not an automated appraisal.
- Current-head CI must pass before treating these latest changes as validated. The earlier 807-test/43-focused-test green run belongs to the prior PR head.
- Remaining: cohort overlap resolution, complete human appraisal workflows, broader design coverage, effect-size/heterogeneity synthesis, user-facing multi-study corpus workflow and expert-adjudicated real-paper validation.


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


## Causal relationship search workflow — 2026-12-09

1. Open New Research and enter a directional question such as “Does caffeine cause insomnia?”
2. Run the search. It only searches and ranks papers.
3. For a causal answer, press Run NeuroSync deeper analysis above the results. NeuroSync uses Claude Code (subscription) and judges the search's papers together with its own targeted search. Its second check can be switched off under Developer options.
4. Read the verdict, direction, certainty and evidence statements above the results.
5. Expand a paper to see whether NeuroSync used it, compared it or only read it. Papers only the engine found are labelled CAUSAL ENGINE; they get the same identity and licence checks and stay listed with a warning if they fail.
6. Save individual papers or the full search to a project to preserve the reading.

The reading is abstract-only and is not independent expert validation. Single-paper PDF extraction is on Extract & Examine Evidence, under the Single paper tab.


For uploaded PDFs, the causal extraction action runs both exact-quote extraction and the separate Gatekeeper pass. Inspect the Gatekeeper status and reasoning for each claim. The UI separates quote-validated claims from Gatekeeper-reviewed claims; neither status substitutes for independent expert validation.


If a paper contains both forward and reverse Gatekeeper-reviewed claims, the result is marked mixed-directional evidence and receives no directional boost or penalty. Review both source quotations rather than treating the paper as support for one direction.

## Autonomous QA, parallel CI and event-driven debugging — 2026-12-09

State: implemented and live-tested on self-test branches; **not yet active on `main`**.
Activation (owner):
1. Review and merge the main PR (QA, debugger, repair agent). This installs the 30-minute schedule and the `workflow_run` debugger; both only run from `main`.
2. Merge this PR #34 update (or keep it unmerged — the schedule tests this branch by default).
3. After PR #34 merges: set repository variable `QA_TARGET_BRANCH=feature/causal-evidence-intelligence-2026-12-08`.
4. Optional repair agent: add secret `ANTHROPIC_API_KEY` (Settings → Secrets and variables → Actions) and variable `ENABLE_CLAUDE_REPAIR=true`. Optional `CLAUDE_REPAIR_DAILY_CAP` (default 3). Without these, everything except repair runs.
5. Close superseded PR #29 and the self-test PR #37; delete `feature/qa-selftest-*` branches.
6. Confirm the first `schedule` QA run and that a failure opens a `ci-incident` issue automatically.

## 2026-12-10 handoff — causal graph V1
- Review PR #45: https://github.com/Gagan71-71/Project/pull/45
- Branch: `feature/causal-graph-v1-2026-12-10`.
- Main implementation: `src/sycophancy_search/causal_graph.py`.
- Integration: `src/sycophancy_search/causal_ingestion.py` and uploaded-PDF section of `app.py`.
- Validation: inspect latest PR #45 head checks and resolve any failures before marking software acceptance complete.
- Do not merge or deploy without explicit authorization.
- Scientific validation, formal meta-analysis, full appraisal instruments, cohort resolution and production readiness remain open.


## Formidable CI classifier repair — 2026-12-11

A dedicated `synthetic_test_failure` category now handles deliberate CI self-test assertions. It is checked before network and generic assertion rules, wins over transient-looking failures in multi-job aggregation, and is not eligible for retry or automated repair. Regression tests cover the observed Issue #40 false-positive and precedence cases.

**Handoff status:** isolated implementation and documentation are committed; final exact-head CI evidence is pending. Do not merge or deploy based on this handoff alone. Scientific acceptance remains independent DOI-held-out expert adjudication, real-paper citation/evidence checks, calibration and accuracy reporting.


## Scientific assurance implementation handoff — 2026-12-11

Branch: `feature/formidable-scientific-assurance-2026-12-11`  
Parent: passing PR #49 candidate SHA `fc9e8637004fa17dda70f569dcfc3cb05c9c5e05`.

New module: `src/sycophancy_search/scientific_assurance.py`. New UI: Scientific Assurance page. New tests: `tests/test_scientific_assurance.py` plus navigation coverage. Design rationale and literature references: `docs/SCIENTIFIC_ASSURANCE_FRAMEWORK.md`.

Implemented seven capabilities: evidence integrity; causal discrimination; cross-study estimand alignment; explicit abstention; reproducibility manifests; engineering/CI traceability; DOI-held-out expert-benchmark support. Exact-head CI validation is pending. Do not merge/deploy based on the parent candidate's green runs. Scientific acceptance remains open until qualified independent reviewers adjudicate a frozen DOI-held-out real-paper set, evidence/citations are checked, and calibration/accuracy results are reported.


## Scientific assurance integration refinement — 2026-12-11

The uploaded-PDF causal display now runs deterministic provenance/policy checks. The Scientific Assurance workspace now validates domain appraisal records and supports DOI split manifest-gated evaluation. A benchmark result is marked scientific-acceptance eligible only when all included cases are real-adjudicated, DOI identities belong to the supplied frozen test split and at least two reviewers are recorded per case. Human review remains separate from model Gatekeeper review. Exact-head CI is pending.


## Final feature head and validation note — 2026-12-11

Current branch: `feature/formidable-scientific-assurance-2026-12-11`; current head: `091711c0010f372b7e958a996e58120c8b397f9b`; PR #50 stacked on PR #49/#45. Uploaded-PDF claim assurance is wired into the UI; Evidence Lab now includes reviewer-entered estimand alignment; benchmark eligibility requires frozen DOI test membership and two-reviewer records; source hashes and optional offsets are validated. Exact-head run [48701205304](https://github.com/Gagan71-71/Project/actions/runs/48701205304) is pending. Older runs from earlier heads were superseded/cancelled and are not current evidence. No merge/deploy.


## DOI and independent reviewer safeguards — 2026-12-11

The DOI split service rejects malformed DOI strings and checks canonical DOI leakage. Reviewer adjudication records qualification, independence and conflict-of-interest disclosure attestations; disagreements require a distinct attested third reviewer. Scientific acceptance eligibility is gated on all real-adjudicated test cases being in the frozen DOI test split and having at least two reviewers with these attestations. The app records attestations but does not externally authenticate reviewer identity or credentials. Latest code/documentation commits require fresh exact-head CI; do not reuse earlier candidate runs.


## Final scientific acceptance gate — 2026-12-11

Benchmark evaluation now validates every case's evidence ID, exact quote, SHA-256 and page locator against supplied source passage records. Scientific acceptance requires real-adjudicated labels, frozen DOI test membership, at least two reviewers with qualification/independence/COI attestations, reviewer agreement reporting, and complete probability-like confidence coverage for calibration. Missing any gate leaves the result at pilot/non-accepted. Reviewer attestations are declarations, not external identity verification. Exact-head CI is pending; no merge/deploy.


## DOI source binding — 2026-12-11

The benchmark source record must carry the same canonical DOI as the test case. Missing/mismatched source DOI fails grounding and scientific acceptance, even if text/quote/hash otherwise match.


## Test import repair handoff — 2026-12-11

The first full matrix attempt failed during collection in Python 3.11 and 3.12: `tests/test_scientific_assurance.py` imported `validate_reproducibility_manifest`, but the implemented verifier is `verify_reproducibility_manifest`. Fixed the import and usages in commit `643eb317d16e3a5a538b990f7465623982ce1799`. This is a test harness naming defect, not an application regression. Await fresh focused and full exact-head CI before acceptance.


## Gatekeeper fixture repair handoff — 2026-12-11

The Python 3.13 run failed two parametrized tests because hedged/negated fixture dictionaries omitted required Gatekeeper flags. The policy correctly returned pending_review for incomplete assessments. Updated fixtures in `5d42c22078118363be640157d123f4c2f3e547a8`; kept the regression that rejects incomplete flags. Updated benchmark UI placeholders to include source DOI, evidence ID, exact quote, SHA-256, page and confidence. Await fresh exact-head CI.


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

## 2026-12-12 — scientific dataset handoff

1. Populate controlled cases.jsonl and evidence.jsonl with genuine source-grounded records. Do not label synthetic examples as real.
2. Run the freeze command once before model evaluation and archive the DOI split manifest.
3. Export the blinded test packet and distribute separate copies to two independent qualified reviewers.
4. Collect completed reviews.csv; obtain a distinct third reviewer for every disagreement and complete adjudications.csv.
5. Run the evaluate command with the actual model-run start timestamp. Review unresolved cases, coverage, provenance, agreement, per-class metrics and calibration.
6. Scientific acceptance remains blocked until all test cases are adjudicated and reviewer qualifications/COI are independently verified.
7. Supply the model ID, exact config file, exact prompt file, full code commit SHA, research question and random seed to the evaluation command; verify the generated reproducibility manifest hashes match the run artifacts.

## 2026-12-23 — LightGBM removed, paper-tree adjudicator

See the CHANGELOG entry. Open: measure `causal_adjudicator` on labelled abstracts; it reads only sentences that contain a causal term plus a following "This ..." sentence, so a result stated elsewhere shows no direction or size. `experiments/` and its workflows are a separate code-retrieval study and were left alone.
