# Research Workspace — Engineering completion and validation report

**Build:** Phase 1.3 integrated engineering build  
**Report date:** 28 November 2026  
**Release classification:** Integrated local evaluation build; external production certification not established.

## Executive result

The previously listed local engineering gaps have been implemented in this build and connected to the Streamlit workspace, project store, REST API and MCP server. The full automated suite passes **339 tests**. Offline synthetic validation suites and the available real-literature directional audit also pass.

This is not a claim that the product is scientifically gold-standard or production-certified. Live model accuracy, live provider reliability, browser UI operation and native macOS/Windows execution could not be completed in this environment because Streamlit could not be installed (outbound package network resolution failed), no model credentials were supplied, and native operating-system/browser environments were unavailable.

## Engineering delivered

| Area | Delivered implementation |
|---|---|
| PDF text extraction | Native PyMuPDF extraction with pypdf fallback, selective OCR fallback, cache, page provenance and stable evidence chunk IDs |
| Tables and figures | Best-effort table-cell extraction from detectable PDF layouts; embedded-image inventory; optional vision-model figure/chart extraction constrained to rendered page numbers |
| Scientific evidence | Model-assisted claim and study-variable extraction; claims and non-null study descriptors require verbatim source quotes tied to supplied evidence IDs and pages |
| Evidence Intelligence | Claim assessment against supplied passages; conservative abstention when no configured verifier is available |
| Contradiction investigation | Two-study evidence workflow; accepted hypotheses require valid evidence IDs from both studies; unsubstantiated hypotheses rejected |
| IASR | Deterministic baseline retained; model-assisted interpretation alignment added with source-ID validation and explicit uncalibrated-score warning |
| PRI | Deterministic baseline retained; model-assisted candidate research directions require one or more real corpus source IDs; no field-wide gap or novelty claims |
| Systematic review | Protocol validation, exact DOI/title deduplication with conflict flags, dual-review screening, explicit adjudicator decision and reason, extraction provenance validation, PRISMA-style arithmetic checks |
| Project memory | Persistent projects, chats, source PDFs, page-level extraction, evidence chunks, analysis artefacts, immutable artefact revisions and reviewer corrections |
| Citation intelligence | Citation graph snapshots, provider refresh workflow, persisted literature-change snapshots and explicit OpenAlex/Crossref update/retraction metadata where supplied |
| Scheduled monitoring | Daily monitor runner and macOS LaunchAgent / Windows Task Scheduler install and uninstall scripts |
| Research roadmap | Deterministic and AI-assisted source placement, explicit researcher approval before saving AI placements, JSON/Markdown/PDF exports |
| Project-aware chat | Persistent project-linked conversations with optional configured model endpoint |
| External integrations | Authenticated read-only REST API and local read-only MCP server; MCP exposes search, projects, roadmap, evidence extraction, evidence-linked contradiction, IASR, PRI and citation map |
| Recovery | Workspace ZIP backup and safe restore with path traversal, symlink, entry-count and expanded-size checks |
| Distribution | macOS `.command` and Windows `.bat` local launchers, `.env.example`, installation guide and optional daily-monitor setup scripts |

## Automated test results

- `pytest -q`: **339 passed**.
- Python `compileall`: passed for app, REST API, MCP server, source, tests and scripts.
- Release ZIP: integrity check passed; extracted archive rerun: **339 tests passed**.
- macOS shell syntax checks: passed for launch and daily-monitor install/uninstall scripts.
- API integration: health endpoint, bearer authentication, JSON content-type enforcement and invalid-query handling passed.
- MCP integration: initialize, tool discovery and unknown-method JSON-RPC handling passed.
- Workspace persistence: source PDF/extraction persistence, reviewer correction versioning, backup/restore and unsafe ZIP path rejection passed.
- PDF extraction: native text, page provenance, caching, table extraction and page-constrained vision-result validation passed using synthetic PDFs and fake model responses.

## Synthetic validation

| Test | Result | Interpretation limit |
|---|---:|---|
| Retrieval ablation | 500 queries × 20 documents per query; 10,000 records scored per system | Generated labels and synthetic corpus; not real retrieval accuracy |
| URL safety | 10,000 valid URLs accepted; 1,000 unsafe URLs rejected | Offline parser checks; no DNS, redirects or live reachability |
| Licence policy | 1,000/1,000 fixture cases passed | Policy fixtures; not legal clearance or publisher evidence |
| Prompt-injection serialization | 500/500 payloads preserved as data | Serialization boundary only; not proof of model prompt-injection resistance |
| Link scale harness | 10,000 mocked HTTP rows; 250 representative browser-sample URLs selected | Mocked HTTP; not real network throughput or 10,000 browser navigations |
| Ranking stress | 100 synthetic corpora × 100 records = 10,000 records; zero failures | Synthetic controlled corpus only |

The retrieval ablation produced identical synthetic metrics for the hybrid, BM25-only and keyword-overlap baselines: P@10 0.20, Recall@10 1.00, nDCG@10 1.00 and MRR 1.00. This synthetic dataset does not demonstrate superiority of the hybrid system.

## Real-literature checks available in the project

- Synthetic disagreement benchmark: **50/50** expected classifications.
- Real-literature directional audit: **32/32** rows matched the deterministic classification rule using Klein et al. (2018), Many Labs 2, Table 2. These are 32 effect/subgroup rows from one coordinated replication project, not 32 independent publications or expert-adjudicated scientific contradictions.
- Approximate independent-estimate screen: 32/32 rows estimable; 16 raw p-values below 0.05 and 13 below 0.05 after Benjamini–Hochberg adjustment. This is a normal-approximation compatibility screen under independence and same-metric assumptions, not a meta-analysis or formal equivalence test.
- Publisher licence fixture: explicit CC BY 4.0 was recognised; the article-level third-party-content case escalated to review; open-access status without explicit licence evidence remained on hold. The complete publisher PDF bytes were not ingested in this run.

## External validation not completed

These are environment/provider dependencies or external scientific evaluation requirements, not claims of completed tests:

1. Streamlit runtime and interactive UI: Streamlit was absent. Package installation was attempted, but the environment could not resolve the package index. App/service syntax and application logic tests passed; browser-driven UI testing did not run.
2. Native macOS and Windows execution: launchers and scheduled-monitor scripts were authored and statically checked; they were not executed on native machines.
3. Browser compatibility: Chromium, WebKit and Firefox UI checks did not run against the Streamlit app.
4. Live scholarly-provider and DOI/publisher endpoints: network access was unavailable in this build environment; no live endpoint success is claimed.
5. Live model workflows: no approved endpoint, API key or model ID was supplied. Model adapters and provenance validation were tested with deterministic fake clients, not live models.
6. Scientific accuracy: no independent expert-labelled set was available for claim extraction, IASR, PRI, contradiction explanations, figure interpretation or systematic-review extraction. Scores are not calibrated.
7. Multi-user deployment: the local file-backed workspace is intended for a single-user local installation; concurrent multi-user server operation is not certified.
8. Media production: roadmap exports produce structured JSON, Markdown and PDF plans. They do not render audio, video or a finished journal manuscript.

## Run instructions

- macOS: extract the archive and open `RUN_RESEARCH_WORKSPACE.command`.
- Windows: extract the archive and run `RUN_RESEARCH_WORKSPACE_WINDOWS.bat`.
- Configure model workflows in `.env` using `RESEARCH_LLM_ENDPOINT`, `RESEARCH_LLM_API_KEY` and `RESEARCH_LLM_MODEL`. The endpoint must be HTTPS and support the OpenAI-compatible chat-completions contract. Figure analysis additionally requires a vision-capable model.
- Claude Desktop: follow `CLAUDE_DESKTOP_MCP_SETUP.md`.
- REST API: follow `API_INTEGRATION.md`; use a strong `RESEARCH_API_TOKEN`.
- Daily monitoring: use the platform-specific scripts in `scripts/` after first-run installation.
- Back up local projects from Settings or by copying `data/workspace/`.

## Release decision

The local engineering checklist for the capabilities listed above is implemented in this build. The product is suitable for controlled evaluation and faculty/demo use with clear limitations. It is **not** a scientifically certified or production-hardened research platform until the external validations above are completed. No claim of superiority over Consensus, Scopus AI, Elicit, Scite or ChatGPT Deep Research is supported by the current evidence.
