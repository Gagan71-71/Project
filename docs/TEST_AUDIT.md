# Test Suite Audit

Scope: read-only audit. Nothing was deleted, refactored or committed. The baseline comes from the supplied artifacts (`/tmp/base.log`, `/tmp/base.xml`, `/tmp/cov.json`, `/tmp/vulture.txt`); the full suite was **not** re-run for this audit. Dead-code results are name-based and unverified at runtime.

## 1. Suite layout and size

- Test files: **259** `test_*.py` files under `tests/` — 142 at top level, 117 in 14 subdirectories. Total ~50,925 lines.
- Subdirectories with the most files: `autonomous_control/` (32), `access/` (13), `providers/` (11), `facets/` (9), `datasets/` (9), `visual/` (8), `reasoning/` (8), `claims/` (8).
- `conftest.py` files (6, all in subdirectories; none at `tests/` root): `reasoning/`, `providers/`, `visual/`, `access/`, `security/`, `e2e/`.
- Shared fakes live outside conftest: `provider_fakes`, `sec_fakes`, `e2e_support`, `visual_synth`.
- Config: `pyproject.toml` sets `testpaths = ["tests"]` and `pythonpath = [".", "src"]`; no `pytest` config in `requirements.txt`.
- Baseline (`base.log`, run under pytest-xdist, `gw0`…): **6,306 passed, 3 failed, 47 skipped**, 413.5 s wall.
- Skips: 28 are `tests/e2e/*` (skipped unless `SYCO_BROWSER_E2E=1`), plus redteam (5), gateway edge (5), squid policy (4), egress config (3), others.
- The 3 failures are all in `tests/test_autonomous_cycle.py`. `base.log` shows the cause: `ValueError: Agent container must run under a non-root host identity.` The sandbox runs as root, so this is environmental, not a code defect.
- Stray directory: `tests/tmp_api_workspace/` exists with no test files. Its origin was not checked.

## 2. Coverage

Coverage was measured on `src/sycophancy_search` (182 files, 34,193 statements, 90.0%) and `autonomous_control/` (26 files, 4,009 statements, 85.3%). Overall: 38,202 statements, 89.54% (shown as 90%).

**Not coverage-measured:** `app.py`, `api_server.py`, `mcp_server.py`, `scripts/`, `autonomous_cycle/`. Their behaviour is tested by test files, but no coverage number exists for them.

Lowest-covered modules (percent covered, statements):

| Module | % | Stmts | Notes |
|---|---|---|---|
| `src/sycophancy_search/research_map/streamlit_component.py` | 0.0 | 45 | Zero coverage; vulture flags `render_research_map_tab` as unused |
| `src/sycophancy_search/verifier.py` | 20.0 | 25 | |
| `src/sycophancy_search/citation_intelligence/metadata.py` | 21.2 | 33 | |
| `src/sycophancy_search/citation_intelligence/llm_adapter.py` | 25.0 | 24 | |
| `src/sycophancy_search/citation_integrity_agent.py` | 34.6 | 191 | 125 missing lines; largest gap in the low group |
| `autonomous_control/completion_event.py` | 50.0 | 70 | Safety-relevant (completion events) |
| `src/sycophancy_search/browser_compatibility.py` | 55.8 | 240 | |
| `src/sycophancy_search/workspace_sidebar.py` | 58.5 | 236 | |
| `autonomous_control/cloud_tasks.py` | 59.3 | 59 | |
| `src/sycophancy_search/link_validation.py` | 59.6 | 183 | |
| `src/sycophancy_search/integrity.py` | 61.5 | 187 | |
| `autonomous_control/gateway_client.py` | 71.7 | 159 | |
| `autonomous_control/repair_policy.py` | 72.8 | 169 | Gates repair eligibility |

Largest absolute gaps by missing lines: `workspace_store.py` (226 of 1,232 missing), `causal_verdict.py` (151 of 652), `citation_integrity_agent.py` (125), `browser_compatibility.py` (106), `workspace_sidebar.py` (98).

By package, `autonomous_control/` is the weakest (85.3%, 590 missing lines); `research_map/` is 80.1%.

## 3. Dead-code candidates (vulture, unverified)

`/tmp/vulture.txt` has 278 lines: 275 "unused" findings and 3 non-"unused" findings (`causal_verdict.py:646` and `link_validation.py:237` unreachable code after `return`; `study_statistics.py:148` unsatisfiable ternary). Nothing was deleted.

Method: each candidate name was searched as a whole word across every text file in the repo (including `tests/`, `.github/`, `scripts/`, `docs/`), excluding its own definition line. A name-only match counts as a reference, so this check errs toward "used" and is conservative for deletion.

Result: **54 candidates have zero references** outside their definition. Labelled "likely unused" (grep only, not runtime-verified), examples:

- `src/sycophancy_search/citation_integrity_agent.py:237` `verify_batch`
- `src/sycophancy_search/causal_ingestion.py:566` `extract_causal_propositions_full_document`
- `src/sycophancy_search/research_intelligence_workflows.py:141` `export_prisma_flow`
- `src/sycophancy_search/research_map/streamlit_component.py:7` `render_research_map_tab`
- `src/sycophancy_search/intent_alignment.py:273` `_concept_coverage`
- `src/sycophancy_search/hierarchical_evidence.py:45` `_paragraphs`
- `src/sycophancy_search/facet_semantics/contradictions.py:94` `open_count` (method)
- `scripts/ci/check_engineering_docs.py:68` `InventoryError` (class)

**Not dead code (framework-read, false positives):** `autonomous_control/ollama_gateway.py:577` `allow_reuse_address` and `:587` `sys_version` (read by `socketserver`/`http.server`); `server_version` (`api_server.py:159`, `ollama_gateway.py:586`); `redirect_request`/`newurl` (urllib redirect handler, 100% confidence). Do not delete these.

**Referenced only from tests (not dead, but worth a test-coupling review):** e.g. `src/sycophancy_search/evidence_intelligence.py:489` `compare_claim_pair` (only `tests/test_evidence_intelligence.py:102`); `src/sycophancy_search/citation_graph.py:248` `list_snapshots` (only `tests/test_citation_graph.py:54`); `src/sycophancy_search/facets/patents.py:164` `group_patent_families` (only `tests/facets/test_facet_adapters.py:163`).

## 4. Tests coupled to implementation details (read and verified)

1. **Source-text assertions instead of behaviour** — `tests/test_scale_link_validator.py`:
   - lines 64–67: `assert "not a Safari" in inspect.getsource(m.browser_engine_check)` and `assert 'launch_args["channel"] = "msedge"' in inspect.getsource(...)`
   - line 91: `assert '{"chromium", "webkit", "firefox", "edge"}' in src` (where `src = inspect.getsource(m.run)`)
   - lines 111–113: asserts the literal string `'await page.route("**/*", guard)'` is absent from source.
   Each test passes if a string survives in the code, even when the behaviour is wrong.
2. **Literal app-source matching** — `tests/test_model_first_ranking.py:145` builds `st.checkbox("{label}",True,` and checks it appears in `app.py`. A formatting change breaks it; a broken checkbox state does not.
3. **Keyword-in-source safety checks** — `tests/test_validation_1_7_gates.py:75–76` asserts `'eval(' not in source` and a prompt string is present in `validation_1_7/model_comparison.py`. These are lint-like checks written as tests.
4. **Substring presence checks** — `tests/test_streamlit_navigation.py:48, 107` (`assert item in source`) over a list of UI labels.
5. **Private hooks monkeypatched** — `tests/providers/conftest.py:29–30` patches `providers._cache_get` and `providers._cache_put`, and `providers.time.sleep`. `tests/test_providers.py:126–127, 194, 239, 300, 319, 337` patch the same private `_cache_get`/`_cache_put`. Any internal rename breaks many tests at once.
6. **Call-count assertions as the main oracle** — `tests/test_providers.py:82` (`session.get.assert_called_once()`) and `:133` (`validate.assert_called_once_with("api.openalex.org", 443)`).
7. **Private-function calls in tests** — about 205 call sites of `obj._name(...)` across `tests/`.

Scope: a grep found 20 lines that `patch`/`setattr` a `_`-prefixed name, across 22 test files. Only the files cited above were opened; the rest are unverified.

## 5. Slowest tests (junit `time`, per-test, under xdist)

Sum of per-test times is 1,507 s against 413.5 s wall because of parallel workers.

| Test | Seconds |
|---|---|
| `tests/access/test_access_app.py::test_every_visible_page_renders_without_secrets_for_each_role` | 124.7 |
| `tests/test_refine_scope.py::test_refine_scope_offers_angles_and_uses_the_chosen_one` | 66.8 |
| `tests/test_refine_scope.py::test_refine_scope_model_failure_is_reported_without_blocking` | 66.6 |
| `tests/test_streamlit_navigation.py::test_streamlit_navigation_sections_render_without_app_errors` | 37.8 |
| `tests/datasets/test_dataset_panel_e2e.py` (glucose.parquet case) | 35.4 |
| `tests/test_saved_collections_app.py::test_save_a_dataset_result_and_reopen_it` | 34.3 |
| `tests/access/test_access_app.py` (researcher role case) | 34.0 |
| `tests/collections/test_collection_analysis_app.py::test_analyse_then_export_and_detect_a_stale_analysis` | 28.6 |
| `tests/test_product_strength_cross_feature.py::test_scale_engine_2000_records_with_failed_model_then_audit` | 28.1 |

Streamlit `AppTest`/app-level tests dominate the slow list. The 124.7 s access test is the single largest cost.

## 6. Recommended module-by-module order

Refactor one module at a time; run that module's tests before and after each change. Keep every fail-closed assertion. `AGENTS.md` forbids loosening or deleting assertions to get green; a changed test needs a regression test for the new contract.

1. **`tests/test_scale_link_validator.py` + `browser_compatibility.py`** (56% covered, the densest source-text assertions). Replace `inspect.getsource` checks with calls that exercise `browser_engine_check` and `run` behaviour.
2. **`tests/providers/` + `tests/test_providers.py` + `providers.py`** (private `_cache_*` patches). Patch at the transport boundary (`ScriptedSession` already exists), not on private helpers.
3. **`citation_integrity_agent.py`, `citation_intelligence/metadata.py`, `citation_intelligence/llm_adapter.py`, `verifier.py`** (lowest coverage). Add behaviour tests before any deletion. Resolve the 54 "likely unused" candidates here only after a runtime or import check.
4. **`tests/autonomous_control/` for `completion_event.py`, `cloud_tasks.py`, `gateway_client.py`, `repair_policy.py`** (50–73% covered, gating logic). Keep the gate assertions; add missing branch tests.
5. **`test_model_first_ranking.py`, `test_streamlit_navigation.py`, `test_validation_1_7_gates.py`** (source-text checks). Replace with rendered-widget or behaviour checks, with the same contract.
6. **Slow app tests** (`test_access_app.py`, `test_refine_scope.py`). Move to a shared fixture or the e2e tier only after the behaviour is covered elsewhere.
7. **Verification for each step:** run the module's tests against the current code, then against a deliberately broken copy (e.g. a changed gate condition). The refactored test must fail on the broken copy. This is the false-positive check.

## 7. Open items and not verified

- The 3 `test_autonomous_cycle.py` failures were not re-run as non-root. The cause is taken from `base.log` only.
- The vulture check is grep-based. Dynamic references (`getattr`, string-based Streamlit keys, CLI entry points) could be missed; the 54 candidates need a runtime or import check before any removal.
- `tests/tmp_api_workspace/` origin not checked.
- Nothing was committed.
