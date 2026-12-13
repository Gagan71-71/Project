# Independent Research Workspace — Autonomous QA v0.2

## Build tested
Independent Research Workspace v0.1.0 package, containing the v2.6.5-dev research engine, Saved Papers, Research Map, Citation Integrity and Evidence/Citation Intelligence workspace tabs.

## Validation executed in this build environment
- Full pytest suite: **93 passed**.
- Python compile check (`compileall src app.py`): **passed**.
- Data-format QA: **passed** for CSV (4 records), JSON (4 records), RIS (2 records).
- Deterministic metadata stress sweep: **10,000 synthetic records**, seed 260524; malformed DOI, invalid year, author-type and missing-title cases intentionally injected and detected.
- End-to-end autonomous orchestrator: **6/6 stages passed** (full suite, compile, data quality, PRI tests, IASR tests, Citation Integrity + Research Map tests).
- Shell syntax checks for macOS install/run/uninstall scripts: **passed**.
- ZIP integrity: verified after packaging.

## Research/retrieval quality status
- Existing v2.6.5-dev validation records 80 core tests passing before the integrated workspace additions; this current package was retested at 93 passing.
- The previously reported 100 x 100 synthetic ranking stress test is a constructed-data test, not a live scholarly retrieval benchmark.
- The existing 69-paper sycophancy corpus is metadata/abstract-level, not comprehensive full text.
- PRI remains deterministic concept-profile recommendation logic (`model_generated: false`).
- IASR remains extractive candidate-question generation and concept/lexical alignment; its scores are not calibrated semantic probabilities.
- A live 100-topic provider benchmark, browser automation against real publishers, and independently human-labelled gold evaluation have not been completed in this environment.
- Prior platform comparisons used different metadata completeness and AI-assisted/prior screening labels; they are exploratory and do not establish a definitive superiority claim.

## Autonomous operation
- Daily macOS `launchd` schedule at 2:00 AM local time.
- Daily regression, compile, PRI/IASR, Citation Integrity/Research Map, CSV/JSON/RIS and 10k metadata stress checks.
- Timestamped JSON and Markdown reports, plus per-stage logs.
- Optional bounded live-provider smoke test is disabled by default to avoid daily rate-limit/API use.
- No source auto-edit, auto-merge, auto-deploy or silent model retraining. Changes remain human-approved.

## Install
From the project root in Terminal:
1. `pip install -r requirements.txt`
2. `pip install pytest`
3. `./local_research_ops/run_now.sh`
4. `./local_research_ops/install_daily.sh`

Reports: `local_research_ops/reports/<run_id>/`.

To remove the schedule: `./local_research_ops/uninstall_daily.sh`.

## Important limits
The Mac must be powered on and the user session available for launchd. The daily suite tests software behavior and data handling; it does not prove literature completeness, semantic correctness, evidence support, retraction coverage or provider uptime. Enable live provider smoke only when ready for bounded external API calls. Run the full 100-topic benchmark and blind human adjudication separately before making research-quality claims.
