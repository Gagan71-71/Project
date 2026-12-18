# Implementation Status — Independent Audit

**Target:** Phase 1.3 Integrated Release ZIP, SHA-256 `d025b0c9cdc54d34c057f762393ae256eeaf05e5ffa04a6f5d6799a472fd8964`.

> This file preserves prior phase status and validation history. The source handoff work below records this remediation only; it is not a declaration that the full Research Workspace project is complete.

> Superseded for the current programme (2026-12-17): where entries below list human adjudication, expert review or human labels as outstanding, that is no longer a required gate. Comparative evaluation uses blinded LLM adjudication (`LLM_JUDGED`), which has not yet been run; see `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`.

| Area | Code-level status | Evidence / limitation |
|---|---|---|
| Scholarly discovery | Implemented | Provider modules and regression tests; live provider calls not validated in this environment |
| IASR | Implemented baseline + model-assisted path | Tests exist; scores are not calibrated and expert relevance evaluation is outstanding |
| PRI | Implemented baseline + model-assisted path | Corpus-grounded candidate directions; no proof of field-wide gaps or novelty |
| PDF extraction | Implemented | Synthetic PDF tests; scanned-PDF OCR accuracy not established |
| Claim/study extraction | Implemented model adapter and quote-ID validation | Live model accuracy and expert review outstanding |
| Evidence assessment | Implemented adapter with abstention | Scientific support accuracy not independently established |
| Contradiction investigation | Implemented deterministic and model-assisted paths | Requires real paired-paper expert benchmark |
| Systematic review | Implemented workflow primitives | Multi-reviewer operational usability and benchmark accuracy not established |
| Projects/chats | Implemented local persistence | Single-user local store; concurrency/multi-user operation not certified |
| Citation graph/monitoring | Implemented provider refresh and snapshots | Provider coverage incomplete; missing records are not retractions |
| Roadmap | Implemented deterministic and model-assisted placement/export | Not a manuscript/media generator |
| REST/MCP | Implemented local interfaces | Protocol/client integration and live model use need external client testing |
| Backup/restore | Implemented guarded ZIP workflow | Recovery tested synthetically; cross-OS recovery not tested |
| macOS/Windows launch | Scripts present | Native execution not performed |
| Interactive UI | Not validated | Streamlit unavailable in audit runtime; browser E2E not run |

## Audit remediation applied
- Added strict generated-ID validation for project and chat file access.
- Validated project existence before storing uploaded document bytes or linking a chat.
- Added regression tests for path traversal via store and REST API.
- Aligned Python minimum and Streamlit version declarations between launcher and `pyproject.toml`.
- Removed the private reviewer unblinding key from the distributable package; retained it outside the release archive for controlled benchmark administration.

## Phase 1.4 implementation update

| Area | Code-level status | Evidence / limitation |
|---|---|---|
| Full-text access resolution | Implemented | OpenAlex locations, Crossref metadata/update relationships, Europe PMC OA lookup, optional DOI-specific Unpaywall; provider calls mocked in tests because outbound DNS unavailable |
| Access-aware paper assessment | Implemented | Ranking output now separates access level and methodological assessment status; metadata/abstract-only records remain `NOT_ASSESSED` methodologically |
| Hierarchical multi-PDF extraction | Implemented | Per-document map, page coverage ledger, unreadable page reporting, exact candidate passages and stable evidence IDs; lexical recall only, not exhaustive semantic retrieval |
| Evidence-grounded model synthesis | Implemented | Optional model synthesis validates source evidence IDs and verbatim quotations; interpretation still requires researcher review |
| Research currency monitor | Implemented | Crossref update-to and OpenAlex retraction/update metadata checks; scheduled runner checks up to 50 saved DOI records per project |
| Publisher notice completeness | Not established | Crossref/OpenAlex are not exhaustive real-time publisher feeds; publisher verification remains necessary |
| Real provider endpoint validation | Not run | Environment DNS cannot resolve provider hosts |
| Interactive UI validation | Not run | Streamlit unavailable in this execution environment |

## Release decision — Phase 1.4
The Phase 1.4 engineering scope described in `docs/PHASE_1_4_ACCESS_EVIDENCE_CURRENCY.md` is implemented and covered by automated tests. The release is an evaluation build. Live provider execution, interactive UI/browser checks, native OS launch tests, semantic-recall benchmarking and expert scientific validation remain external validation requirements. Do not describe these as passed.

## Phase 1.4.1 engineering follow-up

| Area | Code-level status | Evidence / limitation |
|---|---|---|
| Local workspace concurrency | Implemented | OS-backed `filelock` serializes project/chat/document/monitor read-modify-write operations across local processes; 6-process/72-write regression test passes |
| Backup handling of internal lock | Implemented | Internal lock/temp files excluded from portable backup; regression test passes |
| Biomedical publication update signals | Implemented | PubMed E-utilities search by DOI plus publication types and CommentsCorrections relations; mocked retraction-link test passes |
| Generic URL audit egress | Restricted | Explicit allowlist, HTTPS-only, redirects revalidated and all resolved addresses must be public; DNS connection pinning is not implemented, so public hosted exposure requires an egress proxy/firewall |
| Hosted multi-user tenancy | Not part of local release | Requires separate hosted architecture and security work; current product remains a local single-user workspace with serialized local writes |

## Phase 1.4.2 implementation update

| Area | Code-level status | Evidence / limitation |
|---|---|---|
| Multi-document source persistence | Implemented | Original PDFs saved to project document store with SHA-256 identity |
| Page-level extraction persistence | Implemented | Page text, extraction method, table extraction output, embedded-image inventory, OCR errors and evidence chunks stored |
| Collection evidence report persistence | Implemented | Query, coverage ledger, candidate evidence register, summary, synthesis policy and source-artifact references saved as project artifact |
| Regression | Passed | 362 tests; see `TEST_EVIDENCE.md` |
| Remaining hosted/security/scientific/external work | Open | See `GAP_REGISTER.md`; not represented as complete |

## Source handoff integrity remediation

| Area | Status | Evidence / limitation |
|---|---|---|
| Autonomous secret handling | Remediated | Copy policy excludes local `.env` files and retains `.env.example`, common credential/private-key material and generated state; subprocess environment uses an allowlist and isolated `HOME`; regression tests added |
| Agent command boundary | Remediated with container requirement | Parsed argv and `shell=False`; agent/test/benchmark execution requires a no-network container and isolated workspace mount, with no host fallback |
| Ignore rules | Remediated | Environments, caches, build output, egg-info, logs and secret files ignored; `.env.example` and intentional research/test fixtures remain includable |
| Application setup | Remediated | README and launchers install editable package and application dependencies; launcher execute bits corrected |
| Generated build copy | Not authoritative | `build/lib/` differs from three `src/` modules; excluded from source handoff and source package authority remains under `src/` |
| Verification | Targeted and static checks executed | This handoff's results and environment limitations are recorded in `TEST_EVIDENCE.md`; full pytest suite unavailable because pytest is not installed |

## Issue #4 backlog execution — 2026-11-29

| Area | Status | Evidence / limitation |
|---|---|---|
| Outbound publisher-link checks | Restricted by default | Requires `SYCO_PUBLIC_EGRESS_PROXY`; rejects unsafe URLs and revalidates redirects. Proxy enforcement and DNS pinning remain deployment concerns |
| Autonomous agent isolation | Implemented fail closed | Agent, test and benchmark commands require Docker/Podman with no network, read-only root, capability drop, resource limits and one writable project mount. Runtime/image not present here; no autonomous agent was launched |
| Secret-safe workspace copy | Corrected | `.env.example` is retained while `.env` variants and secret/config artifacts are excluded; tests assert behavior |
| IASR evidence provenance | Improved | Deterministic evidence IDs and source locators; optional model path requires supplied unit IDs and exact quotes and assigns an explicit evidence status. Scientific validity remains unvalidated |
| PRI evidence grounding | Improved | Model directions require a supporting paper and exact evidence passage; ungrounded novelty/field-wide-absence language is rejected. Deterministic PRI coverage remains corpus-only |
| Benchmark validity | Improved | Metrics are withheld with no explicit valid labels; conflicting duplicate identities are quarantined; DOI resolver URLs normalize with DOI fields |
| Real corpus benchmarking | Blocked for relevance metrics | Existing equal-top-50 review file has 131 unreviewed rows and no labels. Consensus/Scopus files contain prior screening labels, not independent expert ground truth |
| Retrieval, persistence and UI | Existing capability retained | No evidence supports changing optional embedding/reranker defaults. Local persistence/concurrency tests run; Playwright Chromium binary is absent |

## PR #5 evidence identity hardening — 2026-11-30

| Area | Status | Evidence / limitation |
|---|---|---|
| Claim evidence identity | Implemented | Duplicate or blank IDs are rejected before verifier attribution; blank passages are not sent to a verifier |
| Model extraction source identity | Implemented | Duplicate source evidence IDs are rejected before model calls, avoiding page-provenance overwrite |
| IASR/PRI corpus identity | Implemented | Duplicate paper IDs are rejected before model calls, preventing per-paper evidence maps from overwriting records |
| Candidate limit | Implemented | `top_k=0` yields no candidate passages and abstains; negative or non-integer limits are rejected |
| Backup restore integrity | Implemented | ZIP CRCs are checked before writes; duplicate and non-portable paths are rejected before restore |
| Regression evidence | Executed locally | Full locally executable suite: 400 passed, 1 skipped, 4 environment-dependent tests deselected; API tests separately 2 passed outside socket sandbox. PyMuPDF-dependent tests remain unavailable locally |


## 2026-11-30 — Autonomous container input hardening
- **Implemented:** Container image references are content-pinned by lowercase SHA-256 digest; mutable tags are rejected.
- **Implemented:** Workspace path must resolve to an existing directory; comma/newline characters are rejected before forming Docker/Podman mount options.
- **Added:** Regression tests for digest enforcement and mount-path injection rejection.
- **Validation:** GitHub Actions for commit `e7f3f1d` is pending at the time of this update. Do not treat the new tests as passed until the workflow completes.

## Independent PR #5 audit remediation (2026-11-30)

The audit fixed two model-boundary integrity defects: title-only metadata is no longer accepted as passage evidence for model-assisted PRI/IASR, and DOI/OpenAlex aliases are canonicalized before duplicate-paper checks. Backup creation now refuses symlinks; restore rejects case/Unicode path collisions and additional portable-path conflicts and preflights destination parent conflicts before writing. See `SECURITY_REVIEW.md`, `GAP_REGISTER.md` and `TEST_EVIDENCE.md` for boundaries and actual run evidence. These changes do not close scientific validation, live-model, network egress, container runtime, browser or native-OS gaps.

## Phase 2 independent validation and egress hardening (2026-11-30)

- **Implemented, partially verified:** managed model, scholarly-provider, metadata, citation, browser-audit and benchmark network paths now require `SYCO_PUBLIC_EGRESS_PROXY`; sessions disable ambient proxy settings; model/provider redirects are rejected; manual redirects are allowlisted/revalidated; response bodies are bounded; errors/diagnostics redact request details. Local controlled-proxy TCP tests prove requests reach the configured proxy fixture. No production policy proxy was available, so proxy destination enforcement and DNS connection pinning are **unverified**.
- **Executed:** focused managed-egress/provider/citation/model/access-currency set 113 passed, 2 skipped, 1 deselected; standalone controlled proxy test file 8 passed; after installing declared PyMuPDF, final full suite with loopback permission passed 425 tests with 1 skip. UI smoke rendered the local workspace and Access & Evidence resolver. Compileall and wheel build passed. See `TEST_EVIDENCE.md` for commands and warning/environment details.
- **CI:** Phase 2 commit `bac5bb55f8c0e21668c70112bf47d4002f8872e4` passed [GitHub Actions run 46497006032](https://github.com/Gagan71-71/Project/actions/runs/46497006032): all tests (426 passed on Python 3.11, 3.12 and 3.13), compile/package and wheel build succeeded. The CI browser smoke ran; this local machine skips it because managed Chromium is absent. This does not complete full browser E2E or external policy/runtime/science validation.
- **Not completed:** real scholarly API and model calls (no managed egress proxy configured; no paid calls authorized), autonomous Docker/Podman isolation (runtime absent), independent scientific metrics (no independently labelled corpus), representative lawful PDF accuracy (no corpus/Tesseract), full Chromium/WebKit workflows and Windows/macOS installer validation. These remain open; synthetic tests and local UI rendering are not real-world validation.

## QA / integration / release workstream — 2026-12-01

| Area | Code-level status | Evidence / limitation |
|---|---|---|
| Integrity benchmark harness | Refactored | Explicit input/output directories; offline default produces `not_tested`; live registry and URL checks require `--live`. Fixture tests passed in all three CI versions (included in 441 passing tests per version). |
| Browser integration | Linux Chromium + WebKit workflows verified | Runs #217 and #218 passed the parameterized eight-section Streamlit workflow in both engines on Python 3.11/3.12/3.13; includes synthetic PDF upload/extraction, page-level evidence save, process restart, project JSON export, workspace backup/restore into a clean workspace and restored PDF SHA-256. No provider/model requests are made. |
| Wheel packaging | Strengthened | CI passed wheel ZIP integrity, isolated target installation, import origin, both console entry points and licensing package data. |
| CI privilege boundary | Preserved | Workflow requests `contents: read` only and uploads JUnit/wheel evidence with seven-day retention. |
| Full product/browser acceptance | Partially verified | Linux Chromium and WebKit synthetic upload/extract/evidence/restart/backup/restore passed runs #217 and #218. Native macOS/Windows, live provider/model, representative PDF/OCR and external acceptance remain open. |


## QA cross-engine and diagnostic follow-up — 2026-12-01

- **Verified:** GitHub Actions run #208 passed 456 tests on Python 3.11, 3.12 and 3.13; the Playwright Chromium test completed the synthetic upload, extraction, evidence persistence, process restart, project export, workspace backup/restore and restored source-byte/SHA-256 checks. Compile, wheel build, isolated install, entry points and SPDX catalog validation passed.
- **Verified:** Runs #217 and #218 passed the same deterministic full workflow in Chromium and WebKit across Python 3.11, 3.12 and 3.13. The test source persists per-engine traces and diagnostics and screenshots on failure. A follow-up CI gate now requires both JUnit browser cases and validates trace ZIP CRCs and diagnostics structure; its own run is pending.
- **Unchanged external boundaries:** Native macOS/Windows, live provider/model, container runtime, enforced gateway behavior, representative PDF/OCR corpus and independent scientific validation remain open.


## QA cross-engine validation update — 2026-12-01

- **Verified:** GitHub Actions runs #217 and #218 completed all six matrix jobs. Each Python 3.11/3.12/3.13 job reported 457 passed and one existing PyMuPDF deprecation warning, with no skipped tests. Browser setup logs show both Chromium and WebKit installed; the full Streamlit workflow is parameterized across both engines.
- **Verified:** Compileall, wheel build, wheel ZIP integrity, isolated install, installed import origin, both console entry points, SPDX package-data validation (666 unique licenses), and evidence upload succeeded in all six jobs.
- **Pending:** The latest follow-up adds a post-pytest JUnit gate requiring both browser cases, validates both Playwright trace ZIP CRCs and diagnostics JSON, and writes a per-engine diagnostic summary. Its own CI run must pass before this additional gate is accepted.
- **Unchanged external boundaries:** Native macOS/Windows, live provider/model, container runtime, enforced gateway behavior, representative PDF/OCR corpus and independent scientific validation remain open.



## QA final CI gate and browser diagnostic redaction — 2026-12-01

- **Verified:** Run [#233](https://github.com/Gagan71-71/Project/actions/runs/46709750610) passed the new JUnit/trace/diagnostics gate across Python 3.11, 3.12 and 3.13: 457 passed per version, one existing PyMuPDF deprecation warning, zero skipped. Chromium and WebKit each reported zero console errors, page errors, failed requests and HTTP errors; both trace ZIP CRCs and diagnostics JSON checks passed.
- **Implemented and verified:** Added three deterministic tests for diagnostic redaction of URL user-info/query/fragment, JSON/header/assignment credentials and embedded URLs. The redaction changes passed [run #254](https://github.com/Gagan71-71/Project/actions/runs/46722177478): **460 passed per Python version**, one existing PyMuPDF deprecation warning, zero skipped.
- **Verified packaging:** In all three run #254 jobs, compileall, wheel build, wheel ZIP integrity, isolated target installation, installed import origin, both console entry points and SPDX 3.25.0 package-data validation (666 unique licenses) passed. JUnit/wheel/browser evidence artifacts uploaded for each Python version.
- **CI privilege boundary:** Workflow retains contents: read; checkout credentials are not persisted; no secrets, write permissions, paid calls, deployment or auto-merge were introduced.
- **External validation remains open:** Native macOS/Windows, live provider/model and policy-gateway behavior, DNS-rebinding enforcement, Docker/Podman runtime isolation, representative PDF/OCR accuracy and independent expert scientific validation are not established by Linux synthetic/offline CI.


## Browser E2E integration — 2026-12-01

- Integrated the Agent 3 Playwright harness and separate Chromium/WebKit GitHub Actions workflow. The real Streamlit application is exercised in isolated processes across all eight sections, document extraction/persistence, restarts, backup/restore, corrupted archives and upload boundaries.
- The prior Agent 3 final head passed 24 tests per engine with one expected failure for research-map backup. The integration branch relocates research maps inside the workspace, adds them to the secure restore allowlist, and promotes the map-backup E2E scenario to a required test. New integration CI is the acceptance gate for this correction.
- Native macOS/Windows, Firefox, live scholarly/model endpoints, OCR accuracy, large near-limit uploads and concurrent sessions remain external validation items.


## Final integrated engineering status — 2026-12-01

- Integration branch: integration/release-candidate-2026-12-01.
- Release PR: #11, open against main; no merge or deployment performed.
- Research Workspace CI run 46747915444: 738 passed, 27 skipped on each of Python 3.11, 3.12 and 3.13; package build and isolated wheel-install verification passed.
- Security Platform CI run 46747915501: 739 passed, 26 skipped on each of Python 3.11, 3.12 and 3.13; 28 subtests passed.
- Browser E2E run 46747900942: Chromium 26 passed; WebKit 26 passed.
- Research-map backup, legacy map migration, project-name uniqueness, evidence-bundle UI import/export, page character offsets and Evidence Lab bundle loading are implemented and covered by automated tests.
- Engineering CI is green. Real provider/model traffic, expert-adjudicated scientific ground truth, native macOS/Windows, Docker/Podman runtime isolation, production egress proxy enforcement and representative OCR accuracy remain external validation work.


## Follow-on integration validation — 2026-12-01

- Isolated integration branch: `automation/release-integration-2026-12-01`, based on the green release candidate at `82ecf37928a16483e4e05782f439537033c7144d`.
- Validation PR: #15, targeting `integration/release-candidate-2026-12-01`. It remains a draft; no merge to main or deployment has occurred.
- Integrated the latest provider SQLite cache hardening, bounded cache payload/type/timestamp validation, raw-versus-prepared provider authority equality check, and adversarial provider tests.
- Integrated the latest evidence identity/provenance validation and deterministic ranking tests. The existing release-candidate evidence bundle implementation and more extensive bundle tests were retained.
- Research-map backup/restore and store-level project-name uniqueness are already implemented on the parent release candidate and remain required E2E tests.
- New combined-head workflows #46756574094 (Browser E2E) and #46756574101 (Research Workspace CI), followed by #46756720950 (Browser E2E), #46756720953 (Security Platform CI), and #46756720965 (Research Workspace CI), are reported failed by GitHub. For every inspected job, the step endpoint returned an empty list, log download returned `BlobNotFound`, and the run exposed no artifacts. Retrying failed jobs reproduced the same evidence-availability failure.
- These runs do not establish a code/test failure or a passing test result. The added integration delta remains unverified until CI exposes job steps/logs or equivalent execution evidence.
- External validation remains open: policy-enforcing public-only proxy and DNS rebinding controls, Docker/Podman runtime isolation, native macOS/Windows, representative OCR corpus, live provider/model integrations and independent expert-adjudicated gold data.


## CI infrastructure correction — 2026-12-02

- Inspected the PR #15 workflow source after the red Research Workspace CI and Security Platform CI runs. Both full matrices were configured on `[self-hosted, macOS, ARM64]` and installed Python through Homebrew. GitHub's job APIs exposed no steps or logs, so the exact failure could not be attributed.
- Changed the full Research Workspace and Security Platform matrices back to GitHub-hosted Ubuntu runners using `actions/setup-python`, preserving Python 3.11/3.12/3.13 coverage.
- Added a dedicated GitHub-hosted `macos-14` job to Security Platform CI to run `tests/test_autonomous_cycle.py` and `tests/test_providers.py` on Python 3.12. This preserves direct macOS regression coverage for the fixes.
- New CI execution is pending; implementation of the workflow correction is complete, but the PR release gate is not yet verified.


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


## CI follow-up — 2026-12-03
- Security Platform CI exposed missing descriptor inheritance in `_runtime_cli` during timeout cleanup on all three supported Python versions.
- `_runtime_cli` now passes the descriptor encoded by an exact `/dev/fd/N` cwd. Existing regression coverage verifies descriptor availability in the fake runtime subprocess calls.
- The correction is committed separately; do not mark this issue closed until the new commit passes the full required matrix.


## Causal Evidence Intelligence continuation — 2026-12-09

| Area | Code-level status | Evidence / limitation |
|---|---|---|
| Study-level aggregation | Implemented on feature branch | `synthesize_study_findings` collapses repeated records per study and preserves within-study disagreement; six synthetic regression tests added; CI pending |
| Cohort-overlap safeguards | Implemented conservatively | Shared known cohort IDs are treated as dependent; unknown cohort identity is not assumed independent; automated cohort discovery and real overlap validation remain open |
| Cross-study contradiction accuracy | Not scientifically validated | Pairwise deterministic triage is not meta-analysis; independent expert-labelled DOI-held-out evaluation remains required |
| User-facing synthesis integration | Not yet completed | New deterministic API is available in disagreement engine; app workflow/report rendering still needs wiring and end-to-end testing |


## Causal study-level synthesis — CI verification update — 2026-12-09

- **Verified:** PR validation run [48417363835](https://github.com/Gagan71-71/Project/actions/runs/48417363835) completed successfully on commit `0dab93b2be8c3edb1c658ffafd7ae17e7539a5fb`.
- **Verified:** focused causal suite 43 passed; full regression 807 passed, 27 skipped and 1 warning on each of Python 3.11, 3.12 and 3.13. Compile/package checks, wheel build and isolated wheel-install smoke completed in all three matrix jobs.
- **Artifacts:** three Python-version evidence artifacts uploaded and available through 2026-12-16.
- **Scope limitation:** these are software regression results. User-facing workflow integration, automated cohort-overlap resolution, design-specific appraisal, statistical heterogeneity synthesis and DOI-held-out independent expert adjudication remain open.

## Causal Evidence Intelligence — study synthesis and appraisal routing (2026-12-09)

| Area | Code-level status | Evidence / limitation |
|---|---|---|
| Study-level aggregation | Implemented on PR #25 | Duplicate records collapse; within-study directional conflict remains mixed; invalid direction and conflicting cohort identity handled explicitly |
| Cohort independence safeguards | Implemented conservatively | Shared IDs block independent comparison; unknown IDs remain unverified; distinct IDs do not prove no overlap |
| Evidence Lab integration | Implemented on PR #25 | Human-confirmed direction/cohort inputs, synthesis display, JSON export and project persistence; current-head CI pending |
| Risk-of-bias framework routing | Implemented on PR #25 | RoB 2 / ROBINS-I guidance selected only for supported intervention designs; no risk judgments are generated |
| Complete appraisal instruments | Not implemented | Signalling questions, result-level judgments, reviewer adjudication and other design-specific instruments remain open |
| Statistical synthesis | Not implemented | No pooled estimate, heterogeneity model or meta-analysis is claimed |
| Scientific validation | Open | Requires DOI-held-out real-paper corpus, independent expert labels and adjudication |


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


## Integrated causal query-time search — 2026-12-09

- Added an opt-in bounded causal extraction path to New Research. It extracts propositions from the highest-ranked available abstracts within the configured paper budget.
- The extraction pass reuses the existing configured model client and deterministic exact-quote, evidence-ID and source-hash validation.
- Added a separate contextual Gatekeeper pass using the existing structured payload and strict schema validator. Each claim records model adjudication status, reasoning, caveats, hedging, negation and reverse-direction signals.
- The validated propositions are attached to actual search result records before final corpus ranking. The existing ranker can use them in lexical candidate text and directional alignment.
- Directional ranking now requires a Gatekeeper-reviewed claim classified as direct causal or empirical effect, with no hedging, negation or reverse-direction ambiguity. Association, null, hypothesis and insufficient claims do not receive a causal boost.
- Search result cards expose the exact abstract quotation, relationship label, evidence tier, Gatekeeper status/reasoning and directional alignment. Saving an individual paper preserves causal fields; saving a search retains the full result.
- Query-time evidence is explicitly ABSTRACT_ONLY; methods, results tables and full-text limitations remain unassessed. Model Gatekeeper review is not expert adjudication or proof of scientific causality.
- New deterministic fake-client tests cover forward alignment, reverse-direction penalty, separate Gatekeeper review and association-only abstention. Fresh CI on this release-candidate head is pending; no pass is claimed here.


### Uploaded-PDF Gatekeeper completion — 2026-12-09

- The existing PDF causal extraction action now invokes the same separate contextual Gatekeeper after exact quote validation.
- For PDF claims, Gatekeeper receives only the exact cited source page/chunk, not an unrelated concatenation of all pages. Evidence IDs are reconstructed with the same deterministic page-ID algorithm used by extraction.
- The researcher sees quote-validated claim counts separately from Gatekeeper-reviewed and pending/failed counts. This prevents extraction provenance from being presented as scientific acceptance.


- Mixed within-paper forward and reverse propositions now produce a neutral mixed-direction status with no directional boost or penalty. The ranker explains that it abstained rather than choosing a winner.


- Added native Playwright browser coverage for the actual Streamlit researcher UI: causal extraction control in New Research and multi-PDF upload control in Evidence Lab. Execution is pending in the new Formidable Build CI workflow.


- The existing Research Workspace CI now also runs the native Chromium researcher workflow smoke as an independent job in parallel with the focused causal and Python regression jobs.


## Release-candidate software validation — 2026-12-10

- The integrated application source has a successful focused causal suite (53 passed) and full Python 3.11/3.12/3.13 regression matrix (831 passed, 28 skipped, 33 subtests passed per version) on Ubuntu 24.04.
- Compile, wheel build, isolated wheel installation, entry-point and package-data checks passed in all three versions. Three evidence artifacts were uploaded.
- The validation was executed on a branch with the same application source as this integrated release candidate; later changes were workflow/documentation integration only.
- Native Chromium E2E, activated scheduled Formidable Build CI, and the default-branch workflow_run debugger remain pending external workflow activation/review.

## Autonomous QA, parallel CI and event-driven debugging — 2026-12-09

| Capability | Implemented | Tested live | Active on default branch | Production-ready |
|---|---|---|---|---|
| Parallel QA gate (8 jobs + summary) | yes | yes — push, PR, manual | no (awaits main PR merge) | yes, once merged |
| 30-minute schedule on app branch | yes | **no** — schedules run only from main | no | pending merge + first scheduled run |
| Failure debugger + incidents + dedup | yes | yes — via manual dispatch on the self-test branch | no (main still runs the previous responder) | yes, once merged |
| Bounded transient re-run | yes | yes — re-run once, pass recorded, incident kept open | no | yes, once merged |
| Claude repair agent — disabled mode | yes | yes | no | yes |
| Claude repair agent — enabled mode / repair PR | yes | **no** — no `ANTHROPIC_API_KEY`/`CLAUDE_CODE_OAUTH_TOKEN` secret on the repo | no | unverified |

Changes on this branch: Formidable Build CI replaced by the QA gate; Research Workspace CI no longer duplicates it on `feature/**`/`repair/**` and now sets `SYCO_BROWSER_E2E=1`; SHA-1 ID hashes marked `usedforsecurity=False`; the native causal browser test opens "Search controls" before asserting the causal toggle.
The debugger and repair workflows live on `main` (workflow_run and dispatch only execute default-branch files) — see the main PR.

## 2026-12-10 update — causal graph V1
- Added `src/sycophancy_search/causal_graph.py` for deterministic provenance-preserving graph projection, validation, JSON round-trip and bounded directed multi-hop retrieval.
- Integrated graph projection into `adjudicate_causal_propositions`; the graph is included in the extraction result and existing project artifact persistence.
- Added graph visualization and evidence-path query controls to the uploaded-PDF workflow in `app.py`.
- Tightened lexical triage for common negated causal forms and added adversarial tests.
- Added graph unit tests and included them in focused autonomous QA.
- Branch: `feature/causal-graph-v1-2026-12-10`; PR #45 open draft.
- CI status for latest branch head must be read from GitHub Actions; do not infer pass from code presence.

- Follow-up integration: query-time search attaches graph projections to papers and merges them into a multi-paper result graph; New Research exposes evidence-path search. Added engine regression coverage for graph availability in live search results.


## CI failure-classification hardening — 2026-12-11

Added a distinct `synthetic_test_failure` class for explicit CI self-test markers and dedicated synthetic fixture paths. It is evaluated before broad network/assertion heuristics, outranks transient infrastructure in aggregate classification, and is excluded from retry/repair allowlists. Regression coverage added for the deliberate assertion, marker-plus-network signature, and mixed synthetic/transient job outcomes.

**Status:** implementation committed to the isolated Formidable repair branch. Exact-head QA is pending; no pass is claimed yet.


## Scientific assurance layer — 2026-12-11

Added `src/sycophancy_search/scientific_assurance.py` with:
- reproducibility manifest construction and tamper verification;
- exact evidence-ID/quote/source-hash/page-locator validation;
- causal eligibility/abstention policy that never emits a scientific verdict;
- domain-by-domain human appraisal validation without an aggregate score;
- estimand/population/exposure/comparator/outcome/measurement/timeframe/method alignment;
- deterministic DOI-grouped train/development/test splits and leakage audit;
- adjudicated-only classification/grounding/calibration metrics;
- two-reviewer label reconciliation, third-reviewer adjudication and Cohen's kappa.

Added the Scientific Assurance Streamlit page with manifest generation/persistence, DOI split, reviewer adjudication and benchmark evaluation. Added unit and navigation tests. Exact feature-branch CI validation is pending; do not infer a test pass from implementation alone.


## Assurance integration refinement — 2026-12-11

Added batch `assess_causal_claims` and wired it into the uploaded-PDF workflow. The UI shows exact evidence provenance, policy decision and abstention reasons. The benchmark evaluator now requires a supplied frozen DOI split manifest and two-reviewer metadata before setting `scientific_acceptance_eligible=true`; absent these, results are explicitly `adjudicated_pilot_not_heldout`. Human full-text review is represented separately from full-text availability.


## Final feature-branch integration note — 2026-12-11

Further hardened provenance validation to require a well-formed 64-character source SHA-256 and to validate optional character offsets. Batch policy now fails closed on malformed claim objects and incomplete Gatekeeper flags. Uploaded-PDF causal claims are shown with deterministic provenance/policy results. Evidence Lab includes reviewer-entered estimand-defining context and pairwise alignment output. New exact-head validation is pending on final commit `091711c0010f372b7e958a996e58120c8b397f9b`.


## Reviewer and DOI safeguards — 2026-12-11

DOI split generation now rejects malformed identifiers. Reviewer adjudication records per-reviewer qualification, independence and conflict-of-interest disclosure attestations; disagreement resolution requires a distinct attested third reviewer. Benchmark scientific-acceptance eligibility requires those fields for every included case. Exact-head validation pending.


## Scientific acceptance implementation refinement — 2026-12-11

The benchmark evaluator now checks case-level evidence IDs, exact quotations, source hashes and page locators against supplied source records. Scientific acceptance eligibility additionally requires frozen DOI test assignment, real adjudicated labels, reviewer qualification/independence/COI attestations, reviewer agreement reporting and complete calibration inputs. Multi-reviewer agreement is reported pairwise where reviewers overlap. External verification of reviewer identity remains out of scope.


## DOI-linked source validation — 2026-12-11

The benchmark evaluator now verifies source DOI identity against each real-paper case DOI before considering exact quote/hash/page provenance valid. Missing or mismatched source DOI prevents scientific acceptance.


## Test harness repair — 2026-12-11

The first Python 3.11 and 3.12 matrix jobs failed at test collection because `tests/test_scientific_assurance.py` imported a non-existent `validate_reproducibility_manifest` symbol. The module's public verifier is `verify_reproducibility_manifest`. Corrected the test import and all call sites in isolated feature commit `643eb317d16e3a5a538b990f7465623982ce1799`. No application regression was indicated. New exact-head validation pending.


## Gatekeeper fixture repair — 2026-12-11

Python 3.13 exposed two parametrized test fixtures that set only one Gatekeeper flag; production policy requires hedging, negation and reverse-direction flags to be explicit booleans. The fail-closed behavior is correct. Updated hedged/negated fixtures in `5d42c22078118363be640157d123f4c2f3e547a8`; incomplete-flag regression remains. Updated benchmark UI examples to include DOI-bound evidence. Fresh exact-head CI pending.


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

## 2026-12-12 — DOI-held-out adjudication workflow

- Implemented in draft PR #86: freeze DOI split, export blinded packet, validate human review and third-reviewer adjudication, verify source snapshot and score held-out cases.
- Added third-reviewer case inclusion to scientific metrics and complete test-case coverage as an acceptance gate.
- Added reviewer and adjudication templates plus operating instructions.
- Prior code head 1e197a09d1f6f829be6b3db9c02ebbc63db6ba17 passed Python 3.11 and 3.12 with 929 tests, 28 skipped and 33 subtests; Python 3.13 and Chromium were cancelled after a subsequent commit. The later DOI-to-case mapping integrity change is on code head 42d3eb9a3f9a57f710543b1234cbb33989d938ce; a fresh full exact-head matrix is required. Do not mark release green yet.
- Real DOI cases, reviewer identities/qualifications, COI verification and human labels remain outstanding external inputs.
- Reproducibility manifest now binds model ID/config hash, exact prompt hash, software/package version, code revision, random seed and model-run timestamp; only hashes, not prompt/config contents, are written to output.
