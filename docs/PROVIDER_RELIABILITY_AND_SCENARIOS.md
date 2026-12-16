# Scholarly provider reliability, health reporting and the scenario runner

Scope: directive sections 5.1 (provider reliability), 11 (benchmarking) and 13
(operational metrics) for the five live scholarly providers — OpenAlex, Crossref,
Semantic Scholar, arXiv and Europe PMC. Facet providers (datasets, journals,
patents, primary sources) are out of scope here; they share the same transport.

## 1. Adapter audit (`src/sycophancy_search/providers.py`)

All five adapters call `_request`, the only outbound path. It enforces the HTTPS
host allowlist, the secure egress proxy, public-DNS validation, no redirects,
streamed bodies under 8 MB, header/credential binding and the private SQLite cache.

| Concern | Before | Now |
|---|---|---|
| Pagination | One request, silently capped at 100 records | Fixed-size pages (100) until `per_page` is met, a short page, or `SYCO_PROVIDER_MAX_PAGES` (default 5, max 10). OpenAlex `page`, Crossref `offset` (≤ 10,000), Semantic Scholar `offset` + `next` (< 1,000), arXiv `start` with a 3 s pause between pages, Europe PMC `cursorMark`. Requests of ≤ 100 records are unchanged: one call, same URL and parameter order (existing cache entries still hit). |
| Retry / back-off | 4 attempts on 408/425/429/5xx, timeouts and connection errors; `2^n + jitter` back-off; Retry-After clamped to 30 s and then retried anyway | Same retry set and back-off (1 s, 2 s, 4 s + up to 1 s jitter, cap 12 s). Retry-After (seconds or HTTP-date) is honoured; a Retry-After over 30 s now fails at once as `rate_limited`/`provider_unavailable` instead of sleeping 30 s and hammering again. Proxy tunnel refusals (403/407) are still not retried. |
| Status handling | A 4xx/5xx was only rejected if `raise_for_status()` raised | Status codes are checked explicitly; a non-retryable 4xx is never parsed as data. |
| Timeouts | Per-request timeout (25 s, arXiv 45 s) | Unchanged; asserted in tests. |
| Rate limits | Semantic Scholar 1 req/s pacing; arXiv 3 s between providers | Unchanged, plus arXiv 3 s between pages. |
| Cache | Any 200 JSON object was cached | Payloads are shape-validated before caching; a cached payload that fails validation is a miss. Failures are never cached. |
| Malformed responses | Missing result containers became `[]` → reported as `zero_results`; arXiv error entries parsed as papers | Missing containers raise `ProviderResponseError` (status `error`, class `malformed_response`). Genuine empty answers are accepted only when the provider says so (Semantic Scholar `total: 0`, Europe PMC `hitCount: 0`, an Atom feed with no entries). arXiv `/api/errors` entries and non-Atom documents are errors. |
| Identifiers | OpenAlex dropped PMID/PMCID; Semantic Scholar dropped PubMed/PMC/arXiv ids; old-style arXiv ids lost their archive (`hep-th/9901001` → `9901001`) | All preserved (`pmid`, `pmcid`, `arxiv_id`, `openalex_id`, `semantic_scholar_id`, `europepmc_id`/`europepmc_source`). DOIs lose resolver/`doi:` prefixes but keep their case. |
| Normalised fields | Europe PMC `resultType=core` venue, publication type and keywords were always empty (read from lite-only fields) | Read from `journalInfo`, `pubTypeList`, `keywordList` with lite fallbacks. Every record carries `title, doi, abstract, year, authors, source, url, venue, publication_type, keywords`; extra identifiers only when present. |
| Telemetry | Egress-not-configured and DNS failures left no request event | Every request event records `attempts`, `retries`, `retry_reasons`, `backoff_s`, `retry_after_s`, `cache_enabled`/`cache_hit`, `http_status`, `error` and `error_class`. |

### Status vocabulary

`search_all(..., return_diagnostics=True)` reuses the facet search vocabulary
(`facets/search.py`) and adds a coarse `status_group`:

| `status` | `status_group` | Meaning |
|---|---|---|
| `success` | `success` | Records returned |
| `zero_results` | `success_empty` | Provider answered with a genuine empty result |
| `blocked_egress_not_configured` | `egress_blocked` | `SYCO_PUBLIC_EGRESS_PROXY` unset/invalid |
| `blocked_egress_host_not_allowed` | `egress_blocked` | Proxy refused the tunnel (host not on the Squid allowlist) |
| `blocked_egress_dns_failed` | `egress_blocked` | Public-DNS validation failed (refinement) |
| `blocked_missing_credential` | `credentials_missing` | Required key absent |
| `blocked_invalid_credential` | `credentials_invalid` | Provider answered 401/403 to a request that carried a key (or NCBI's 400 "API key invalid") |
| `blocked_provider_refused` | `access_refused` | Provider answered 401/403 to a request without a key |
| `rate_limited` | `rate_limited` | 429 after retries, or a Retry-After beyond 30 s |
| `provider_paused` | `paused` | Adapter raised `ProviderPaused` |
| `provider_unavailable` | `unavailable` | 5xx or connection errors after retries (refinement) |
| `provider_timeout` | `timeout` | Timeouts after retries |
| `provider_malformed_response` | `malformed_response` | Not the documented response shape, invalid JSON/XML, or a provider error entry |
| `error` | `error` | Other 4xx, unexpected failure |

Every status also has a plain-language `status_label` (`providers.STATUS_LABELS`),
shown in diagnostics and in the Research Facets status table for article
providers. The last three rows and `blocked_invalid_credential` were split out of
`provider_unavailable` / `error` / `blocked_provider_refused` by the scholarly
acceptance work (`docs/SCHOLARLY_PROVIDER_ACCEPTANCE.md`).

`classify_provider_failure` never maps a failure to `success` or `zero_results`.
Diagnostics also carry `error_class`, `cache_misses` and `retries`. Existing keys
are unchanged, so `engine.py` and the facet code keep working. The facet code still
uses its own `_status_for` (with `error` where this module says
`provider_unavailable`/`blocked_egress_dns_failed`); it can adopt
`classify_provider_failure` in a later change.

## 2. Provider health report (`src/sycophancy_search/provider_health.py`)

`build_provider_health(diagnostics, events=None)` returns a JSON-serialisable
report: per provider `status`, `status_group`, `available`, `status_counts`,
`records_returned`, `search_error_rate`, search-level p50/p95, `last_error_class`,
`last_error`, and a `transport` block (requests, network requests, attempts,
retries and reasons, back-off seconds, cache hits/misses/hit rate, network-request
latency p50/p95/max, request error rate, error classes, HTTP status counts). An
optional `events` list adds a per-host view of raw `_REQUEST_EVENTS`. All strings
pass through the URL/query redactor, and the values of `SEMANTIC_SCHOLAR_API_KEY`,
`OPENALEX_API_KEY`, `OPENALEX_MAILTO`, `CROSSREF_MAILTO`, `SYCO_PUBLIC_EGRESS_PROXY`,
`PATENTSVIEW_API_KEY` and `COURTLISTENER_API_TOKEN` are scrubbed wherever they occur.

CLI (one additive subcommand in `cli.py`):

```
sycophancy-search provider-health --input outputs/run/result.json   # saved diagnostics, no network
sycophancy-search provider-health --query "vitamin D" --per-provider 5   # live probe via secure transport
```

Without egress configured the live probe reports every provider as
`blocked_egress_not_configured` (overall `unavailable`), never as empty.

## 3. Scenario runner (`benchmark/provider_scenario_runner.py`)

Grid: five providers × the five pre-registered skewed biomedical cohorts from
`docs/RESEARCH_ACCEPTANCE_BENCHMARK_25.md`, read verbatim from
`benchmark/topic_suite/research_acceptance_pilot_v1.csv` (PR #159). The runner
refuses to start if that file no longer matches its `FIXTURE_MANIFEST.json` digest.
No filters are added; P03's date window is the query text itself.

```
python benchmark/provider_scenario_runner.py                       # --offline, 1 pass
python benchmark/provider_scenario_runner.py --offline --passes 2  # second pass measures cache reuse
python benchmark/provider_scenario_runner.py --live --per-provider 20 --save-records outputs/provider_scenarios/records
```

* `--offline` (default) replays `benchmark/fixtures/provider_scenarios/*.json`
  through the production adapters, `_request`, validation, cache and diagnostics.
  Only the socket, proxy lookup, DNS check and `sleep` are replaced (sleeps are
  counted as `virtual_sleep_s`). Each pass re-arms the recorded sequences.
* `--live` uses the real secure transport. Blocked, rate-limited or unavailable
  cells are recorded as such; nothing is substituted.
* Both modes use a private temporary cache unless `--cache-path` is given.
  `--save-records` writes the fetched records (JSONL, tagged with `data_origin`)
  so a later ranking run can work from stored results ("fetch once, store, then rank").

Output (`outputs/provider_scenarios/provider_scenarios_<mode>.json`, git-ignored):

* `manifest`: commit, timestamps, providers, `per_provider`, passes, cache mode,
  scenario suite path/digest/`frozen`, fixture digests and responses served.
* `machine_diagnostics`:
  * `cells` (pass × provider × scenario): status, status group, error class,
    records, unique records, duplicates and duplicate rate (exact DOI → PMID →
    PMCID → source-id identity, normalised title only as a last resort),
    identifier coverage (DOI, PMID, PMCID, abstract, any persistent id), search
    latency and request p50/p95, cache hits/misses, request/error/retry counts,
    retry reasons, HTTP statuses, the raw diagnostics.
  * `scenarios`: merged pool across providers (cross-provider duplicate rate and
    coverage), provider share, providers succeeded / failed / empty.
  * `providers`: per-provider totals.
  * `operational`: the provider health report above.
* `human_evaluation`: nDCG@5/@10, precision@10, recall@10 are
  `"DEFERRED: needs human labels"`. No relevance number is derived from machine
  signals.

A markdown operational summary is written next to the JSON (`*_ops.md`).

### Synthetic fixtures

`benchmark/fixtures/provider_scenarios/build_fixtures.py` regenerates the five
fixture files deterministically (a test checks the committed files match). They
are invented records in each provider's documented response shape: titles start
`[SYNTHETIC FIXTURE]`, DOIs use the `10.5555` test prefix, PMIDs are nine-digit
numbers beyond the real PubMed range, URLs use `example.invalid`, arXiv ids use
the impossible month `9999.`, and every raw record has `"_synthetic": true`. Two
cells are labelled failure injections: Semantic Scholar × P04 (one 429 with
`Retry-After: 1`, then success) and Crossref × P05 (four 503s → `provider_unavailable`).
arXiv answers P02 and P05 with empty feeds. These exercise the metrics; they are
not live coverage and not evidence. The files are registered in
`benchmark/FIXTURE_MANIFEST.json`.

## 4. Operational report (`scripts/ops/ops_report.py`)

```
python scripts/ops/ops_report.py --input outputs/provider_scenarios/provider_scenarios_offline.json --out-dir outputs/ops
```

Reads any document carrying provider diagnostics (runner report, engine result,
bare list), writes `ops_report.json` (health report plus `source.data_origin`) and
`ops_report.md` (p50/p95, error rates, cache hit rate, retries per provider). It
never touches the network. Reports from synthetic replays are titled as such.

## 5. PubMed E-utilities: added (decision revised)

The first version of this document decided against a PubMed search adapter
because Europe PMC already returns MEDLINE records. That decision was revised:
PubMed is now the sixth scholarly adapter (`providers.search_pubmed`, esearch for
"Best Match" ranked PMIDs, then efetch for PubMed XML), registered in
`PROVIDERS`, the articles facet, the engine's provider summary and the scenario
runner. It adds PubMed's own ranking and MeSH-mapped recall, PubMed publication
types and CommentsCorrections links (retractions, errata) on the search records
themselves. Details, limits and the Squid allowlist need are in
`docs/SCHOLARLY_PROVIDER_ACCEPTANCE.md`.

## 6. Limits and external dependencies

* Live runs need `SYCO_PUBLIC_EGRESS_PROXY` and the egress allowlist; Semantic
  Scholar works best with `SEMANTIC_SCHOLAR_API_KEY`. No live run was made for
  this change; all tests are offline and deterministic.
* Offline latencies measure local parsing only and are not provider latencies.
* There is no overall wall-clock deadline per request: worst case is four
  attempts × timeout plus back-off.
* Duplicate detection is exact-identifier based; near-duplicates (preprint vs
  journal version without a shared id) are not merged here.
* Relevance metrics stay DEFERRED until two-reviewer labels exist.
