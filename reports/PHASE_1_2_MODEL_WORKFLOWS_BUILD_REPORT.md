# Phase 1.2 — Model workflows and cross-platform launchers

## Implemented in this build
- Configurable OpenAI-compatible HTTPS model client; accepts base URL or full chat-completions URL.
- AI-assisted scientific claim and study-variable extraction from page-aware PDF evidence chunks.
- Verbatim quote validation: extracted claims are retained only when each supporting quote matches supplied page text and evidence IDs.
- Evidence Lab UI for two-paper extraction and evidence-linked contradiction hypotheses.
- Contradiction hypotheses are retained only when they cite valid evidence IDs from both studies.
- Claim assessment UI using the conservative passage-level verifier and supplied evidence IDs.
- Project-aware generated chat replies for chats linked to projects.
- AI-assisted roadmap source placement, restricted to known saved-source IDs and roadmap section IDs.
- Persistent project artefacts for claim assessments and contradiction investigations, with event records and export UI.
- macOS `.command` and Windows `.bat` launchers, `.env` configuration, and installation guide.
- Read-only MCP stdio server for Claude Desktop and other compatible MCP clients.
- Authenticated read-only REST API for search, project context, roadmap and claim verification.
- Added model orchestration unit tests.

## Automated checks
- Full pytest suite: **321 passed**.
- Python compileall: passed.
- `app.py` AST parse: passed.
- Focused orchestration tests: quote provenance, unknown source rejection, two-study evidence requirement, project context, roadmap assignment validation, HTTPS configuration and endpoint normalization.

## Not tested in this environment
- Streamlit runtime/UI: Streamlit is not installed in this build environment; no browser session was launched.
- Live model calls: no API credentials or provider endpoint supplied.
- macOS/Windows execution: launchers were authored and statically inspected, not run on native macOS and Windows machines.
- Scientific accuracy: no expert-labelled validation set or calibration study has been run.
- Live scholarly providers, DOI/URL endpoints, browser compatibility and competitor comparison.

## Remaining implementation and validation work
1. Complete native desktop packaging and smoke-test on actual macOS and Windows environments.
2. Persist raw PDF extraction outputs and extracted claims as project artefacts with versioned provenance; add reviewer correction workflows.
3. Add structured table/figure extraction and review UI.
4. Add automatic citation-graph refresh, correction/retraction monitoring and auditable endpoint sweeps.
5. Improve systematic-review deduplication, dual-review conflict resolution and extraction forms.
6. Replace heuristic IASR/PRI with evaluated model-assisted components while retaining deterministic baselines and confidence calibration.
7. Add semantic roadmap reviewer acceptance/editing and actual export generation workflows.
8. Harden API/MCP security and test supported Claude Desktop/client versions.
9. Run synthetic adversarial/security/recovery tests, then real-paper tests and blinded expert adjudication.
10. Run Chromium, WebKit and Firefox UI tests and frozen-corpus competitor benchmarks.

## Release decision
Engineering build / controlled evaluation candidate. Not production-certified and not gold-standard validated. No claims of scientific superiority or expert-level accuracy are supported by these tests.
