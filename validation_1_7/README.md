# Validation 1.7 — executable release-gate harness

This package makes the seven release gates reproducible. It distinguishes offline fixtures from live external checks and does not convert unavailable services into passes.

## Run locally

```bash
python -m pip install -r requirements.txt
python -m pip install -e '.[app,browser]'
python -m playwright install chromium firefox webkit
python -m pytest -q
python -m compileall -q src tests app.py validation_1_7 scripts
```

### Gate runners

### Human adjudication workflow

> Superseded for the current programme (2026-12-17): human adjudication is no longer a required gate; see `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`.

1. Send `benchmark/validation_1_7_adjudication/reviewer_A_blind.csv` and `reviewer_B_blind.csv` separately to two independent reviewers.
2. Each reviewer assigns 0, 1 or 2 and records a reason for every record. They must not exchange labels before submission.
3. For every disagreement, enter the agreed third-party/consensus label in `adjudicated_label` and document it in `adjudication_rationale` in at least one sheet.
4. Run the scorer below. It refuses to report final metrics if IDs/labels/disagreements are incomplete.

```bash
python validation_1_7/adjudicated_retrieval_benchmark.py \
  --reviewer-a benchmark/validation_1_7_adjudication/reviewer_A_blind.csv \
  --reviewer-b benchmark/validation_1_7_adjudication/reviewer_B_blind.csv \
  --output validation_1_7/results/adjudicated_metrics.json
```


```bash
# 1. Live DOI registry and allowlisted HTTPS checks (requires outbound network)
PYTHONPATH=src python validation_1_7/live_citation_audit.py \
  --input benchmark/input/engine_results_57.csv --limit 20 \
  --output validation_1_7/results/live_citation_audit.json

# 2. Parse licence evidence from a real publisher/repository page. Supply an exact host allowlist.
PYTHONPATH=src python validation_1_7/publisher_license_probe.py \
  --input validation_1_7/fixtures/publisher_pages.json \
  --output validation_1_7/results/licence_probe.json

# 3. Calculate ranking metrics from the 12-row provisional seed labels.
PYTHONPATH=src python validation_1_7/retrieval_benchmark.py \
  --output validation_1_7/results/provisional_retrieval_metrics.json

# 4. Identical frozen prompt across APIs; requires API keys and model IDs.
python validation_1_7/model_comparison.py --input validation_1_7/fixtures/model_eval_cases.json \
  --output validation_1_7/results/model_comparison.json

# 5. Streamlit UI + Playwright test; requires Streamlit and browser binaries.
python validation_1_7/ui_browser_check.py --output validation_1_7/results/ui_browser.json

# 6. Security regression suite and live 10k link throughput (the latter requires network).
PYTHONPATH=src python validation_1_7/live_scale_check.py --input benchmark/three_way_link_inventory.csv \
  --output validation_1_7/results/live_scale.json
```

## Interpretation rules

- `UNKNOWN`, `NOT_RUN`, `BLOCKED`, `UNAVAILABLE` and `INCOMPLETE` are not passes.
- HTTP reachability does not prove CORS, content correctness, DOI identity or reuse permission.
- A DOI is verified only when registry metadata is retrieved and its title matches the claimed title.
- A publisher's licence statement is evidence to review, not a legal opinion. Third-party credit lines are separately flagged.
- The 12 labels in `data/gold_labels.csv` are provisional seed labels, not a two-reviewer adjudicated gold standard. Metrics from them are explicitly provisional.
- Model outputs are raw comparison evidence, not truth labels. No model is ranked without human adjudication.
- WebKit testing is not Safari certification. Chromium's Edge channel is not available unless Microsoft Edge is installed.

### Live publisher licence fetch example

```bash
PYTHONPATH=src python validation_1_7/publisher_license_probe.py \\
  --input validation_1_7/fixtures/nature_publisher_page.json --live \\
  --allow-host www.nature.com --output validation_1_7/results/nature_live_license.json
```

The Nature page is included as a real publisher target based on the earlier article audit. In this build environment the attempt returned `NOT_VERIFIED` because DNS resolution failed. The command does not turn that failure into an unknown licence or permission.

### External model configuration

Set `OPENAI_API_KEY` + `OPENAI_MODEL`, `ANTHROPIC_API_KEY` + `ANTHROPIC_MODEL`, and `GEMINI_API_KEY` + `GEMINI_MODEL`. For estimated costs, set `MODEL_PRICING_JSON` to exact per-model input/output USD per million token rates. The harness records model IDs, latency, provider usage and raw outputs. It does not treat model agreement as ground truth.
