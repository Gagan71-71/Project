# Architecture — Research Intelligence Workspace

## Runtime
- Eight-section Streamlit local user interface (`app.py`): New Research, Access & Evidence, Evidence Lab, Systematic Review, Projects, Chats, Research Map and Settings.
- Python package under `src/sycophancy_search/` for discovery, ranking, evidence, PDF extraction, systematic-review, citation graph, roadmap and persistence logic.
- File-backed `WorkspaceStore` stores project/chat JSON, source documents, monitor snapshots and analysis artefacts.
- Optional OpenAI-compatible HTTPS model client for claim extraction, evidence assessment, contradiction explanations, IASR, PRI, project chat, figure interpretation and roadmap placement.
- Authenticated loopback REST API (`api_server.py`).
- Local read-only MCP stdio server (`mcp_server.py`).
- Scheduled literature refresh scripts for macOS LaunchAgent and Windows Task Scheduler.
- Installed CLI entry points `sycophancy-search` and `sycophancy-link-audit` are declared in `pyproject.toml`; editable installation registers the `src/` package and these commands.
- The macOS and Windows application launchers install the package in editable mode alongside the runtime requirements.

## Data flow
Research question → provider retrieval → ranking/interpretation → project save → PDF extraction → evidence chunks → model-assisted extraction/assessment → reviewer correction → citation/monitor snapshots → roadmap/export.

## Trust boundaries
- Provider metadata, uploaded papers, PDF text and model output are untrusted.
- Evidence IDs and verbatim quote checks establish traceability to supplied text, not scientific validity.
- Model outputs are advisory and require human review.
- REST is loopback-bound by default and bearer-token protected for `/v1/*`.
- MCP executes locally with the OS permissions of the configured client process; connect only trusted clients.
- Project data is local and single-user oriented; concurrent multi-user service guarantees are absent.
- The autonomous cycle omits `.env` and secret/config files, credential directories, private-key files and generated artifacts from its isolated copy while retaining `.env.example`, tests, research fixtures and benchmark data. Child environments are allowlisted and commands use argv without a shell.
- Configured agent, test and benchmark commands run only through Docker/Podman with networking disabled, read-only root, dropped capabilities, no-new-privileges, resource limits and the isolated workspace as the only writable mount. Missing runtime/image blocks execution; no host fallback occurs. Container image/runtime provenance remains an operator responsibility.
- The currently executing autonomous run directory is excluded from its nested source copy, preventing recursive copy growth while preserving earlier reports.
- Generic publisher-link checks fail closed unless an explicit `SYCO_PUBLIC_EGRESS_PROXY` is configured. URL syntax and DNS results are checked and redirects are revalidated; the proxy must itself enforce public-address-only egress because local DNS validation is not connection pinning. Browser and fixed-provider clients are separate egress paths.
- IASR evidence units carry deterministic IDs and source field/sentence plus available page, section, table and figure locators. Model-assisted IASR and PRI accept only supplied evidence IDs with exact quoted substrings; this establishes traceability, not scientific support accuracy.
- Benchmark relevance metrics are withheld when no valid explicit 0/1/2 labels are present. The Engine dataset has no independent labels, and Consensus/Scopus prior screening labels remain directional rather than expert ground truth.
- Evidence assessment and scientific extraction reject duplicate evidence or paper identifiers at model boundaries rather than resolving ambiguous citations through last-write-wins maps. Empty evidence passages are excluded from claim verification; a zero candidate limit returns no candidates.
- Backup restore validates member CRCs before writing, rejects duplicate normalized paths and requires portable forward-slash paths to avoid partial restores and cross-platform path ambiguity.

## Persistence
Workspace root contains `projects/`, `chats/`, `documents/`, `monitors/` and project-scoped `research_maps/<project-id>/` data. JSON writes use temporary files and atomic replacement. Backups are ZIP archives with path, symlink, entry-count and expanded-size checks.

### Evidence and backup boundary audit (2026-11-30)
Model-assisted PRI/IASR receives passage-bearing evidence units only; title metadata lacking a passage locator is excluded from claim grounding. Duplicate papers are checked using canonical DOI/OpenAlex identities. Workspace backup refuses symlinks. Restore validates portable path names and collisions, checks archive integrity, and preflights destination conflicts before writing. This reduces local integrity risks but does not make filesystem writes transactional against external concurrent mutation or establish native-platform behavior.

### Managed outbound requests (2026-11-30)
Provider, model, metadata, citation and link-audit requests use managed HTTPS transport requiring `SYCO_PUBLIC_EGRESS_PROXY`, with `trust_env=False`, bounded bodies and disabled automatic redirects. Exact allowlists apply to fixed provider/registry clients; redirects requiring browser/citation traversal are checked one hop at a time. Local DNS is checked for public answers, but the connection is resolved by the proxy and is not pinned to the checked answer. The proxy must enforce destination policy at connect time. Current tests verify routing through a controlled local proxy, not the enforcement behavior of a real egress gateway.


### Evidence bundle and research-map recovery integration (2026-12-01)

Project source-document evidence can be exported from the Projects UI as a versioned, deterministic evidence bundle. The bundle preserves stable evidence identity, document digest, DOI/URL identity, page and character offsets, exact passage hash, extraction provenance, retrieval method/rank and score availability. Import validates the full canonical digest and each record before storing a separate project artefact. It does not authenticate the exporter or establish scientific validity.

Research maps now live beneath the workspace root so the existing descriptor-relative backup traversal includes them. Restore permits the dedicated research_maps root while retaining the same portable-path, no-follow, CRC/size preflight, destination conflict, rollback and interrupted-transaction controls. Project-name uniqueness is enforced by WorkspaceStore under the workspace lock.


### Final local data lifecycle

On startup, WorkspaceStore migrates the legacy sibling data/research_maps directory into data/workspace/research_maps using an atomic directory rename when the destination is absent or empty. Symlinks and conflicting non-empty destination data are rejected without overwriting either location. ResearchMapStore defaults to the workspace-backed path. Workspace backups now include maps and restore permits only the dedicated research_maps root under the same path validation and descriptor-relative safeguards.

Imported evidence bundles are stored as separate project artefacts. Evidence Lab reconstructs and checks the canonical content digest before loading imported passages for claim assessment.


### Causal study-level synthesis — 2026-12-09

`disagreement_engine.synthesize_study_findings` is a deterministic aggregation layer over `StudyFinding` records. It first groups rows by stable `study_id`, collapses repeated passage/report rows, and marks divergent directions within one study as mixed rather than counting them as independent studies. Pairwise comparisons are blocked when two study records share a known `cohort_id`. When cohort identity is unknown, the pairwise result is explicitly marked `independence_unverified_candidate`; distinct known cohort identifiers are recorded as a provisional independence signal, not proof of no participant overlap. The layer emits pairwise comparability results and classification counts, but no overall winner, calibrated probability or meta-analytic estimate.

### Study-level synthesis and design-aware appraisal routing — 2026-12-09

The Evidence Lab maps quote-validated extracted descriptors into StudyFinding; effect direction is deliberately supplied by the reviewer because the extraction schema does not classify it. synthesize_study_findings collapses repeated records per study ID, preserves opposing within-study directions as mixed, and excludes study identities with contradictory cohort identifiers. Shared known cohort IDs block independent comparisons; unknown IDs remain independence-unverified. Distinct cohort IDs are not proof of non-overlap.

study_appraisal.recommend_risk_of_bias_framework only routes supported intervention-effect designs to RoB 2 (including cluster/crossover variants) or ROBINS-I. It never calculates a risk judgement. RoB 2 assessment is result/outcome-specific; ROBINS-I requires a target-trial specification and confounding-domain review. Unsupported study types/question types abstain. Cochrane guidance: https://www.cochrane.org/learn/courses-and-resources/cochrane-methodology/risk-bias/about-risk-bias-2-rob-2 and https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-25 .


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


## Query-time causal evidence integration

New Research optionally passes a configured model client and bounded extraction budget into engine.run_search. After provider retrieval and DOI/title verification, the engine performs a first-pass ranking, selects up to the remaining causal budget, and extracts propositions only from records with usable abstracts. The extraction layer validates evidence IDs, exact quotations, offsets and source hashes.

Each accepted proposition then passes through a separate contextual Gatekeeper call. Its structured output is schema-validated and stored with explicit model-adjudication status. The ranker only applies directional alignment to claims that are Gatekeeper-reviewed, direct-causal or empirical-effect, and free of hedging, negation and reverse-direction ambiguity. Other relationship types remain visible but do not receive a causal boost.

The source basis is labelled ABSTRACT_ONLY. No methods/results/limitations review is inferred from an abstract. The model verdict is not independent scientific validation.


Uploaded-PDF causal extraction also invokes the contextual Gatekeeper. The adjudication layer resolves each proposition's evidence ID back to its exact page/chunk and supplies that local context to the Gatekeeper. A failed or malformed Gatekeeper response is retained as pending and cannot be treated as an accepted causal verdict.


If one paper contains both forward and reverse Gatekeeper-reviewed propositions, the directional scorer returns mixed-directional evidence with score zero. It does not choose a winner or apply a directional boost/penalty.

## Autonomous QA, parallel CI and event-driven debugging — 2026-12-09

```
push / PR / dispatch / schedule(:07,:37)
        │
        ▼
Causal Engine Autonomous QA ── resolve (one SHA) ──┬─ focused causal + Gatekeeper
                                                   ├─ regression py3.11 ┐
                                                   ├─ regression py3.12 ├ matrix, fail-fast off
                                                   ├─ regression py3.13 ┘
                                                   ├─ app integration (AppTest)
                                                   ├─ browser E2E (Chromium)
                                                   ├─ static / dependency / security
                                                   ├─ package build + isolated install
                                                   ├─ debugger unit tests
                                                   └─► summary (reports all, fails if any failed)
        │ workflow_run: completed
        ▼
Causal Engine Failure Responder (main only, never runs failing code)
   classify per job → one ci-incident issue per run ID
   transient → re-run once │ product/test defect → dispatch repair (if enabled)
        ▼
Causal Engine Repair Agent (main only, disabled by default)
   gate (no secrets) → agent (read-only token + Anthropic key) → publish (write token, no key) → report
   draft PR into the failing branch + QA dispatched on repair/** ; never merged
```
Workflow files: `causal-engine-autonomous-qa.yml` (identical on main and this branch), `causal-engine-failure-responder.yml`, `causal-engine-repair-agent.yml`; logic `.github/ci/failure_debugger.py`; trusted agent instructions `.github/claude/repair-instructions.md` (all on main).

## Causal evidence graph projection (2026-12-10)
The causal graph is a derived projection from adjudicated proposition records. Ingestion remains canonical. The projection uses deterministic normalized-label entity IDs and evidence-bearing directed edges. Causal edge classes are restricted to direct_causal and empirical_effect. Association/null/hypothesis/reverse/insufficient records are retained as non-causal edge classes. Default path traversal only follows causal edge classes. Graph JSON is schema-versioned and structurally validated. The graph does not perform causal discovery, entity ontology resolution, meta-analysis or causal estimation.

The graph projection is now wired into both query-time abstract adjudication and uploaded-PDF adjudication. Per-paper graphs are merged for the search response without losing edge-level paper/source provenance; New Research and the PDF workspace expose bounded path retrieval.


## CI failure classification — 2026-12-11

The failure debugger now has a dedicated terminal classification for intentional synthetic CI self-test failures. Detection occurs before transient network matching and before product/test defect inference. The class is deliberately outside both automated action paths: no retry and no coding-agent dispatch. Incident recording remains the only action.


## Scientific assurance architecture — 2026-12-11

The existing extraction, evidence-bundle, Gatekeeper, graph and study-synthesis modules remain canonical. A new `scientific_assurance.py` layer applies deterministic policy and evaluation controls around them. It validates exact evidence provenance, emits eligibility/abstention states, aligns study estimands, builds content-addressed run manifests, enforces DOI-group split integrity and evaluates only adjudicated cases. It does not replace extraction or create a causal discovery algorithm.

The Streamlit Scientific Assurance page exposes manifest, DOI split, independent reviewer adjudication and scientific benchmark workflows. Model review and human scientific validation remain distinct trust boundaries.


## Assurance workflow wiring — 2026-12-11

Uploaded-PDF causal propositions flow through deterministic evidence-ID, exact-quote, source-hash and page-locator validation, then through a non-verdict eligibility/abstention policy. Full-text availability, model Gatekeeper review and human full-text/limitations review are distinct fields. The benchmark evaluator requires frozen DOI split membership and reviewer-count evidence before marking scientific acceptance eligible.


## Final provenance and alignment refinements — 2026-12-11

The assurance validator now requires source hashes, validates optional character offsets and fails closed on malformed claim objects or incomplete Gatekeeper flags. Uploaded-PDF claims are passed through the deterministic policy before presentation. Study-level review now gathers estimand-defining descriptors and reports pairwise alignment separately from study-level directional synthesis.


## Reviewer trust and DOI validation — 2026-12-11

The DOI split service validates DOI syntax before assignment and canonicalizes DOI identity for leakage checks. Reviewer adjudication retains reviewer IDs and explicit qualification, independence and conflict-of-interest attestations. A distinct attested third reviewer is required to resolve disagreement. The application records attestations; it does not independently verify reviewer credentials.


## Benchmark evidence path — 2026-12-11

Benchmark evaluation is now wired to source passage records and an independent reviewer adjudication record. Each test case is verified against exact evidence ID, quote, SHA-256 and page. The evaluator requires frozen DOI test membership, reviewer attestations, agreement reporting and complete confidence values before marking scientific acceptance eligible.


## Source DOI binding — 2026-12-11

For DOI-bearing claims, source evidence records must carry the same canonical DOI. Exact quote and hash matches from another paper are rejected. Uploaded-PDF workflows without DOI continue to use file/source identity and hashes.


## Test harness incident — 2026-12-11

The assurance module exposes `verify_reproducibility_manifest`; the new test imported a different symbol name, causing collection-time ImportError on Python 3.11/3.12. The test import was corrected. The implementation itself was not changed. Await fresh full regression on the repaired exact SHA.


## Gatekeeper fail-closed test fixture — 2026-12-11

The policy requires all Gatekeeper boolean flags before eligibility. Two tests supplied partial dictionaries and incorrectly expected hedged/negated classification rather than pending review. Test fixtures now supply the complete flag set; the negative incomplete-assessment test remains. This does not change runtime policy.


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

## 2026-12-12 — scientific adjudication data flow

The dataset workflow is a separate, deterministic pipeline:

1. Candidate cases and exact source records are frozen by canonical DOI, case-ID set and evidence-file SHA-256.
2. The frozen test subset is exported to a blind packet after deterministic source provenance validation. Prediction, confidence and system identity are omitted.
3. Two independent reviewers submit labels and attestations. Disagreements route to a distinct third reviewer.
4. The evaluator reconciles labels, reports agreement and unresolved cases, revalidates provenance and scores only frozen test DOI cases.
5. Any missing test-case adjudication blocks scientific acceptance. Reviewer identity and credential verification remain an external governance responsibility.

The CLI lives at benchmark/prepare_scientific_adjudication_dataset.py; templates and operating guidance live under benchmark/scientific_assurance_dataset/.
The evaluation output also contains a content-addressed reproducibility manifest binding model ID/configuration hash, exact prompt hash, software version, code revision, random seed and run timestamp. Raw prompt/config contents are not copied into the output.
