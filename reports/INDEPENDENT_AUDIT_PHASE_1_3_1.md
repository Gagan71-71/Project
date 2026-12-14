# Independent Audit — Research Intelligence Workspace Phase 1.3.1

**Audit date:** 28 November 2026  
**Audit target:** Phase 1.3 Integrated Release archive, inspected from its extracted source.  
**Result:** Code-level audit completed for the available source and automated test surface; three concrete defects were corrected. Interactive UI, live providers/models and native operating-system validation remain unexecuted because the required runtime/network/credentials are unavailable here.

## 1. Executive assessment

The Phase 1.3 archive is structurally intact and contains a substantial local research workflow: scholarly discovery, IASR/PRI, PDF extraction, evidence assessment, two-study comparison, systematic-review utilities, project/chat persistence, citation snapshots, roadmap exports, REST/MCP interfaces and backup/restore.

The prior report's 339-test result was reproducible. The independent audit found three issues that warranted correction before relying on the archive:

1. Workspace project and chat identifiers were interpolated into file paths without strict validation. The authenticated REST project-context endpoint and local MCP project-reading tool inherited this path traversal risk.
2. Python/Streamlit version declarations differed between the launcher, requirements and `pyproject.toml`.
3. A file explicitly named `reviewer_blinding_key_DO_NOT_SHARE.csv` was present in the distributable archive. It could compromise blinded platform evaluation by exposing the platform/rank mapping.

All three were corrected in the audit build. The complete automated suite now passes 343 tests, including new traversal and packaging regression tests.

## 2. Audit evidence

| Check | Result | Evidence |
|---|---|---|
| Original ZIP integrity | Pass | `unzip -t` reported no errors |
| Original ZIP SHA-256 | Verified | `d025b0c9cdc54d34c057f762393ae256eeaf05e5ffa04a6f5d6799a472fd8964` |
| Original test suite | Pass | 339 passed in 27.34s |
| Post-remediation test suite | Pass | 343 passed in 27.51s |
| Python AST parsing | Pass | 47 source/entrypoint files parsed |
| Python compileall | Pass | app, API, MCP, source, tests and scripts |
| macOS shell syntax | Pass | launch and monitor install/uninstall scripts |
| REST API path traversal | Pass after fix | invalid ID returns HTTP 400; external file not disclosed |
| Workspace path traversal | Pass after fix | invalid project/chat IDs rejected; outside file unchanged |
| Private benchmark key packaging | Pass after fix | key excluded from distributable archive |
| Streamlit install/runtime | Not run successfully | pip package-index DNS resolution failed |
| Browser UI E2E | Not run | Streamlit runtime unavailable |
| Native macOS/Windows | Not run | no native test machines in this runtime |
| Live provider/model checks | Not run | network DNS unavailable; no model credentials supplied |
| Expert scientific accuracy | Not established | no independent expert-labelled benchmark executed |

## 3. Confirmed defects and remediation

### AUD-01 — Workspace path traversal
**Severity:** High for any deployment where untrusted callers can reach project-reading tools; reduced exposure in default local single-user mode.

`WorkspaceStore.get_project()` and `get_chat()` previously constructed filesystem paths directly from caller-supplied IDs. `save_document()` used the project ID as a directory name before validating it. The REST API project-context endpoint and MCP project-context tool called these methods.

**Correction:** IDs must match the store-generated formats (`project_<12 lowercase hex>` and `chat_<12 lowercase hex>`). Project existence is checked before document bytes are persisted or a project-linked chat is created.

**Verification:** New direct-store and HTTP API regression tests reject traversal identifiers. The API test confirms an outside JSON file is not returned. Full suite passes.

### AUD-02 — Runtime version declaration mismatch
**Severity:** Medium; creates avoidable install inconsistency.

Launch scripts required Python 3.11+, while `pyproject.toml` declared Python 3.10+. The app optional dependency allowed Streamlit 1.32+, while `requirements.txt` required 1.40+.

**Correction:** `pyproject.toml` now declares Python >=3.11 and Streamlit >=1.40,<2.0, consistent with the launch scripts and requirements.

### AUD-03 — Blinded-review key included in release archive
**Severity:** High for blind benchmark integrity; not a user credential leak.

The archive included `benchmark/equal_top50_review/reviewer_blinding_key_DO_NOT_SHARE.csv`, which maps blinded review identifiers to platform and rank information.

**Correction:** The file was removed from the distributable source tree and retained separately for controlled benchmark administration. A packaging regression test ensures it cannot be reintroduced unnoticed.

## 4. Product capability audit

| Capability | Code inspection result | Validation boundary |
|---|---|---|
| Scholarly discovery | Provider and ranking code present and integrated into the research page | Live provider coverage and recall not tested |
| IASR | Deterministic baseline and model-assisted interpretation workflow | Not calibrated; expert-labelled interpretation relevance not tested |
| PRI | Corpus-based recommendations and model-assisted candidate directions | Does not prove research novelty or field-wide gaps |
| PDF extraction | Native text, page provenance, caching and optional OCR paths | Synthetic PDFs tested; scanned-PDF OCR accuracy not established |
| Tables/figures | Best-effort table extraction and optional vision-model path | Real complex table/chart extraction not validated |
| Claim extraction | Model extraction with quote/evidence-ID/page checks | Quote traceability does not prove claim interpretation is correct |
| Evidence assessment | Retrieval/verifier adapter with abstention boundary | Model-backed false support/false rejection rates unknown |
| Contradiction | Study comparison and evidence-linked model hypotheses | Expert-adjudicated scientific contradiction quality unknown |
| Systematic review | Protocol, deduplication, dual screening, adjudication and extraction checks | Multi-reviewer usability and review accuracy not benchmarked |
| Projects/chats | Local persistent JSON store, linked chats and corrections | Single-user local persistence; concurrency not certified |
| Citation intelligence | Graph snapshots and metadata-based change/retraction signals | Provider coverage incomplete; missing records are not retractions |
| Roadmap | Deterministic/model-assisted placement and JSON/Markdown/PDF exports | Does not generate a completed manuscript, audio or video |
| REST/MCP | Local read-only service interfaces and tests | Actual Claude/client interoperability not exercised here |
| Backup/restore | ZIP backup and guarded restore logic | Synthetic archive tests; native cross-OS recovery not tested |

## 5. Security and reliability assessment

Existing controls observed include loopback binding by default for REST, bearer authentication for `/v1/*`, request-body limits, JSON content-type enforcement, HTTPS-only configured model endpoints, backup traversal/symlink/size checks, and URL validation before external links are presented.

Residual concerns:
- Existing URL validation has a documented DNS rebinding / connection pinning time-of-check/time-of-use risk. Do not expose arbitrary URL fetches to untrusted users in production until connection pinning or controlled egress proxy enforcement is implemented.
- Prompt-injection mitigation is not a guarantee. Real configured model endpoints need adversarial testing.
- The local MCP server inherits the permissions of the user launching it. Only trusted clients should be connected.
- The local JSON workspace is not a multi-user transactional database.
- The audit environment's `pip check` reported a pre-existing unrelated conflict: `moviepy 2.2.1` requires Pillow <12 while Pillow 12.3.0 is installed. This is not a declared project dependency; verify in a clean virtual environment.

## 6. Scientific and competitive claims

The inherited 50/50 synthetic disagreement score and 32/32 deterministic real-literature directional checks are retained only as limited directional evidence. The 32 rows come from one coordinated replication project and are not 32 independent papers or expert-adjudicated contradictions. Synthetic retrieval metrics do not establish real retrieval superiority. No superiority claim over Consensus, Scopus AI, Elicit, Scite, Litmaps or general-purpose research agents is supported by this audit.

The most important scientific quality gap remains expert-adjudicated evaluation of claim extraction, evidence support, contradiction explanations, IASR, PRI and systematic-review extraction across multiple disciplines.

## 7. Release decision

**Engineering:** three audit defects corrected; 343 automated tests pass.  
**Interactive application:** not validated in this runtime.  
**Real-world scientific accuracy:** not certified.  
**Native macOS/Windows:** not tested.  
**Production readiness:** not approved.

This audit build is suitable for controlled local evaluation after the user runs the installer on a network-enabled machine. It must not be represented as production-certified or scientifically gold-standard.

## 8. Required next external validation

1. Run the macOS launcher on the user's Mac and retain the installation log.
2. Exercise all UI pages and end-to-end workflows in Safari and Chromium.
3. Run the same installer and workflows on native Windows.
4. Configure an approved HTTPS model endpoint and execute model-backed workflow tests.
5. Run live scholarly-provider and DOI/publisher checks.
6. Conduct blinded expert evaluation using the protected unblinding key only after labels are finalized.

See `GAP_REGISTER.md`, `TEST_PLAN.md`, `TEST_EVIDENCE.md` and `SECURITY_REVIEW.md` for traceability.
