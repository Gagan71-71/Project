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
- Blind reviewers to platform identity.
- Independently label relevance, claim support, contradiction type, study-variable extraction and roadmap usefulness.
- Report precision/recall, nDCG, calibration, abstention quality, false support and false contradiction rates, and inter-rater agreement.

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

- Synthetic IASR/PRI evidence-ID and quote validation tests are local-only; expert review is required to score substantive support, contradiction and undercoverage accuracy.
- Benchmark fixture metrics may use explicit prior screening labels only when clearly marked directional; no benchmark score represents expert ground truth without adjudicated labels.
- The Playwright smoke test uses the managed Chromium path when installed. Full UI E2E still requires a browser binary and a permitted local Streamlit bind.
- Pre-merge audit regressions: title-only evidence cannot ground PRI/IASR; DOI/OpenAlex aliases are duplicate identities; backup refuses symlinks; restore rejects case/Unicode collisions, reserved names, file/ancestor conflicts and existing parent-file conflicts before any write.
