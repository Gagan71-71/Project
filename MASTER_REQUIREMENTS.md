# Master Requirements — Research Intelligence Workspace

## Product objective
Provide a local research workspace that connects scholarly discovery, question interpretation, paper extraction, source-linked evidence assessment, study comparison, systematic-review support, project memory, citation mapping and research planning.

## Functional requirements
- FR-01 Scholarly discovery across configured metadata providers with query and retrieval provenance.
- FR-02 IASR interpretation comparison with explicit uncalibrated-score warnings.
- FR-03 PRI corpus-grounded candidate directions without unsupported novelty claims.
- FR-04 PDF text extraction with page provenance and optional OCR.
- FR-05 Table and figure extraction where source layout and configured tools permit.
- FR-06 Scientific claim and study-variable extraction constrained to supplied evidence IDs and verbatim quotes.
- FR-07 Claim assessment with conservative abstention when evidence or verifier is unavailable.
- FR-08 Two-study comparison and evidence-linked contradiction hypotheses requiring evidence from both studies.
- FR-09 Systematic-review protocol, deduplication, dual screening, adjudication and extraction provenance.
- FR-10 Persistent projects, chats, documents, artefacts, revisions and reviewer corrections.
- FR-11 Citation graph and saved literature snapshots, with explicit limits on provider coverage.
- FR-12 Research roadmap generation and export to JSON, Markdown and PDF.
- FR-13 Authenticated read-only REST API and local read-only MCP interface.
- FR-14 Workspace backup and guarded restore.
- FR-15 macOS and Windows launch and monitoring scripts.

## Non-functional requirements
- NFR-01 Preserve source and page provenance for extracted evidence.
- NFR-02 Treat uploaded paper text and model responses as untrusted input.
- NFR-03 Do not claim scientific correctness from quote matching alone.
- NFR-04 Keep local API bound to loopback by default; require a token for non-local binding.
- NFR-05 Reject unsafe project/chat identifiers before filesystem access.
- NFR-06 Keep secrets out of source control, project exports and release archives.
- NFR-07 Provide reproducible installation, tests, backup and recovery instructions.
- NFR-08 Clearly label synthetic, directional, live and expert-adjudicated evidence separately.
- NFR-09 Exclude local credentials and generated artifacts from autonomous workspace copies; do not inherit credential-bearing environment variables into agent/test subprocesses.
- NFR-10 Invoke configured agent executables without shell interpretation and document that child processes are not an OS-level sandbox.
- NFR-11 Ignore local environments, caches, build output, egg-info, runtime logs and secret material while preserving the checked-in `.env.example` and intentional benchmark/test fixtures.
- NFR-12 Never execute autonomous agent-generated code on the host; require a no-network container with a read-only root and isolated writable project mount for agent, test and benchmark subprocesses.
- NFR-13 Require explicit valid relevance labels before emitting benchmark metrics; missing or malformed labels remain unjudged.
- NFR-14 Require IASR/PRI model outputs to cite supplied passage IDs and verbatim excerpts, retaining source-field and available page/section/table/figure provenance.

## Acceptance boundary
A feature is implemented only when connected to the application or documented interface and covered by tests. Scientific accuracy, native OS compatibility, browser operation and live provider reliability require their own external validation evidence.

## Phase 1.4 — Access-aware evidence and research currency requirements

- **FR-ACCESS-01:** Resolve paper metadata and legal full-text locations using OpenAlex, Crossref, Europe PMC and optional DOI-specific Unpaywall lookup.
- **FR-ACCESS-02:** Expose explicit `METADATA_ONLY`, `ABSTRACT_ONLY`, and `FULL_TEXT_LOCATION_FOUND` states. A provider-reported location is not proof of download, reading, completeness or licence clearance.
- **FR-ACCESS-03:** Preserve publisher/repository host, landing page, PDF URL, OA indicator, version and licence metadata when supplied.
- **FR-ACCESS-04:** Never bypass authentication or paywalls. Provide lawful publisher/library/repository links only.
- **FR-ACCESS-05:** Keep topical relevance, evidence completeness and methodological assessment separate. Missing methods/results/limitations must be `NOT_ASSESSED`, never a zero or inferred weakness.
- **FR-EVIDENCE-05:** Support multi-PDF map/reduce extraction with per-document page coverage, unreadable-page reporting, page-linked verbatim candidate passages and stable evidence IDs.
- **FR-EVIDENCE-06:** Consolidation must preserve document identity and conflicting observations. It must not silently infer consensus or contradiction.
- **FR-EVIDENCE-07:** Optional model synthesis must validate each evidence ID and exact quotation against the extracted evidence register; provenance validation must not be represented as scientific correctness.
- **FR-CURRENCY-04:** Provide on-demand Crossref/OpenAlex DOI status checks and preserve provider responses, update-to relationships, timestamps, errors and limitations.
- **FR-CURRENCY-05:** Include bounded DOI status checks in scheduled project monitoring.
- **FR-CURRENCY-06:** A missing provider signal must not be interpreted as proof that no correction, retraction or expression of concern exists. Official publisher confirmation remains required.

## Phase 1.4.1 additions

- Local workspace operations must serialize read-modify-write changes across concurrently running local processes.
- Backup archives must not include internal lock or temporary files.
- Biomedical currency checks should inspect PubMed publication types and linked correction/retraction relationships where a DOI resolves to PubMed.
- Generic URL auditing must remain HTTPS-only, explicitly allowlisted and redirect-revalidated; public deployment requires enforced egress controls because application-level DNS validation alone is not connection pinning.
- Generic link checks require an operator-managed public egress proxy; every redirect is revalidated and non-public DNS answers are rejected. Browser and provider egress still require platform-level enforcement.
- The current distribution is local/single-user. Hosted multi-tenant operation is a separate product architecture and must not be implied by the local REST/MCP interfaces.

## Phase 2 security and validation acceptance criteria (2026-11-30)

- Managed outbound HTTP must make zero requests when `SYCO_PUBLIC_EGRESS_PROXY` is absent; each attempted request must use that proxy with ambient proxy inheritance disabled, exact host/HTTPS policy where applicable, bounded response bytes and no automatic redirect following. DNS checks reject any non-public answer; connection pinning is not satisfied by that check and requires proxy-side enforcement. Status: request routing controls implemented and covered by deterministic tests plus local fake-proxy TCP tests; real policy-proxy enforcement and DNS-rebinding resistance remain externally unverified.
- Autonomous execution runtime criteria remain: run the SHA-256-pinned image and observe network denial, read-only root, dropped capabilities, no-new-privileges, resource limits and workspace-only mounts; unavailable runtime/image must fail closed. Status: no Docker/Podman runtime available in this validation environment; runtime criteria are not verified.
- Scientific-quality acceptance requires independently adjudicated relevance/evidence labels and reported Precision@5/10, Recall@10, nDCG@10, evidence-support precision, unsupported-claim rate, duplicate precision/recall and inter-judge agreement. Comparative model-output evaluation is conducted through independent, blinded LLM adjudication using ChatGPT, Claude and Gemini. New human-labelled or human-adjudicated acceptance cases are not required for the current programme. Existing published benchmark annotations may be retained for conventional benchmark metrics, with their original provenance and split definitions preserved. LLM-panel results are labelled `LLM_JUDGED` (Track B) and never merged with published-annotation metrics (Track A); see `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`. Status: the LLM-panel benchmark has not yet been run; no metric claim is made from it.
- Document-processing acceptance requires manually checked lawful PDFs for text, scanned, multi-column, table, figure/caption, reference/supplementary and poor-scan strata, with extraction/OCR/provenance accuracy. Status: PyMuPDF was installed and synthetic fixture tests passed, but no representative corpus or Tesseract OCR runtime is available; no accuracy result is established.
- Browser/platform acceptance requires completed upload-to-export/persistence/recovery workflows in Chromium and WebKit, and native macOS/Windows launch validation. Status: local Streamlit screen and Access & Evidence navigation rendered; full browser engines and platform installation workflows remain unverified.


## Evidence provenance and workspace recovery requirements — 2026-12-01

- Evidence bundles must preserve stable evidence IDs, document SHA-256, DOI/URL identity, page and character offsets, exact passage hashes, extraction provenance, retrieval method/rank and whether a score was actually reported. Missing scores must never be converted to numeric zero.
- Bundle import must validate schema, canonical ordering, duplicate IDs, passage hashes, DOI/URL canonical forms, offsets, score consistency and the canonical content digest before persistence. Imported bundles remain separate project artefacts and must not be represented as source PDFs or scientific conclusions.
- Workspace backup and restore must include project-scoped research maps while retaining descriptor-relative no-follow traversal, path allowlisting, CRC/size preflight, destination conflict checks, rollback and no-partial-write behavior.
- Project names must be unique after Unicode NFC normalization and case folding at the storage boundary, not only in the Streamlit UI.
- Status: implementation and regression coverage added on the integration branch; full integration CI is the acceptance gate. Cryptographic bundle signing, native macOS/Windows and external scientific validation remain open.


## Final acceptance status — 2026-12-01

The integrated release candidate satisfies the automated engineering acceptance criteria for the local single-user evaluation build: research/security CI passes on Python 3.11/3.12/3.13; Chromium and WebKit each pass 26 real-app browser scenarios; project-name uniqueness, research-map backup/migration and evidence-bundle provenance/import are covered. Independent scientific validation, live provider/model services, native desktop platforms, OCR corpus accuracy, production network egress controls and container-runtime isolation remain external requirements and are not marked complete.


## Causal Evidence Intelligence — study-level independence requirement — 2026-12-09

- Repeated passages and reports for the same `study_id` must be aggregated as one study, not counted as independent evidence.
- Records sharing a known cohort identifier must not be treated as independent studies. Unknown cohort identity must remain explicitly unverified; different identifiers alone do not prove participant non-overlap.
- Conflicting results within one study must remain visible as within-study disagreement. Comparisons must preserve outcome/measurement mismatch and other comparability limitations rather than forcing a contradiction label.
- Engineering verification: PR #25 CI run 48417363835 passed focused causal tests (43) and full regression (807 passed, 27 skipped, 1 warning on each of Python 3.11/3.12/3.13). Automated cohort resolution and DOI-held-out independent expert scientific adjudication remain outstanding.


## Causal relationship intelligence — integrated search requirements

- FR-CAUSAL-SEARCH-01: New Research can optionally extract structured causal propositions from a bounded set of retrieved paper abstracts using the configured model client.
- FR-CAUSAL-SEARCH-02: Every accepted proposition retains exact quotation, paper identity, evidence ID, source hash, source field and extraction metadata.
- FR-CAUSAL-SEARCH-03: A separate contextual Gatekeeper pass must assess causal-vs-associational wording, direction, negation, hedging, uncertainty, confounding and scope before a proposition can influence causal-direction ranking.
- FR-CAUSAL-SEARCH-04: Association, null, hypothesis, insufficient, hedged, negated, reverse-ambiguous or Gatekeeper-pending claims must not receive a positive causal-direction boost.
- FR-CAUSAL-SEARCH-05: Query-time abstract extraction must be visibly labelled ABSTRACT_ONLY. Missing methods, results tables and full-text limitations remain NOT_ASSESSED.
- FR-CAUSAL-SEARCH-06: Search results display the relationship, Gatekeeper reasoning, caveats and exact source quotation. Saved papers and searches retain causal provenance.
- FR-CAUSAL-SEARCH-07: Model adjudication is not independent expert validation. Scientific accuracy requires a DOI-held-out, independently adjudicated evaluation set.

## Autonomous QA, parallel CI and event-driven debugging — 2026-12-09

- QA-1 One QA gate (`Causal Engine Autonomous QA`) runs on push to `feature/**` and `repair/**`, on pull requests into `feature/**`, on manual dispatch (optional `target_ref`) and every 30 minutes on schedule.
- QA-2 Scheduled runs test the application branch (`vars.QA_TARGET_BRANCH`, default `feature/formidable-integrated-release-2026-12-09`) at one resolved SHA, never main's own commit.
- QA-3 Independent jobs run concurrently: focused causal/Gatekeeper; full regression on Python 3.11, 3.12 and 3.13; Streamlit AppTest integration; native Playwright Chromium E2E; static analysis, dependency and security; package build, wheel validation and isolated install. Only `summary` waits for all of them and reports every outcome.
- QA-4 A browser job that executes zero browser tests fails (no silent skips).
- DBG-1 Every failed QA run produces exactly one durable `ci-incident` issue keyed by run ID, linked to the run and source commit, with failed jobs/steps, failing tests, sanitized log excerpts and a reproduce block. Classes: product_code_defect, test_defect, dependency_environment, infrastructure_transient, configuration_permission.
- DBG-2 Transient failures are re-run at most once (attempt 1 only). A passing re-run is recorded on the incident and never closes it.
- REP-1 Autonomous repair is disabled unless `vars.ENABLE_CLAUDE_REPAIR == 'true'` and an Anthropic credential secret exists. It reproduces first, must add a regression test, runs focused + full regression + audit + build, opens a draft PR and never merges or deploys. One attempt per failed run, daily cap, never on `repair/**` or forks.
- Software validation is separate from scientific validation; synthetic tests do not establish scientific accuracy.

## 2026-12-10 causal graph integration addendum
- The application must project only Gatekeeper-reviewed, exact-source-grounded propositions into its causal evidence graph.
- Every accepted graph edge must retain paper ID, proposition ID, evidence ID, exact quotation, page/section, source hash and Gatekeeper assessment.
- Association, null, hypothesis, reverse-direction and insufficient findings must remain distinguishable from causal edges and must not participate in default causal traversal.
- Graph construction, serialization and traversal must be deterministic, schema-versioned and fail closed on missing provenance or ineligible claims.
- The graph must be integrated into the existing PDF evidence workflow, not delivered as a standalone demo.
- Scientific accuracy, independent expert adjudication and production readiness remain separate acceptance gates.


## CI failure-classification guard — 2026-12-11

- CI-owned deliberate self-test fixtures must be classified as `synthetic_test_failure`, not as product defects or transient infrastructure.
- Synthetic fixture failures are non-retryable and non-repairable; preserve the run evidence for human review.
- This software-control requirement does not alter scientific acceptance: synthetic tests are not expert validation.


## Scientific assurance expansion — 2026-12-11

The integrated Formidable build now includes a seven-part assurance layer: (1) source/evidence integrity checks, (2) deterministic causal-policy abstention, (3) estimand-level study alignment, (4) explicit abstention reasons, (5) content-addressed reproducibility manifests, (6) CI/automation controls, and (7) DOI-held-out independent scientific evaluation support. See `docs/SCIENTIFIC_ASSURANCE_FRAMEWORK.md`.

Scientific outputs remain unconfirmed. Blinded LLM-panel adjudication (`LLM_JUDGED`) is the current comparative evaluation method; it is model judgement, not expert validation, and does not confirm individual outputs. Model Gatekeeper review is contextual model review, not expert validation. Abstract-only analysis cannot claim full-text methods/results/limitations review. No universal study-quality score is permitted.


## Assurance integration refinement — 2026-12-11

The uploaded-PDF causal workflow now displays deterministic provenance/policy status for each proposition. It distinguishes full-text availability from human full-text review. The Scientific Assurance page accepts a frozen DOI split manifest and only labels evaluation as DOI-held-out when all real-adjudicated cases map to test DOIs and at least two reviewers are recorded.


## Final feature-branch integration note — 2026-12-11

The uploaded-PDF causal proposition panel now shows deterministic claim-level evidence integrity and policy abstention. The Evidence Lab adds reviewer-entered estimand, population, exposure, comparator, outcome, measurement, timeframe and analysis-method fields before pairwise alignment. Source hashes are mandatory in the deterministic assurance validator; quote offsets are checked when supplied. Full-text availability is distinct from human review.


## Reviewer and DOI safeguards — 2026-12-11

DOI splits reject malformed DOI identifiers. Held-out scientific acceptance requires real-adjudicated cases, frozen test DOI membership, at least two reviewers per case, and explicit qualified-expert, independence and conflict-of-interest disclosure attestations. Disagreement requires a distinct third reviewer with the same attestations. These are recorded declarations, not external credential verification.


## Scientific acceptance gating — 2026-12-11

The benchmark gate now requires source-record validation of each evidence ID, quote, SHA-256 and page; frozen DOI test assignment; real-adjudicated labels; two or more attested reviewers; reviewer agreement reporting; and complete confidence coverage for calibration. No missing component can be treated as passed.


## Source-to-paper identity — 2026-12-11

Real-paper benchmark grounding must bind each evidence passage to the case DOI, in addition to exact evidence ID, quote, SHA-256 and page locator. Evidence borrowed from a different paper is rejected.


## Validation incident — reproducibility verifier import — 2026-12-11

The first full-regression attempt on the assurance candidate exposed a test collection error: the test module imported `validate_reproducibility_manifest`, while the implemented public function is `verify_reproducibility_manifest`. This was a test harness symbol mismatch, not a product runtime defect. The test import was corrected in commit `643eb317d16e3a5a538b990f7465623982ce1799`. Fresh exact-head CI is pending; prior-head results are not reused.


## Gatekeeper fixture validation incident — 2026-12-11

A later Python 3.13 regression run found two test-fixture failures: hedged/negated cases supplied incomplete Gatekeeper flags, while the policy correctly failed closed to `pending_review` unless all three boolean flags were present. Updated the fixtures to include all flags and retained the separate regression proving incomplete assessments remain pending. Test fix commit: `5d42c22078118363be640157d123f4c2f3e547a8`. Benchmark input examples also now show DOI-bound source records and required case evidence fields. Fresh exact-head CI pending.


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

## 2026-12-12 — independent scientific dataset requirements

> Superseded for the current programme (2026-12-17): the reviewer requirements below describe the optional DOI-held-out review kit as built; human adjudication is no longer a required gate; see `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`.

- Freeze DOI-grouped train/development/test assignments before model evaluation; preserve a content-addressed manifest binding case IDs, canonical DOI mapping and the source-evidence file hash.
- Export blinded test packets containing only the claim and source context; exclude model labels, model confidence and system identity.
- Require two distinct primary reviewers per test case, explicit qualification basis, independence and COI disclosure attestations, rationale and confidence.
- Require a distinct third reviewer only for disagreements; retain unresolved and unreviewed cases and block scientific acceptance until every test case is resolved.
- Validate exact DOI, quotation, source SHA-256, page, section and character offsets before packet export and evaluation.
- Reviewer attestations are not external credential verification. Real cases and labels must be supplied by independent humans; synthetic fixtures remain engineering tests only.
- Record model ID, model-configuration SHA-256, exact prompt SHA-256, code revision, software versions, run timestamp and random seed in a content-addressed reproducibility manifest; never store prompt secrets or raw credentials.
