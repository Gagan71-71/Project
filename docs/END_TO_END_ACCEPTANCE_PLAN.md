# End-to-end acceptance plan

**Baseline:** `main` at `b35ffe1edf3bd3573c8eac4d01fdb480ea9020b0`. Item status lives in
`docs/engineering_inventory.json`.

Acceptance means a real request through the real path, judged against evidence a person can check.
Mocked or synthetic tests prove the code behaves; they do not prove acceptance. `NOT_TESTED` is never
reported as `PASS`.

## Stage 0. Preconditions (outside actions)

| # | Precondition | Owner | How to confirm |
|---|---|---|---|
| P1 | Squid running on the Mac and listening on the Tailscale address | Gagan | `tailscale-infrastructure-smoke.yml`: Squid routes PASS (today `curl_exit=7`). |
| P2 | Squid allowlist includes the facet hosts and `api.uspto.gov` | Gagan approves `docs/FACET_PROVIDER_EGRESS.md` | The `facet_*` route checks report PASS. |
| P3 | `USPTO_ODP_API_KEY` stored as a GitHub secret (PR #182) | Gagan gets a free USPTO Open Data Portal key (USPTO.gov account verified through ID.me) | The USPTO ODP provider changes from `blocked_missing_credential`. PatentsView stays `provider_paused` (USPTO paused it on 2026-03-20). |
| P4 | Optional `COURTLISTENER_API_TOKEN` | Gagan, optional | CourtListener works anonymously at a lower rate without it. |
| P5 | Claude weekly limit available | Resets Fri Dec 18, 1 AM Phoenix | `claude-oauth-smoke.yml` succeeds. |
| P6 | Blinded LLM-panel labels for the 25-case benchmark (replaces human gold labels, which are no longer required) | ChatGPT, Claude and Gemini judges per `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md` | Label files committed with judge model IDs and evidence class `LLM_JUDGED`; no model judges its own output; never presented as human labels. |
| P7 | Ollama on the Mac for the claim verifier (PR #185) | Gagan | `SYCO_LOCAL_VERIFIER_URL` and `SYCO_LOCAL_VERIFIER_MODEL` set; a claim check reports a model digest. |

No money is spent on any of these. The USPTO ODP key is free; asking for it is Gagan's account step.

## Stage 1. Offline gates (every PR)

1. Full regression on Python 3.11, 3.12 and 3.13.
2. Security regression and static analysis.
3. Streamlit AppTest, including the Research Facets page with patched providers.
4. Browser E2E on Chromium and WebKit, including
   `test_research_facets_reports_blocked_providers_and_invents_no_results`.
5. Egress script tests (`tests/test_verify_tailscale_egress_script.py`) and the negative egress suite
   (`tests/security/`, PR #187).
6. Docs freshness: `python scripts/ci/check_engineering_docs.py`.

## Stage 2. Live provider smoke (after P1, P2, P3)

Run `python benchmark/provider_scenario_runner.py --live` (PR #180) and `sycophancy-search provider-health`.
For each provider, through `providers._request` with the real proxy:

| Check | Pass condition |
|---|---|
| Reachability | HTTP 200 through Squid, no redirect followed |
| Shape | At least one record normalises into `UnifiedResearchItem` with a valid identifier |
| Identity | DOI, patent number or registry ID matches the source record exactly |
| Status mapping | A forced 429 shows `rate_limited`; a missing key shows `blocked_missing_credential` |
| Secrets | No key value in logs, status table, error text or artifacts |

Record p50 and p95 latency, cache hit rate and error rates per provider.

## Stage 3. Application path

1. Open the Research Facets page in Chromium, search each facet, confirm results and statuses.
2. Tick results and add them to a new map; reopen the map and confirm nodes and no duplicates.
3. Confirm restricted records appear only in the restricted section.
4. Verify a claim with eligible evidence; confirm search snippets are refused as evidence.

## Stage 4. Benchmark (after P6)

Run the 25-case-per-facet pilot in `docs/RESEARCH_ACCEPTANCE_BENCHMARK_25.md`. Report nDCG@5 and @10
with judged coverage, identifier accuracy, abstention and restricted-routing accuracy. LLM-panel results are
labelled `LLM_JUDGED`, kept separate from published-annotation metrics, and cannot overrule identifiers, licence or access state.

Hard rejections regardless of score: a fabricated identifier, a quote not found at its locator, an
unsupported licence or access claim, an application shown as a granted patent.

## Stage 5. Release decision

Only after stages 1 to 4 pass, and only with Gagan's explicit authorisation to merge or deploy.
