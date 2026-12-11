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
- The autonomous cycle omits environment files, credential/config directories, private-key files and generated artifacts from its isolated workspace copy. Agent and test subprocesses receive an allowlisted environment with the isolated workspace as `HOME`; agent commands are parsed as argv and run without a shell.
- This environment filtering is not an OS sandbox: a configured agent executable still runs as the current user and may access other files permitted by the host OS. Configure only trusted executables; use an OS/container sandbox for untrusted code.

## Persistence
Workspace root contains `projects/`, `chats/`, `documents/` and `monitors/`. JSON writes use temporary files and atomic replacement. Backups are ZIP archives with path, symlink, entry-count and expanded-size checks.
