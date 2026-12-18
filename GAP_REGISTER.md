# Gap Register — Phase 1.4.2

This register distinguishes implemented local features from optional capability activation and external/hosted architecture. A test pass is not scientific validation.

Evaluation policy (2026-12-17): Comparative model-output evaluation is conducted through independent, blinded LLM adjudication using ChatGPT, Claude and Gemini. New human-labelled or human-adjudicated acceptance cases are not required for the current programme. Existing published benchmark annotations may be retained for conventional benchmark metrics, with their original provenance and split definitions preserved. LLM-panel results (Track B, `LLM_JUDGED`) are never merged with published-annotation metrics (Track A); see `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`. Dated entries below that list human adjudication, expert labels or reviewer attestations as outstanding are superseded on that point; they are kept as history.

| ID | Gap / requirement | Classification | Status | Closure condition |
|---|---|---|---|---|
| G-01 | Project/chat path traversal | Local security | Closed | Identifier validation and API/store regression tests |
| G-02 | Cross-process local workspace lost updates | Local reliability | Closed | FileLock and multiprocessing regression |
| G-03 | Multi-document extraction not persisted by default | Local product feature | Closed in 1.4.2 | Original PDFs, extracted page text, evidence chunks and report saved to project when selected |
| G-04 | Page/table/image provenance in collection workflow | Local product feature | Improved in 1.4.2 | Page text, extraction method, detected tables and embedded-image inventory retained; visual interpretation still requires review |
| G-05 | Evidence synthesis scientific correctness | Scientific validation | Open | Conventional metrics on published expert-annotated benchmarks (Track A), calibrated model, and blinded LLM-panel adjudication (Track B, `LLM_JUDGED`, reported separately) |
| G-06 | Semantic retrieval and reranking | Optional model capability | Partially available by design | Install/configure supported local models and benchmark; lexical fallback remains available |
| G-07 | Scanned PDF OCR accuracy | External/tool-dependent validation | Open | Test diverse scanned PDFs with installed Tesseract and expert ground truth |
| G-08 | DNS rebinding / connection pinning for generic URL audit | Security engineering | Open / restricted | Generic link checks now require `SYCO_PUBLIC_EGRESS_PROXY`, revalidate every redirect and reject non-public DNS results. Configure and independently verify an egress proxy that enforces public-address-only destinations; browser/provider clients still need network-level enforcement |
| G-09 | Publisher-specific correction/retraction coverage | External data coverage | Open | Integrate permitted publisher/registry feeds and measure coverage; current Crossref/OpenAlex/PubMed signals are not exhaustive |
| G-10 | Hosted multi-tenant service | Separate product architecture | Not implemented | Identity provider, tenant-scoped authorization, transactional database, migrations, secrets management, deployment controls, load/security tests |
| G-11 | Live scholarly provider reliability | External validation | Open | Network-enabled provider contract and rate-limit tests |
| G-12 | Interactive UI/browser workflows | External validation | Partially verified — Linux Chromium and WebKit CI | Both engines now execute the same synthetic Streamlit workflow in Ubuntu CI; native macOS/Windows browser and filesystem behavior plus user-machine acceptance remain open |
| G-13 | Native macOS/Windows execution | External validation | Open | Execute launch/install/backup/restore on native OS environments |
| G-14 | PRI/IASR/retrieval scientific quality | Scientific validation | Open | Blinded multi-domain LLM-panel adjudication (Track B, `LLM_JUDGED`) and/or published annotations (Track A), with retrieval/interpretation metrics reported per track |
| G-15 | Live model prompt-injection and output quality | External/security validation | Open | Test configured model endpoints with adversarial documents, scored by the blinded LLM panel (`LLM_JUDGED`; no model judges its own output) |
| G-16 | Autonomous workspace copy and subprocess credential exposure | Local security | Improved | Copy excludes `.env` and secret/config/generated material and now preserves `.env.example`; child env is allowlisted and argv is shell-free. Remaining host copy race requires quiescent source and review |
| G-17 | Untrusted configured agent execution | Security/operations | Implemented fail-closed container boundary; runtime unverified | Optional agent/tests/benchmarks require Docker/Podman, a SHA-256-pinned prebuilt image, no network, read-only root, safe isolated writable workspace and no host fallback. Verify runtime/image hardening before use |
| G-18 | Native macOS launcher mode and package setup | Local packaging | Addressed; native run unverified | Both `.command` files are executable and use editable package installation; verify on a supported macOS host |
| G-19 | Ambiguous evidence/paper identifiers at model boundaries | Local data integrity | Closed | Duplicate/blank evidence IDs, duplicate paper IDs, blank evidence and zero-candidate handling have deterministic regression coverage |
| G-20 | Corrupt/ambiguous backup archive can partially restore | Local data integrity | Closed | Restore preflights CRCs and rejects duplicate/non-portable paths before writing; regression checks assert no partial files remain |

## Release boundary

Phase 1.4.2 closes the local persistence gap in the multi-document evidence workflow. The application remains a controlled local evaluation build. The open items above are not marked complete, and no claim of zero remaining gaps, production certification, exhaustive publication surveillance, complete semantic recall or scientific correctness is made.


## Cloud-agent branch follow-up

- **G-08 remains Open / restricted.** The browser audit now applies its allowlist/request guard at Playwright context scope, including top-level navigation pages. Regression tests cover URL policy decisions. This is a partial mitigation only: HTTP and browser connections are still not pinned to the DNS address that was validated. Closure still requires connection-pinned egress or an enforced proxy/firewall plus network-level tests.

## Independent PR #5 pre-merge audit (2026-11-30)

| ID | Gap / requirement | Classification | Status | Closure condition |
|---|---|---|---|---|
| G-21 | Model PRI/IASR can treat bibliographic title metadata as passage evidence | Evidence integrity | Closed for model-assisted PRI/IASR | Title-only units are excluded from grounding; tests prove title metadata alone cannot support a result. Human review/scientific validity remain open under G-14. |
| G-22 | DOI aliases bypass duplicate-paper guard at model boundaries | Data integrity | Closed for common DOI/OpenAlex aliases | DOI resolver/prefix aliases and OpenAlex URL aliases canonicalize before duplicate detection; regression tests cover DOI case and resolver form. |
| G-23 | Workspace backup follows symlinked files and restore permits cross-platform path aliases | Local security/data integrity | Improved; local archive behavior regression-covered | Backup refuses symlinks; restore rejects Unicode-normalized/case-folded collisions, reserved/non-portable components, file/ancestor conflicts and existing parent-file conflicts before writing. Filesystem race resistance and native Windows/macOS behavior remain unverified. |
| G-24 | Outbound clients can bypass required egress policy or leak credentials via redirects/errors | Network security | Improved; partially verified | Managed paths now require explicit proxy, disable environment proxy inheritance, disable automatic redirects, bound response size and redact errors. Local fake-proxy tests prove requests use the configured proxy. Real policy enforcement, proxy-side DNS rebinding defense and DNS pinning remain unverified. |
| G-25 | Autonomous container security properties lack runtime evidence | Execution security | Open / environment-blocked | Docker and Podman are absent; image digest, network isolation, read-only root, capabilities, no-new-privileges, resource and mount constraints need runtime verification. |
| G-26 | Research-quality metrics lack independent labels | Scientific validity | Open / dataset-blocked | Existing 12-row labels are provisional and not independently adjudicated; no precision/recall/nDCG or agreement scores are reported. Requires a versioned protocol/dataset scored by blinded LLM adjudication (Track B, `LLM_JUDGED`) or a published annotated benchmark (Track A). The provisional labels are not relabelled. |
| G-27 | Real PDF extraction accuracy lacks representative corpus and OCR runtime | Document integrity | Open / corpus-blocked | PyMuPDF is installed and synthetic fixtures pass, but no lawful representative ground-truth corpus or Tesseract runtime is present. Synthetic fixtures are not accuracy evidence. |
| G-28 | Full browser and native-platform workflows are unverified | Platform integration | Partially verified — Linux Chromium + WebKit CI | GitHub Actions runs #217 and #218 passed the parameterized synthetic Streamlit workflow in Chromium and WebKit across Python 3.11/3.12/3.13. Native macOS/Windows launch, browser and filesystem behavior remain unverified. |

## QA / integration / release follow-up — 2026-12-01

- The CI workflow's Playwright Chromium Streamlit navigation/project-persistence/export smoke and installed-wheel packaging check passed in GitHub Actions run 46589602502 on 2026-12-01: Python 3.11, 3.12 and 3.13 each completed 441 tests successfully; compile, wheel build, isolated install, entry-point and package-data checks also passed.
- Run #208 now verifies the full synthetic upload-to-extraction/evidence/process-restart/backup/restore workflow in Linux Chromium. G-28 remains partially open for WebKit CI, native macOS/Windows launch and filesystem behavior, and user-machine acceptance.
- G-11, G-15 and G-24 remain open for live provider/model and enforced egress validation; no live requests or credentials are used by the new benchmark/browser tests.
- G-25 remains open until Docker/Podman runtime isolation is exercised. G-05, G-14 and G-26 remain open pending independent expert-labelled scientific validation.


## QA cross-engine follow-up — 2026-12-01

- Chromium full-workflow evidence is recorded in `TEST_EVIDENCE.md` for run #208: 456 passed per Python version, including synthetic PDF extraction, evidence persistence, process restart, backup/restore and restored-byte/SHA-256 checks.
- WebKit execution and browser diagnostics are being added to the same least-privilege CI job. They remain unverified until a completed GitHub Actions run has all three Python matrix jobs green.
- G-28 remains open for native macOS/Windows launch and filesystem semantics; Linux Chromium or WebKit does not establish native platform compatibility.
- G-11, G-15 and G-24 remain open for live provider/model and enforced egress validation. G-25 remains runtime-blocked. G-05, G-14 and G-26 remain dependent on independent expert-labelled scientific validation.


## QA cross-engine CI evidence — 2026-12-01

- Runs [#217](https://github.com/Gagan71-71/Project/actions/runs/46699498265) and [#218](https://github.com/Gagan71-71/Project/actions/runs/46699514268) passed all six Python 3.11/3.12/3.13 jobs for commit `67d5a39`; each job reported 457 passed and one existing PyMuPDF deprecation warning. The test parameterization and CI browser installation cover Chromium and WebKit on Ubuntu.
- G-12 and G-28 are partially verified for the deterministic Linux browser workflow only. Do not infer native macOS/Windows compatibility from these runs.
- The follow-up CI gate that requires both JUnit browser cases and validates per-engine trace ZIP/diagnostics artifacts is pending its own run. Native platforms, live providers/models, external egress policy, container runtime and expert scientific validation remain open.



## QA final CI evidence gate — 2026-12-01

- Run [#233](https://github.com/Gagan71-71/Project/actions/runs/46709750610) passed the JUnit/trace/diagnostics gate on Python 3.11/3.12/3.13 (457 passed each, one existing PyMuPDF deprecation warning, zero skipped). Both Chromium and WebKit traces passed CRC validation; both diagnostics files passed structure checks and reported zero console errors, page errors, failed requests and HTTP errors.
- Run [#254](https://github.com/Gagan71-71/Project/actions/runs/46722177478) passed after the additional diagnostic-redaction regressions (460 passed per Python version, one existing PyMuPDF deprecation warning, zero skipped). Both browser gates and packaging checks passed on all three Python versions.
- G-12/G-28 remain only partially verified for Linux synthetic/offline Chromium and WebKit workflows. Native macOS/Windows launch, browser and filesystem semantics remain external validation.
- G-11, G-15 and G-24 remain open for live provider/model and enforced egress validation. G-25 remains open until Docker/Podman runtime isolation is exercised. G-05, G-14 and G-26 remain dependent on independent expert-labelled scientific validation. G-27 remains dependent on a representative lawful PDF/OCR ground-truth corpus.


## Integrated research intelligence and QA gaps — 2026-12-01

| ID | Gap | Area | Status | Evidence / remaining boundary |
|---|---|---|---|---|
| G-29 | Evidence export/import discarded source identity and passage provenance | Research reproducibility | Implemented and CI verified | Versioned SHA-256-bound evidence bundle preserves DOI/URL, document digest, page/character offsets, passage hash, evidence IDs, retrieval method/rank and score availability. |
| G-30 | Ranking ties and duplicate evidence could depend on retriever/input order | Research reproducibility | Implemented and CI verified | Stable evidence-ID tie-breaks, duplicate collapse/rejection, finite score checks and explicit lexical fallback have regression coverage. |
| G-31 | Evidence bundles are not cryptographically authenticated | Research provenance | Open | content_sha256 detects content changes only when the expected digest is trusted; signing and key management remain unimplemented. |
| G-32 | Evidence bundle export/import was not exposed in the application | Product integration | Implemented and CI verified | Projects UI now exports saved document evidence and validates/imports bundles as separate project artefacts; E2E coverage added. |
| G-33 | Research maps were omitted from workspace backup/restore | Local data recovery | Implemented and CI verified | Maps now live under data/workspace/research_maps and are included in the descriptor-relative backup/restore allowlist; strict-xfail removed and required E2E test added. |
| G-34 | Duplicate project names could be created through non-UI callers | Data integrity | Implemented and CI verified | WorkspaceStore now enforces NFC-normalized, case-insensitive uniqueness under its workspace lock; regression test added. |

The independent-gold and external-validation gaps remain open. The 12-row title-level fixture is not independent gold; no P@10, Recall@10, nDCG, scientific-accuracy or expert-agreement claim is made.


## Release-candidate verification — 2026-12-01

G-29, G-30, G-32, G-33 and G-34 are implemented and verified by the final research/security regression matrix and cross-browser E2E run on commit a08f5fd5c710770a90f4bc2b9ac401efd87aabf4. G-31 remains open: evidence bundles have content integrity digests but no cryptographic publisher signature or trust/key management.


## Follow-on integration delta — 2026-12-01

- Provider SQLite cache filesystem protections, bounded payload reads, strict JSON/text type handling, timestamp validation and raw/prepared authority comparison have been implemented on `automation/release-integration-2026-12-01`. Automated verification is pending because the associated GitHub jobs expose no step logs or artifacts.
- Evidence identity/provenance validation now includes strict document and passage digest formats, page/offset validation, numeric-zero identifier preservation and deterministic ranking regressions. CI verification is pending for the same reason.
- The cache remains unauthenticated against a malicious process running as the same OS user. Proxy-side DNS/IP enforcement, production egress policy, native Windows/macOS validation and real container-runtime enforcement remain open.
- No retrieval-quality, scientific-accuracy, P@10, Recall@10, nDCG or expert-agreement claim is supported by this integration delta. Independent expert-adjudicated ground truth is still required.


## CI reliability remediation — 2026-12-02

- The follow-on PR's Research Workspace and Security Platform full matrices were configured on a self-hosted macOS ARM64 runner. GitHub reported failed runs, but job step arrays were empty and log downloads returned BlobNotFound, so no failing test or command could be attributed.
- Full Python matrices have been restored to GitHub-hosted Ubuntu runners to remove the shared self-hosted runner/Homebrew bootstrap dependency. Security Platform CI now includes a separate GitHub-hosted macOS 14 regression job for `tests/test_autonomous_cycle.py` and `tests/test_providers.py`, which directly exercises the descriptor and provider-cache platform changes.
- CI reliability is improved by design, but closure is pending successful, inspectable reruns. Do not mark the PR release gate green until all Python matrix jobs and the macOS-specific regression job pass.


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
- G-XX: Runtime cleanup subprocesses must inherit the private descriptor used as `/dev/fd/N` cwd. The Security Platform Python 3.11/3.12/3.13 runs exposed missing `pass_fds` propagation. Corrected `_runtime_cli`; regression coverage is the existing timeout cleanup test. Closure awaits fresh CI on the corrected commit.


## Causal study-level synthesis milestone — 2026-12-09

- **Implemented on feature branch:** deterministic study-level aggregation now collapses repeated passages/reports sharing one `study_id`, retains within-study directional disagreement as `mixed`, rejects missing study identity, and prevents records with a shared known `cohort_id` from being counted as independent studies.
- **Conservative independence rule:** distinct known cohort identifiers permit a pairwise independent-study *candidate* comparison; missing cohort identifiers remain `independence_unverified_candidate`. Distinct IDs are not proof of zero sample overlap.
- **Still open:** cohort identity resolution/overlap detection from bibliographic and methods data; full UI workflow integration; design-specific risk-of-bias appraisal; statistical synthesis/heterogeneity models; real-paper adjudication.
- **Validation:** six new deterministic tests were added. CI execution is pending; no pass is claimed until the branch workflow completes.


## Causal study-level synthesis — validation update — 2026-12-09

- **Software regression closure for this bounded branch change:** PR CI run [48417363835](https://github.com/Gagan71-71/Project/actions/runs/48417363835) passed: focused causal tests 43 passed; full suite 807 passed, 27 skipped, 1 warning on each Python 3.11/3.12/3.13 job; compile/package, wheel build and isolated install smoke passed.
- **Still open:** automatic cohort overlap/linkage, full user-facing study-comparison/report integration, design-specific appraisal, formal heterogeneity/meta-analysis methods and real-paper independent expert validation. Passing synthetic/software tests does not close scientific validation.

## Causal study-level synthesis and appraisal routing — 2026-12-09

- Implemented on PR #25: repeated records with the same study ID collapse; within-study opposing directions remain mixed; invalid directions are rejected; contradictory cohort IDs within one study exclude that study pending identity review.
- Shared known cohort IDs are treated as dependent; unknown cohort IDs are not assumed independent. Distinct IDs remain only a provisional independence signal, not proof of non-overlap.
- Evidence Lab UI now requires reviewer-confirmed direction and cohort identity; comparison is exportable and can be saved to a project artifact.
- Narrow framework routing selects RoB 2 for randomized intervention studies and ROBINS-I for non-randomized intervention studies. It selects guidance only; it does not perform appraisal or issue judgments.
- Still open: automated cohort resolution/overlap detection; complete signalling-question instruments and human adjudication; appraisal coverage for other designs/questions; multi-study effect synthesis/heterogeneity; DOI-held-out expert gold validation.
- Earlier PR head passed 807 tests / 27 skips / 33 subtests on Python 3.11–3.13 and 43 focused causal tests. New UI, mapping, validation and framework-routing changes require fresh CI on the current head.
- Guidance: Cochrane RoB 2 https://www.cochrane.org/learn/courses-and-resources/cochrane-methodology/risk-bias/about-risk-bias-2-rob-2 ; Cochrane ROBINS-I https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-25 .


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


## Causal query-time integration — 2026-12-09

- Implemented on the release-candidate branch: optional bounded extraction of causal propositions from retrieved abstracts is now connected to the New Research search path; the separate Gatekeeper pass is wired before causal directional ranking; claims and provenance are shown and saved with results.
- Integrity rule: only Gatekeeper-reviewed direct-causal/empirical-effect claims without hedging, negation or reverse-direction ambiguity can influence directional ranking. Association, null, hypothesis, insufficient and pending claims do not receive a causal boost.
- Validation pending: new tests have been added, but fresh CI on the current release-candidate head has not yet completed. Previous 821-pass evidence applies to an earlier head only.
- Still open: DOI-held-out independent expert adjudication; real-paper accuracy and calibration; automated cohort overlap resolution; complete design-specific appraisal instruments; formal multi-study statistical heterogeneity/meta-analysis; native Chromium/WebKit E2E and native macOS/Windows validation. Abstract-only extraction does not close full-text evidence coverage.


- PDF causal extraction now also receives the separate Gatekeeper pass using the cited page/chunk as local context. This closes the prior gap where uploaded-PDF propositions were quote-validated but not contextually adjudicated. Fresh regression validation is still pending.


- Mixed forward/reverse propositions within one paper now cause directional-ranking abstention rather than a forced winner. The new deterministic test is pending fresh CI validation.


- CI reproducibility: ubuntu-latest drifted to a hosted image where the apt package tesseract-ocr was unavailable to the job. Workflows are now pinned to ubuntu-24.04; exact-head rerun pending.


- Native Playwright browser smoke has been added to the Formidable Build CI definition. It remains unverified until the workflow is activated and the exact release-candidate head passes.


- Native Chromium smoke is now part of the existing Research Workspace CI as well as the Formidable Build CI definition; fresh browser execution remains pending.


- Software regression is now verified on the integrated application source: 53 focused causal tests and 831 full-suite passes per Python 3.11/3.12/3.13, with wheel/install smoke checks and artifacts. Native Chromium E2E remains pending.
- The Formidable Build CI and workflow_run failure debugger are prepared in PR #29/#34 but are not active until the corresponding workflow PR is approved and merged.

## Autonomous QA, parallel CI and event-driven debugging — 2026-12-09

| Gap | Status | Owner action |
|---|---|---|
| Scheduled QA not verified | Open — schedules execute only from `main`. The previous hourly cron produced one scheduled run ([48298584896](https://github.com/Gagan71-71/Project/actions/runs/48298584896)) in ~26 h. | Merge the main PR, then confirm a `schedule` run appears at :07 or :37 |
| Debugger/repair not active | Open — `main` still runs the previous responder (comments on #21) | Merge the main PR |
| Repair agent enabled mode untested | Open — no Anthropic credential secret; previous agent stopped with "CLAUDE_CODE_OAUTH_TOKEN is not set" ([48454572603](https://github.com/Gagan71-71/Project/actions/runs/48454572603)) | Add `ANTHROPIC_API_KEY`, set `ENABLE_CLAUDE_REPAIR=true`, re-run the repair self-test |
| Integration branch lacks the causal modules | Open — QA at `feature/causal-evidence-intelligence-2026-12-08` tip `b85e4d9` fails (missing `sycophancy_search.causal_propositions`, SHA-1 bandit findings) ([48451381535](https://github.com/Gagan71-71/Project/actions/runs/48451381535)) | Merge PR #34, then set `QA_TARGET_BRANCH` to the integration branch |
| Classifier is heuristic | Accepted — categories are marked provisional; an assertion failing inside a test is labelled product_code_defect even when the test was wrong (e.g. incident #36) | Human confirms root cause before closing |
| `cloud-engineering-agent.yml` | Pre-existing — actionlint: `permission-profile` is not an input of `openai/codex-action@v1` | Fix or retire (dispatch-only, out of scope) |
| Obsolete PRs #20, #26, #27, #28, #29, #30 | Not merged; #29 superseded by the main PR | Close after review |
| Scientific validation | Out of scope — synthetic tests prove software behaviour only | Expert-adjudicated evaluation set |

## 2026-12-10 update — remaining scientific/product gaps
- Critical: independent DOI-held-out expert-adjudicated validation, Gatekeeper calibration and real-paper provenance review.
- High: ontology-backed entity resolution and alias management; temporal causal links; mediation/moderation and feedback-loop analysis.
- High: formal random-effects meta-analysis with estimand compatibility, tau-squared, I-squared, prediction intervals, sensitivity analysis and dependence handling.
- High: automatic cohort overlap resolution and complete result-level risk-of-bias assessment.
- High: validated DML/CATE, IV and survival estimators with diagnostics and inference; V7 reference estimators were not adopted.
- High: ontology-backed entity resolution and alias management; current graph merges only exact case/whitespace-normalized entity labels.
- Critical: exact-head CI on PR #45, followed by integration QA; no merge or deployment has occurred.


## CI classifier gap update — 2026-12-11

- **Resolved in code, awaiting exact-head validation:** deliberate synthetic assertion fixtures were previously misclassified as `product_code_defect`.
- **Guardrail:** synthetic self-test failures are classified separately and cannot consume the transient retry or invoke the repair agent.
- **Remaining gate:** focused debugger tests and the full exact-head release matrix must pass before this item is accepted.


## Scientific assurance workstream update — 2026-12-11

- **Implementation added; validation pending:** reproducibility manifests, evidence integrity checks, conservative causal policy, domain-level appraisal validation, estimand alignment, DOI-held-out split/leakage audit, adjudication and adjudicated-only evaluation.
- **Still open:** real-paper independent expert adjudication, DOI-held-out test labels, calibration and accuracy reporting, external domain coverage and scientific acceptance thresholds.
- **Guardrail:** no model Gatekeeper output or synthetic fixture is scientific ground truth. Abstract-only analysis is not full-text review.


## Assurance validation refinement — 2026-12-11

The Scientific Assurance UI now requires a DOI split manifest to label results as held-out test evaluation. Real-adjudicated rows also need DOI identity and at least two reviewer records. Without these conditions the evaluator labels results as pilot/non-held-out and does not set scientific acceptance eligibility. Real-paper expert-labelled data remain an external dependency.


## Final implementation refinements — 2026-12-11

- Source hash is mandatory and must be a valid SHA-256; optional character offsets must match the exact quote.
- Incomplete Gatekeeper flags and malformed claim objects cannot become eligible.
- Uploaded-PDF workflow now surfaces deterministic provenance/policy status.
- Cross-study UI now exposes reviewer-confirmed estimand alignment fields.
- **Pending:** final-head CI, external independent expert adjudication and real-paper benchmark execution.


## Scientific reviewer safeguards — 2026-12-11

The held-out benchmark now requires valid DOI syntax, no DOI split leakage, real-adjudicated labels, two or more reviewers per case and explicit reviewer qualification/independence/COI-disclosure attestations. A distinct attested third reviewer is required for disagreements. External verification of reviewer identity/credentials and the real-paper gold set remain external dependencies.


## Scientific acceptance gates tightened — 2026-12-11

Scientific acceptance remains blocked unless every test case is source-grounded against supplied evidence records, every DOI belongs to the frozen test split, real adjudication and reviewer attestations are present, reviewer agreement is reported, and calibration inputs cover every case. The feature branch still requires exact-head CI validation and an external real-paper gold set.


## DOI source identity safeguard — 2026-12-11

The benchmark evaluator rejects missing/mismatched source DOI for each case. This closes the path where a valid quotation/hash from another paper could be misattributed to the held-out paper.


## Validation gap update — 2026-12-11

Resolved in test code: reproducibility manifest verifier import mismatch caused Python 3.11/3.12 collection errors. Commit `643eb317d16e3a5a538b990f7465623982ce1799` changes the test to import the exported `verify_reproducibility_manifest`. Fresh exact-head full matrix pending.


## Validation gap update — Gatekeeper fixture — 2026-12-11

Resolved in tests: two hedged/negated parametrized fixtures omitted required Gatekeeper flags, so the correct fail-closed result was `pending_review`. Updated the fixtures in commit `5d42c22078118363be640157d123f4c2f3e547a8`. Production policy is unchanged. Fresh exact-head validation pending.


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

## 2026-12-12 — independent scientific dataset operationalization

- Added a DOI-held-out dataset workflow with immutable/content-addressed split manifest, blinded test packet export, human review intake, third-reviewer resolution, provenance validation and held-out evaluation.
- Fixed scientific evaluator handling so third-reviewer-resolved cases contribute to metrics.
- Complete test-case adjudication is required for acceptance; unresolved and unreviewed cases remain visible and block eligibility.
- Dataset templates are empty by design. Real papers, reviewer labels, qualifications and attestations remain human-supplied. No synthetic data is relabelled as real adjudication.
- Exact-head full QA and independent reviewer operation remain pending.

## 2026-12-11 — Tailscale egress CI for the large-corpus benchmark (PR #84)

- Root cause of zero-job runs 48854837078, 48854879775, 48855431102 and 48858791111: the benchmark step's `env` held `HTTPS_PROXY`/`https_proxy` and `HTTP_PROXY`/`http_proxy`. GitHub compares env names case-insensitively, rejected the workflow file as having duplicate keys, and recorded a failed run with no jobs on every push. Reproduced in isolation (probe run 48860914063); third-party and tag-pinned action probes ran normally, so repository Actions policy was not the cause. The earlier 16:50 UTC zero-job runs were a separate defect: `${{ runner.temp }}` in job-level `env`. `Workflow lint` (actionlint) now runs on workflow changes.
- Verified on hosted runners (runs 48863585356, 48864215563): Tailscale join and Mac reachability PASS (path DERP-relayed, not direct); Squid port reachable; OpenAlex, Crossref, Hugging Face API and HF large-file CDN reachable through Squid; all 17 denial checks PASS with Squid's own `ERR_ACCESS_DENIED` (unapproved domains, suffix/lookalike names, RFC1918, loopback v4/v6, proxy self-loop, tailnet CGNAT, link-local and cloud metadata v4/v6, CONNECT to :8443 and :80, HTTP to :25). Semantic Scholar returned HTTP 429 through an allowed tunnel (provider rate limit, not a proxy failure).
- 5-topic end-to-end run 48864215563 succeeded: 1,000 provider records, 829 unique candidates, 10 ranking systems loaded and ranked, 160-record blind pool. Semantic Scholar contributed no records (5 provider errors, rate limit).

| ID | Gap / requirement | Classification | Status | Closure condition |
|---|---|---|---|---|
| G-21 | Runner must authenticate as a tag-scoped ephemeral CI node | Network security | Open (owner action) | Configure `TAILSCALE_OIDC_CLIENT_ID` and `TAILSCALE_OIDC_AUDIENCE` for a GitHub OIDC federated identity with `auth_keys` write scope and `tag:ci`; workflow enforces identity; identity check PASS |
| G-22 | Squid exposure outside the tailnet | Network security | Not tested from CI | On the Mac, 3128 listens only on 100.115.174.34 (`lsof -nP -iTCP:3128 -sTCP:LISTEN`) |
| G-23 | DNS rebinding through an allowlisted name resolving to a private address | Network security | Not tested | Controlled test name or Squid `dst` private-range denial confirmed for allowlisted domains |
| G-24 | Semantic Scholar unauthenticated rate limit (429) removes one of three providers | External data coverage | Open | Add `SEMANTIC_SCHOLAR_API_KEY` secret; provider records > 0 per topic |
| G-25 | 100 topics x 10 rankers ≈ 340 s/topic exceeds one 6-hour job | Benchmark operations | Addressed (sharded workflow) | Full dispatch completes all shards and merge reports 0 missing topics |
| G-26 | Model revisions recorded as null; models not pinned to a revision | Reproducibility / supply chain | Improved | Revisions now captured from the hub cache and shards run offline from one cache; pin explicit revisions in `EMBEDDING_SPECS`/`RERANKER_SPECS` to close |
| G-27 | Blind sheet row order revealed which system surfaced records; label columns ambiguous; no scorer for adjudicated labels | Scientific validity | Closed in branch | Identity-neutral order, explicit two-reviewer + adjudicator columns, `score_large_corpus_adjudication.py` with condensed-list metrics and judged@k coverage |
| G-28 | Other workflows reference actions by mutable tag; `cloud-engineering-agent.yml` passes an input the Codex action does not define | CI supply chain / correctness | Open | Pin to full SHAs; correct or remove the input |
| G-29 | Sibling branch `fix/tailscale-egress-proxy-main-2026-12-11` still has the duplicate proxy env keys | CI correctness | Open | Apply the same one-spelling fix if that branch is kept |

### 2026-12-12 update — full 100-topic run 48880445895

- All 5 shards passed the egress gate and processed all 20 of their topics, but only 48/100 topics received provider records (10,600 raw records, 8,920 unique, 194 provider errors). Each shard correctly reported `INSUFFICIENT_PROVIDER_COVERAGE` (exit 2).
- Cause: the proxy host went offline at about 22:30–22:45 UTC. From then on, every shard's topics took a constant ~326 s (request timeouts across OpenAlex, Crossref and Semantic Scholar at once). Smoke run 48886101756 then failed at the Tailscale join step because 100.115.174.34 did not answer ping at 22:45–22:49 UTC. This was a proxy-host outage, not a provider outage and not a Squid policy failure.
- The merge job (run from commit e5befc3) labelled the merged result as awaiting adjudication despite shard coverage failures; fixed by c52c5bd (merge now refuses ineligible shards).
- G-30 (new, addressed in branch): the benchmark now checks the proxy TCP endpoint before each topic and stops with `PROXY_UNREACHABLE`, so a host outage is not recorded as provider errors or spent as ~5 min of timeouts per topic. Closure: a full rerun with the Mac kept awake completes with ≥80% topic coverage in every shard.


## 2026-12-12 — Formidable real-corpus release hardening

- **G-21 — runner identity:** workflow now uses the Tailscale OAuth client inputs and explicitly requests `tags: tag:ci`; `TAILNET_IDENTITY_GATE: enforce` blocks any untagged identity. Owner must configure `TAILSCALE_OIDC_CLIENT_ID` and `TAILSCALE_OIDC_AUDIENCE` for a GitHub OIDC federated identity with `auth_keys` write scope and permission to create `tag:ci` nodes. No long-lived Tailscale client secret is stored.
- **Provider preflight:** every shard fails fast if `SEMANTIC_SCHOLAR_API_KEY` is absent, then validates an authenticated Semantic Scholar API request through Squid and requires HTTP 200 before retrieval. Credentials and proxy URL are never printed. This addresses known unauthenticated HTTP 429s without relaxing coverage thresholds.
- **Benchmark host availability:** the existing per-topic proxy liveness guard remains blocking and returns `PROXY_UNREACHABLE`; the Mac must remain awake, online and running Squid throughout the study.
- **G-22 — listener/public exposure:** still requires owner-side verification that Squid binds only to `100.115.174.34:3128` and is not exposed on LAN/public interfaces. CI inside the tailnet cannot prove public non-reachability.
- **G-23 — DNS rebinding:** still requires a controlled temporary hostname that is allowlisted only for the test and resolves at Squid to a private IP; expect an explicit Squid ACL denial. Do not use a production provider hostname.
- **Real-corpus completion:** not yet demonstrated. The previous full run processed 100 topic IDs but only 48 had provider records; all five shards failed their coverage gate. A new full run is blocked until the tagged runner identity, provider key and always-on proxy host are available.
- **Scientific adjudication:** not complete. Real DOI-held-out cases, independent reviewer identities/qualifications/COI attestations, distinct third-reviewer disagreement resolution and completed labels remain human-supplied evidence. No synthetic labels or reviewer attestations are generated by the application.
- **Release status:** no merge, deployment or scientific acceptance is claimed. Exact-head workflow-lint and smoke validation are required for this hardening commit.

## 2026-12-13 roadmap build: P1–P4, causal extensions, model-load diagnostics

Status: implemented on `integration/formidable-roadmap-2026-12-13`, synthetic
validation only. Each feature has a design doc with research basis, test-type
coverage, the gaps found and their root causes.

| Feature | Doc | Status |
|---|---|---|
| P1 Citation intelligence depth | docs/CITATION_INTELLIGENCE_2026-12-13.md | Implemented; app Citation Network tab uses the reconciled graph. Real-sample precision/recall unmeasured. |
| P2 Systematic-review workflow | docs/SYSTEMATIC_REVIEW_WORKFLOW_2026-12-13.md | Implemented in the library; UI still calls legacy functions. |
| P3 Representation and skew audit | docs/REPRESENTATION_AUDIT_2026-12-13.md | Implemented; not yet shown in the UI. Flag thresholds need independent statistical review. |
| P4 Competitive benchmark harness | docs/COMPETITIVE_BENCHMARK_PROGRAMME_2026-12-13.md | Harness only. The competitive evaluation stays open until real competitor outputs are collected and scored by the blinded LLM panel (`LLM_JUDGED`; not yet run). |
| Causal extensions | docs/CAUSAL_EXTENSIONS_2026-12-13.md | Claim-level checks only, not causal inference. Model extraction of mediation/moderation claims not built. |
| Model-load diagnostics | docs/MODEL_LOAD_DIAGNOSTICS_2026-12-13.md | Implemented, including benchmark invalidation of failed rankers. |

The independent cross-feature review (docs/INDEPENDENT_REVIEW_2026-12-13.md)
found 16 defects; all are fixed, with regression tests.

Open items: real-corpus and expert validation of every feature; real-corpus
benchmark blocked on a working Semantic Scholar API key; UI wiring for P2/P3
and the causal structure report; migration of the remaining redactors to
`secret_redaction.py`.
