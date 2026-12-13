# Autonomous Research Cycle v1.0 — Build and validation

## Added
- Prompt-driven research-to-release orchestrator.
- OpenAlex and Crossref metadata research adapters.
- Optional Semantic Scholar adapter.
- Provider-level status and raw literature evidence ledger.
- Metadata validation and research-gap/implementation report.
- Isolated workspace copy for coding-agent changes.
- Optional local coding-agent CLI adapter through RESEARCH_AGENT_COMMAND.
- Regression and benchmark gates.
- Local release-candidate packaging with SHA-256 manifest.
- Release policy blocks public deployment and automatic merge by default.
- Control Center action `cycle` and menu option 9.

## Tests executed in this packaging environment
- Full pytest suite: 96 passed.
- New autonomous-cycle policy tests: 3 passed (included in 96).
- Python compileall: passed.

## Not executed / not claimed
- Live provider queries were not run during packaging.
- No coding-agent backend was configured, so no model-generated code patch was made.
- The research-to-release runner was not run end-to-end against live APIs.
- No public release or production deployment occurred.
- No claim of scientific novelty or retrieval superiority is made.

## Required for a fully unattended code-generation loop
Configure `RESEARCH_AGENT_COMMAND` to a local coding agent that accepts task instructions on stdin and confines all edits to the supplied isolated workspace. The runner will then test the resulting changes and package a local candidate only when gates pass. It does not auto-merge or deploy.
