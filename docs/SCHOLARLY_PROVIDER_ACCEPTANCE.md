# Scholarly provider acceptance (roadmap 3.1 and 3.6)

Scope: the six scholarly search adapters — OpenAlex, Crossref, Semantic Scholar,
arXiv, Europe PMC and, new here, PubMed — plus identity/provenance. Builds on
`docs/PROVIDER_RELIABILITY_AND_SCENARIOS.md` (pagination, Retry-After, health
report, scenario runner). Everything below is tested offline; nothing was run
against a live provider.

## What exists now

| Item | Where | What it does |
|---|---|---|
| RS-01 contract matrix | `src/sycophancy_search/provider_contracts.v1.json`, `provider_contracts.py` | Version 1.0.0. Per provider: endpoint(s), auth and where a key goes, rate limit (what the code enforces and what the provider documents, with source URL), query fields, pagination, timeout, retry policy, terms/licence metadata, licence/access evidence fields, expected response schema. `check_contracts()` compares it with the code; tests fail if an adapter has no entry or an entry has no adapter, and replay each adapter to confirm host, path, timeout, query parameters, key placement and response container. |
| PubMed adapter | `providers.search_pubmed` | esearch (`db=pubmed`, `sort=relevance`, JSON) then efetch (PubMed XML) per page of up to 100 PMIDs; keeps esearch order; title, abstract (with section labels), year, authors, journal, DOI, PMID, PMCID, publication types, keywords, MeSH terms and CommentsCorrections links (retraction/erratum/concern). Optional `NCBI_API_KEY` and `NCBI_EMAIL` from the environment only, sent as `api_key`/`email` query values that the transport redacts from every event and error. Paced to 3 req/s, 10 with a key. Registered in `PROVIDERS`, `PROVIDER_HOSTS`, `ALLOWED_PROVIDER_HOSTS`, the articles facet, the engine summary, the scenario runner and the synthetic fixtures. |
| RS-03/RS-04 statuses | `providers.STATUS_GROUPS`, `STATUS_LABELS`, `status_label()` | Each failure class has its own status and plain-language label (table below). The articles facet now uses the same classification, so the Research Facets status table shows it. |
| RS-05 / 3.6 identity | `src/sycophancy_search/scholarly_identity.py` | Normalises DOI, PMID, PMCID (with `.N` version) and arXiv ids (with `vN`); classifies records as preprint, published, correction, retraction or expression of concern; groups records that share an identifier only within the same kind and version; links the rest with relations (`preprint_of`, `version_of`, `corrects`, `retracts`, `retracted_by`, ...). A retracted article stays the published record with `retracted: true`. Each cluster keeps per-provider provenance and per-provider licence/access. |
| RS-07/RS-10 metrics | `src/sycophancy_search/provider_metrics.py` | From a recorded scenario-runner report: per-provider coverage, records, unique identities/DOIs/PMIDs, identifiers no other provider found, duplicate rate, DOI/PMID coverage, top-10 overlap (Jaccard per provider pair), search latency p50/p95/max, error rate and classes, empty and abstention rates. nDCG/precision/recall are `NOT_RUN` (DEFERRED: needs two-reviewer labels). CLI: `python -m sycophancy_search.provider_metrics --input report.json --out metrics.json --markdown metrics.md`. |
| RS-08 licence/access | `src/sycophancy_search/licensing/source_access.py` | Adapters keep the licence/access facts they were given (`record["access_evidence"]`). Classification per source: licence `declared` (normalised term + kind) or `unknown`; access `open_access`, `not_open_access`, `conflicting` or `unknown`. Open access or a PMC listing never implies a licence; providers are never pooled. |
| RS-02/RS-06/RS-09 command | `scripts/providers/scholarly_live_acceptance.py` | One command, one execution record per provider per frozen query (request id, run id, provider, scenario, query, start time, elapsed ms, status/group/label, error class, sanitised error, records, requests, HTTP statuses, retries), plus the scenario report, metrics and a verdict. |
| CI-LIVE-FACET | `.github/workflows/scholarly-provider-live-acceptance.yml` | `workflow_dispatch` only, from `main`; same Tailscale OIDC + Squid pattern and secret names as the existing live workflows; uploads the records; missing secrets or an egress/credential block end as a failed `BLOCKED_EXTERNAL` job. |

## Failure classes and statuses

| Class | Status | Group |
|---|---|---|
| Provider unavailable (5xx, connection failure) | `provider_unavailable` | `unavailable` |
| Invalid credentials (401/403 with a key sent; NCBI 400 "API key invalid") | `blocked_invalid_credential` | `credentials_invalid` |
| Refused without a key (401/403) | `blocked_provider_refused` | `access_refused` |
| Missing required key | `blocked_missing_credential` | `credentials_missing` |
| Rate limited | `rate_limited` | `rate_limited` |
| Timeout | `provider_timeout` | `timeout` |
| Malformed response | `provider_malformed_response` | `malformed_response` |
| Egress proxy not configured | `blocked_egress_not_configured` | `egress_blocked` |
| Egress proxy refused the host | `blocked_egress_host_not_allowed` | `egress_blocked` |
| Public-DNS validation failed | `blocked_egress_dns_failed` | `egress_blocked` |
| No results (provider said so) | `zero_results` | `success_empty` |

`tests/providers/test_failure_status_matrix.py` injects every class for every
provider and checks that the statuses and labels are pairwise distinct. Crossref,
arXiv and Europe PMC take no key, so for them a 401/403 is
`blocked_provider_refused`; "invalid credentials" does not apply.

Changed for existing callers: timeouts used to be `provider_unavailable`, malformed
answers `error`, and a 401/403 to a keyed request `blocked_provider_refused`. Other
facets (datasets, journals, patents, primary sources) keep their own mapping.

## Running the live acceptance (needs Gagan)

```
python scripts/providers/scholarly_live_acceptance.py --live --out-dir outputs/scholarly_acceptance
```

or the **Scholarly provider live acceptance (manual)** workflow from `main`.
Exit codes: 0 `PASS`, 1 `FAIL`, 3 `BLOCKED_EXTERNAL`. `--offline` replays the
synthetic fixtures and always reports `OFFLINE_REPLAY_ONLY`, never a pass.

Prerequisites, none of which exist yet:

1. Squid running on the Mac with the research-provider allowlist applied.
2. `eutils.ncbi.nlm.nih.gov` added to that allowlist. It is not in
   `docs/FACET_PROVIDER_EGRESS.md` or in the route checks of
   `scripts/ci/verify_tailscale_egress.sh`; until it is allowed, PubMed cells are
   `blocked_egress_host_not_allowed` and the verdict is `BLOCKED_EXTERNAL`.
   (`integrity.py` and `research_currency.py` already call this host.)
3. Optional: `NCBI_API_KEY` locally for the faster limit. The workflow does not
   use it (no new secrets), so PubMed runs at 3 requests/second there.

## Limits

* The contract matrix's rate-limit and terms text is a documentation snapshot;
  each entry links its source and must be re-checked. The code-checked fields are
  enforced by tests.
* Identity matching is exact-identifier only. A preprint and its journal version
  that share no identifier are neither merged nor linked.
* An unversioned arXiv/PMC reference is not assumed to be any particular version:
  it forms its own cluster linked by `version_of`.
* Notice kinds come from publication types and title patterns ("Correction to:",
  "Retraction notice to ..."). A notice with neither is classed as published.
* Offline latencies measure local parsing only. No relevance number exists.
* `benchmark/run_large_corpus_retrieval_ablation.py` keeps its pre-registered
  five-provider list; PubMed is not added to that frozen experiment.
