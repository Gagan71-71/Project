# Autonomous QA for Independent Research Workspace

## What runs automatically
- Daily full pytest regression suite.
- Python compilation check.
- PRI, IASR, Citation Integrity and Research Map focused test suites.
- CSV, JSON and RIS fixture parsing plus metadata edge-case checks.
- Deterministic 10,000-record synthetic metadata stress sweep.
- Timestamped Markdown/JSON reports and individual logs.

## Install on macOS
1. Open Terminal in this project folder.
2. Ensure the project virtual environment is active and dependencies are installed: `pip install -r requirements.txt` and `pip install pytest`.
3. Run once: `./local_research_ops/run_now.sh`.
4. Schedule daily at 2:00 AM: `./local_research_ops/install_daily.sh`.
5. Reports appear in `local_research_ops/reports/<run_id>/`.
6. Remove schedule: `./local_research_ops/uninstall_daily.sh`.

The Mac must be powered on and the user session available. launchd can run a missed job after wake in common sleep scenarios, but it cannot run while the Mac is powered off.

## Live scholarly-provider checks
Edit `config.json` and set `run_live_provider_smoke` to `true` to enable a bounded three-query live smoke run. This makes external API calls and may encounter rate limits or network failures. Provider errors are recorded as errors, never as zero relevant papers. Keep this off for daily runs; use a deliberate weekly/benchmark run instead.

## What this does not do
- It does not auto-edit, auto-merge or auto-deploy source code.
- It does not manufacture gold labels or self-certify relevance.
- Synthetic stress tests validate data handling, not scholarly search quality.
- RIS/CSV/JSON fixture checks do not imply every possible publisher export is supported.
- PDF extraction, OCR, full-text licensing, browser readability and live registry coverage require separate tests.
- PRI and IASR implementation maturity remains as documented in release notes: heuristic/extractive elements must not be represented as calibrated semantic probabilities.

## Recommended evaluation cadence
- Daily: offline regression and data quality sweep.
- Weekly: bounded live provider smoke test with provider status/rate-limit diagnostics.
- Per release: 100-topic live benchmark, fixed provider/query budgets, DOI audit, duplicate/version audit and blinded human relevance labels.
- Monthly: review failures, data drift, provider coverage, topic diversity and label disagreements.
