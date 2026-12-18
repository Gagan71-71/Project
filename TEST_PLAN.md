# Test Plan — Independent Audit

## Automated software tests
- Full pytest regression suite.
- Focused workspace-store path validation tests.
- REST API authentication, content-type, invalid-query and path traversal tests.
- MCP initialize/tool discovery/unknown-method tests.
- PDF extraction provenance and cache tests.
- Backup/restore and malicious archive tests.
- Compile/AST and macOS shell syntax checks.

## Runtime and integration tests
- Install declared dependencies in a clean Python 3.11+ environment.
- Launch Streamlit and exercise all eight navigation sections.
- Browser E2E: search, save project, upload PDF, extract, assess evidence, compare studies, systematic-review workflow, chat, roadmap, export and restore.
- Test missing credentials, provider outage, malformed model JSON, oversized uploads and corrupted PDFs.
- Exercise REST and MCP from actual clients.

## Scientific validation
- Freeze multi-disciplinary paper sets and search queries.
- Blind judges to platform identity.
- Comparative model-output evaluation is conducted through independent, blinded LLM adjudication using ChatGPT, Claude and Gemini. New human-labelled or human-adjudicated acceptance cases are not required for the current programme. Existing published benchmark annotations may be retained for conventional benchmark metrics, with their original provenance and split definitions preserved.
- Score relevance, claim support, contradiction type, study-variable extraction and roadmap usefulness with the LLM panel in `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md` (no model judges its own output; results labelled `LLM_JUDGED`).
- Report published-annotation metrics (Track A) and LLM-panel results (Track B) separately; never merge them.
- Report precision/recall, nDCG, calibration, abstention quality, false support and false contradiction rates, and inter-judge agreement.

## Security and resilience
- Path traversal, malicious ZIP, prompt injection, unsafe URL/redirect, token handling and local bind checks.
- Verify autonomous workspace copies omit `.env` variants, credential/key material and generated build state while retaining intentional data, benchmark fixtures and tests.
- Verify agent commands use argument parsing without shell interpretation and that child subprocess environments exclude credentials and point `HOME` at the isolated workspace.
- Verify workspace copy preserves `.env.example` while excluding `.env`, secrets and generated state.
- Assert agent/test/benchmark commands require a no-network container with only the isolated workspace writable; test unavailable runtime/image blocks without host fallback.
- Test outbound-link validation with malformed URLs, IP/private/loopback/IPv6 cases, mixed DNS answers, redirect downgrade/private targets, redirect loops and missing proxy policy.
- Verify diagnostic and provider URLs redact API keys, access tokens, signatures and contact query values.
- Test benchmark metrics remain unavailable for absent, malformed or out-of-range labels; normalize DOI field and DOI resolver URL duplicates.
- Test IASR and PRI reject unknown evidence IDs and non-verbatim quotes, expose source provenance, and abstain when evidence is insufficient.
- Test that duplicate evidence/page IDs and duplicate IASR/PRI paper identities are rejected before model invocation; blank passages never reach a verifier; zero candidate limits do not promote a passage.
- Test backup restore preflights CRC integrity before writes and rejects duplicate archive paths and non-portable separators without leaving partial output.
- Check `.gitignore` coverage while confirming `.env.example` remains includable and research fixtures remain unignored.
- Backup/restore into clean workspace.
- Native macOS and Windows installation and upgrade tests.
- Multi-user load only after a supported shared database and auth model exist.

## Phase 1.4 additional test cases
- DOI normalization for DOI URL, `doi:` prefix and malformed identifiers.
- Mock OpenAlex best-OA location, Crossref metadata and Europe PMC no-full-text response.
- Assert a listed OA location is not represented as downloaded/read or licence-cleared.
- Multi-PDF map stage retains per-document identity, page numbers and stable evidence IDs.
- Coverage ledger reports unreadable pages and extraction coverage independently of semantic recall.
- Reduce stage preserves distinct documents and does not infer contradiction or consensus.
- Model synthesis rejects unknown evidence IDs and non-verbatim quotations.
- Crossref update-to correction signals are surfaced with publisher confirmation requirement.
- Discovery ranking reports access and methodological status independently; missing full text is not treated as a methodological zero.
- App integration and scheduled monitor source-level integration checks.


## Cloud-agent branch follow-up

- Browser request policy unit tests: synthetic origin, allowlisted HTTPS, disallowed host, HTTP downgrade, hostname-suffix confusion, URL credentials and non-default port.
- Playwright guard integration check: assert the route handler is installed at browser-context scope so the separate navigation page is covered.
- Residual DNS rebinding test remains an external security requirement until connections are pinned or egress is enforced at the network boundary.

## 2026-11-29 backlog additions

- Synthetic IASR/PRI evidence-ID and quote validation tests are local-only; substantive support, contradiction and undercoverage accuracy is scored by the blinded LLM panel (`LLM_JUDGED`) or against published annotations, reported separately.
- Benchmark fixture metrics may use explicit prior screening labels only when clearly marked directional; no benchmark score represents expert ground truth without adjudicated labels.
- The Playwright smoke test uses the managed Chromium path when installed. Full UI E2E still requires a browser binary and a permitted local Streamlit bind.
- Pre-merge audit regressions: title-only evidence cannot ground PRI/IASR; DOI/OpenAlex aliases are duplicate identities; backup refuses symlinks; restore rejects case/Unicode collisions, reserved names, file/ancestor conflicts and existing parent-file conflicts before any write.

## Phase 2 security/real-world acceptance (2026-11-30)

- For each outbound request class (provider, model, metadata, citation, browser audit), verify absent proxy gives zero socket/DNS/provider activity; configured proxy is the only connection target; environment proxy variables cannot override it; redirects are rejected or individually revalidated; bodies are bounded; secret-bearing errors/diagnostics are redacted. Deterministic mocks are supplementary; actual local proxy TCP tests prove process-to-proxy routing only. Real gateway tests must separately prove gateway-side public-IP enforcement and rebinding resistance.
- Container acceptance: execute the configured SHA-256 image under Docker/Podman and inspect network, root filesystem, capability, no-new-privileges, resource, mount and host-access behaviors. Missing runtime/image is a blocked result, not a pass.
- Scientific acceptance: use published annotations (Track A) or independent, blinded LLM adjudication (Track B, `LLM_JUDGED`) under a preregistered rubric, reported separately; report P@5/P@10, R@10, nDCG@10, support precision, unsupported-claim rate, duplicate P/R, and inter-judge agreement with sample sizes and disagreement resolution.
- PDF acceptance: manually verify examples by document stratum (born-digital, scan, columns, tables, figures, references/supplements, poor scan); report text/OCR and page/citation provenance accuracy against truth. Synthetic PDF fixtures test code paths only.
- Browser acceptance: complete upload, extraction, search, filter, evidence review, export, persistence and recovery in Chromium and WebKit; cover local macOS and Windows launch where available. This run only rendered local UI screens and is not full workflow acceptance.

## QA / integration / release CI additions (2026-12-01)

- Run a fixture-driven integrity benchmark test using one Engine, one Consensus and one Scopus CSV row. The default harness must remain offline, emit explicit `not_tested` states, preserve source fixture bytes, and write only to a caller-selected output directory.
- Verify the benchmark's external registry/URL path is reachable only when `--live` is explicitly supplied; use a stub in the test, not live network access.
- Run the same real Streamlit workflow in Playwright-managed Chromium and WebKit: all eight navigation sections, project creation, synthetic PDF upload/extraction, page-level evidence save, process restart, project JSON export, workspace backup and restore into a clean workspace, and restored PDF SHA-256 verification. Keep provider/model calls out of this test.
- Capture browser console errors, page errors, failed requests and HTTP error responses with URL query strings redacted; save a Playwright trace for each engine and a screenshot when a browser workflow fails. Upload diagnostics with the JUnit and wheel evidence.
- In every Python 3.11/3.12/3.13 CI matrix job, compile all application/test sources, build the wheel, verify ZIP integrity, install it into an isolated target directory, import the installed package from that target, and assert both console entry points and required licensing package data are present.
- Keep GitHub Actions permissions at `contents: read`; retain JUnit and wheel artifacts for seven days. CI pass claims require inspection of all matrix jobs and their relevant logs.
- This browser workflow is a deterministic Linux CI integration acceptance path for the covered synthetic data and local workspace operations. It does not establish provider-backed search, live model behavior, representative PDF/OCR accuracy, native macOS/Windows launch, or external-service acceptance.


## QA browser backup/restore acceptance (2026-12-01)

- Extend the Playwright Chromium workflow after the synthetic PDF upload/extraction/save and same-workspace process restart: download a complete workspace ZIP from Settings, verify archive CRC plus project-manifest and original-PDF entries, and restore through the Settings uploader into a separate clean workspace directory.
- After restore, reload the app, open the restored project, export its JSON, verify the source-document artifact and stored path, then compare the restored PDF bytes and SHA-256 against the original synthetic upload.
- Keep this test offline and deterministic. It validates the Linux/Chromium application workflow only; it does not close WebKit, native macOS/Windows, live provider/model, container-runtime or expert scientific validation.


## QA cross-engine browser diagnostics and CI runtime — 2026-12-01

- Parameterize the full temporary-Streamlit Playwright workflow across Chromium and WebKit; do not infer WebKit compatibility from Chromium results.
- Start tracing at browser-context scope so navigation, upload, extraction, persistence, restart, backup and restore are represented in each engine's trace.
- Record console errors, page exceptions, failed requests and HTTP error responses. Redact URL query strings and common credential-shaped values before writing diagnostic JSON.
- Save a screenshot on failure and a trace for each engine; upload both under the per-version CI evidence artifact.
- Use current Node 24 GitHub Actions releases and disable persisted checkout credentials because the test/build job does not need Git authentication. Keep workflow permissions at contents: read.


## QA browser evidence gate and CI concurrency — 2026-12-01

- Parse the generated JUnit XML after the browser suite and require exactly one successful parameterized full-workflow case for each browser: `[chromium]` and `[webkit]`. A missing or skipped browser case is a CI failure.
- Require each engine's Playwright trace ZIP and diagnostics JSON. Validate trace ZIP CRCs and the diagnostics browser identity plus the four expected diagnostic arrays before packaging evidence.
- Publish per-engine console-error, page-error, failed-request and HTTP-error counts in the GitHub Actions step summary. Diagnostics are evidence for review, not an automatic assertion that every browser/network warning is a product defect.
- Validate automation branches on pull_request events only; reserve push-triggered CI for main. This avoids duplicate three-version browser matrices when a PR branch receives a push. Keep concurrency groups scoped to head repository and branch so unrelated branches do not cancel each other.
- Keep the three-version matrix, `contents: read`, non-persisted checkout credentials, deterministic offline fixtures, and no secret or deployment permissions.



## QA diagnostic redaction regression cases — 2026-12-01

- Verify browser diagnostic URL normalization removes URL user-info, query parameters and fragments while preserving the safe scheme/host/path.
- Verify diagnostic text redacts JSON-style and header/assignment forms for API keys, access/refresh tokens, client secrets, authorization bearer/basic values, passwords and generic tokens.
- Verify URLs embedded in console/page/request error text are normalized before diagnostic JSON is written.
- Keep the existing 2,000-character diagnostic bound. These tests validate common credential patterns; they are not a proof that every arbitrary secret format can be identified.
- Validate the tests in the full Python 3.11/3.12/3.13 browser CI matrix and require the Chromium/WebKit JUnit, trace CRC and diagnostics-structure gate to pass.


## Cross-browser integration criteria

- The full Python regression matrix runs without downloading browsers; the dedicated browser workflow runs the real E2E suite separately on Chromium and WebKit.
- Both browser jobs must pass all scenarios, including research-map backup/restore, and retain valid Playwright traces, screenshots and diagnostics.
- Workspace backup must include research maps under the workspace root; restore must preserve descriptor-relative no-follow, path allowlist, CRC preflight, size limits, rollback and no-partial-write guarantees.
- Project-name uniqueness is enforced by both the Streamlit UI and the storage layer.


## Final integrated acceptance results — 2026-12-01

- Research Workspace CI: PASS — 738 passed, 27 skipped on Python 3.11, 3.12 and 3.13; package build and isolated wheel installation verified.
- Security Platform CI: PASS — 739 passed, 26 skipped on Python 3.11, 3.12 and 3.13; 28 subtests passed.
- Chromium browser E2E: PASS — 26 passed.
- WebKit browser E2E: PASS — 26 passed.
- Research-map backup and legacy migration: required unit and browser tests pass.
- Evidence bundle provenance and UI round trip: unit and browser tests pass, including page character offsets and Evidence Lab loading.
- Store-level project-name uniqueness: regression test passes.

External acceptance remains open for native macOS/Windows, Firefox, live scholarly providers and model endpoints, OCR accuracy on a representative scanned corpus, near-200 MB upload testing, concurrent sessions, Docker/Podman runtime isolation, proxy-side DNS/IP pinning and independent expert-adjudicated scientific gold. No scientific-quality or retrieval-quality metric is certified by the provisional label fixture.


## Causal study-level synthesis regression cases — 2026-12-09

- Repeated passages/reports with one `study_id` collapse to one study.
- Distinct study IDs with a shared known cohort ID are not counted as independent.
- Missing cohort identity yields an independence-unverified candidate, never a confirmed independent conflict.
- Opposing passages within one study are retained as a mixed within-study assessment.
- Missing study identity is rejected; empty input remains safe.
- Different outcome definitions are classified as not comparable, not as a direct contradiction.

## Causal study-level synthesis and appraisal routing — 2026-12-09

- Same-study repeated reports collapse to one study-level record.
- Within-study opposing directions are retained as mixed; no duplicate independent-study count.
- Shared known cohorts are treated as dependent; unknown cohort identity blocks confirmed independence.
- Conflicting cohort IDs for one study exclude it from synthesis and are surfaced for identity review.
- Invalid direction values are rejected.
- Quote-validated extraction maps to the study comparison contract; absent descriptors remain unknown and missing finding text abstains.
- Evidence Lab requires reviewer confirmation of direction and cohort identity, then supports JSON export and project persistence.
- RoB 2 / ROBINS-I routing is design- and question-aware; unsupported designs and non-intervention questions abstain. No automated appraisal judgments are produced.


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


## Causal query-time integration tests

- Use deterministic fake model clients to test extraction and Gatekeeper as separate calls.
- Assert exact quote, source hash, evidence ID and abstract-only source field are preserved.
- Assert direct causal/empirical claims receive directional alignment only after a valid Gatekeeper verdict.
- Assert association, null, hypothesis, insufficient, hedged, negated, reverse-ambiguous and Gatekeeper-failed claims receive no positive causal-direction boost.
- Assert reverse-direction-only claims are distinguished from forward-aligned claims.
- Assert the extraction budget bounds model calls across all search iterations.
- Assert missing abstracts and model/Gatekeeper failures do not discard the scholarly search and are reported in capability diagnostics.
- Assert the UI displays the exact quote, Gatekeeper status/reasoning and ABSTRACT_ONLY warning, and saved results preserve causal provenance.
- Run the focused causal suite, full Python 3.11/3.12/3.13 regression matrix, app integration tests, static/security audit and isolated wheel smoke test.
- Keep DOI-held-out expert-adjudicated scientific validation separate from synthetic software tests.


- Verify PDF Gatekeeper context is the exact page/chunk referenced by the proposition evidence ID, including repeated chunks from one page and derived hash IDs.
- Verify a malformed Gatekeeper response remains pending and cannot affect directional ranking.


- Assert a paper containing both Gatekeeper-reviewed forward and reverse propositions receives a neutral mixed-direction status and no directional boost or penalty.


## Native browser integration

- Launch the Streamlit application in a clean headless process with embeddings disabled.
- Use Playwright Chromium to verify New Research renders the causal-extraction control.
- Navigate to Evidence Lab and verify the multi-study PDF upload control is present.
- Run this smoke independently from Streamlit AppTest and the Python unit/regression matrix.


- Execute the native browser smoke in both the existing Research Workspace CI and the new Formidable Build CI app-integration job; keep it isolated from the full Python matrix via RUN_NATIVE_BROWSER_E2E.

## Autonomous QA, parallel CI and event-driven debugging — 2026-12-09

Automation self-test (branches `feature/qa-selftest-*`, never merged; deliberate failures never touch an application branch):
1. Push-triggered QA on the self-test branch — all jobs succeed.
2. PR-triggered QA (draft PR into the self-test branch) with a synthetic failing test.
3. Manual `workflow_dispatch` with the default target.
4. Scheduled run — verifiable only after merge to `main`.
5. Concurrency — job start times of independent jobs within seconds; summary reports overlap.
6–8. Synthetic failure → debugger (dispatched with `run_id`) → incident with SHA/job evidence → re-processing updates the same issue.
9. Transient: test fails only on attempt 1 with a connection-reset signature → one re-run → pass recorded, incident stays open; persistent variant proves no second re-run.
10–12. Repair agent disabled mode; enabled mode and repair PR require a credential.
13. Fix → re-run green (browser test defect fixed and re-verified).
14. Artifacts uploaded with 14-day retention (30 for repair evidence).
15. Secrets: QA and debugger reference no secrets; the Anthropic credential appears only in the repair `agent` job.
Debugger unit tests: `python -m pytest -q .github/ci` (24 tests; also run in CI).

## 2026-12-10 causal graph test additions
- Deterministic graph construction and stable entity/edge IDs.
- Provenance completeness and source-hash requirement.
- Fail-closed rejection of pending, failed, unreviewed, hedged, negated, reverse-ambiguous and unprovenanced claims.
- Association/null/hypothesis edges excluded from default causal traversal.
- Directed multi-hop path retrieval preserves every supporting evidence span.
- Graph schema validation and deterministic JSON round-trip.
- Negated causal language adversarial cases.
- Integration test verifies graph creation during Gatekeeper adjudication.
- Execute focused tests, complete Python matrix, Streamlit AppTest, browser E2E, static/security checks and package validation on exact PR head.


## Failure debugger regression additions — 2026-12-11

Add and run the following exact-head tests:
1. The deliberate `tests/test_qa_selftest_synthetic.py` assertion marker maps to `synthetic_test_failure`.
2. A synthetic marker remains non-retryable when the same log also contains a network-reset signature.
3. A synthetic failure in one job outranks a transient-looking failure in another job, preventing a run-level retry.
4. Existing product-frame, test-collection, dependency, configuration and true-transient classifications remain unchanged.

The release gate remains the focused debugger suite plus full Python 3.11/3.12/3.13, app integration, browser, static/security and package validation.


## Scientific assurance test additions — 2026-12-11

Run `tests/test_scientific_assurance.py` and Streamlit navigation tests on the exact feature SHA. Required cases: deterministic manifest under record reordering; manifest tamper detection; secret-key exclusion; exact quote/evidence ID/hash/page validation; abstract-only scope; abstention for association/null/hypothesis/reverse/hedged/negated/pending; human-review eligibility without scientific verdict; domain appraisal evidence requirements; estimand alignment and cohort dependence; DOI group split and leakage detection; adjudicated-only metrics and false causal-upgrade rate; two-reviewer agreement and unresolved disagreement; UI navigation.

Then run focused causal tests, full Python 3.11/3.12/3.13 regression, Streamlit AppTest, Chromium E2E, static/security and package/wheel smoke. Scientific acceptance additionally requires real DOI-held-out independent expert adjudication; synthetic tests do not satisfy it.


## Held-out and PDF-policy regression additions — 2026-12-11

Add exact-head coverage for batch PDF claim provenance/policy; abstract source scope; full-text availability versus human review; DOI test-only membership; missing DOI; invalid split manifest; reviewer count below two; adjudicated-only metrics; and Streamlit controls for DOI manifest upload and appraisal validation. Scientific acceptance must remain false for pilot or synthetic cases.


## Final-head tests — 2026-12-11

Final head `091711c0010f372b7e958a996e58120c8b397f9b` includes additional tests for missing/malformed source hashes, character offset mismatch, incomplete Gatekeeper assessment and batch policy boundaries. Verify the uploaded-PDF policy display and reviewer-entered estimand alignment via Streamlit AppTest, then require the complete exact-head matrix.


## DOI and reviewer attestation tests — 2026-12-11

Cover malformed DOI rejection, canonical DOI leakage, reviewer metadata completeness, repeated-reviewer conflicts, distinct third-reviewer adjudication, and scientific acceptance ineligibility when any case lacks qualification/independence/COI attestations.


## Final benchmark acceptance regression — 2026-12-11

Test exact quote/evidence-ID/hash/page validation for every benchmark case; malformed/missing source references; DOI syntax and leakage; real-adjudicated labels; two attested reviewers and distinct attested third-reviewer disagreement resolution; reviewer agreement output; complete calibration coverage; and negative cases where any one gate is absent. Scientific acceptance must remain false when any condition is missing.


## DOI-to-source provenance tests — 2026-12-11

Test that benchmark evidence records with a missing DOI or a DOI different from the case DOI fail grounding, even when the quotation and SHA-256 otherwise match.


## Regression test harness incident — 2026-12-11

Observed: Python 3.11 and 3.12 full regression failed during collection with ImportError for `validate_reproducibility_manifest`. Root cause: the test referenced the wrong public function name; implementation exports `verify_reproducibility_manifest`. Fix: corrected test import/calls in `643eb317d16e3a5a538b990f7465623982ce1799`. Re-run focused assurance suite and full matrix on the final exact SHA; do not retry the prior run blindly.


## Gatekeeper policy regression fixtures — 2026-12-11

Test complete boolean flag payloads for hedged, negated and reverse-direction Gatekeeper results. Also retain the negative case where incomplete flags must remain `pending_review`. The two initial failures were fixture defects, not policy defects. Verify all Python versions on the repaired exact head.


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

## 2026-12-12 — scientific adjudication dataset tests

- Verify frozen split manifest integrity, canonical DOI mapping, case membership, evidence-file SHA-256 and no DOI leakage.
- Verify blind packet redaction of predicted labels, confidence and system identity.
- Verify exact DOI/quote/hash/page/section/offset checks before packet export.
- Verify two distinct primary reviewers, explicit qualifications, independence, COI declaration, rationale and confidence.
- Verify duplicate reviewer submissions are rejected and third reviewers are distinct and used only for disagreements.
- Verify third-reviewer-resolved cases contribute to metrics; unresolved and unreviewed test cases block acceptance.
- Run the full Python 3.11/3.12/3.13, focused causal, Streamlit, Chromium, static/security and package matrix on the exact final commit.
- Verify model/config/prompt hashes, software version, code revision, random seed and model-run timestamp are retained in the content-addressed reproducibility manifest without storing prompt/config contents.
