# Master system architecture

This describes the system as it stands on `main` (3dc2adc) plus the open PRs #166 to #172. Parts that
exist only in an open PR are marked *(PR #n)*.

## 1. Request path for a facet search

```
Streamlit app.py  ──►  facets.search.run_facet_search(query, facets, limit)      (PR #166, page in PR #171)
                          │
                          ├─ per facet: FACET_PROVIDERS[facet] → adapter.search(query, limit)
                          │     datasets:        DataCite /dois, Zenodo /api/records
                          │     journals:        DOAJ v4, Crossref /journals, OpenAlex /sources
                          │     patents_ip:      PatentsView PatentSearch API (X-Api-Key)
                          │     primary_sources: Federal Register, ClinicalTrials.gov v2, CourtListener v4
                          │
                          ├─ each adapter → providers._get → providers._request
                          │     fixed HTTPS host allowlist (FACET_PROVIDER_HOSTS)
                          │     required SYCO_PUBLIC_EGRESS_PROXY, else SecureEgressError
                          │     no redirects, 8 MB cap, retries, SQLite cache
                          │     credential header only for its own origin; value never logged
                          │
                          ├─ normalise → UnifiedResearchItem (+ facet `extension`)
                          ├─ deduplicate by normalised identifier only (DOI, patent number, …)
                          └─ rank_items → {item, relevance, credibility, rank, why_retrieved}
                     ◄── results + per-provider status:
                          success | zero_results | blocked_egress_not_configured |
                          blocked_egress_host_not_allowed | blocked_missing_credential |
                          rate_limited | blocked_provider_refused | error
```

A provider that cannot be reached returns a status, never invented records. The page shows the status
table and a plain warning when no provider for a facet could be searched.

## 2. Components

| Component | Location | Role |
|---|---|---|
| Secure transport | `src/sycophancy_search/providers.py`, `secure_egress.py` | Only way out to the internet. Host allowlist, proxy requirement, redaction, request telemetry. |
| Unified record | `unified_research_item.py`, `facets/schema.py` *(PR #166)* | One shape for all five facets; facet-specific fields go in `extension`. Unknown stays unknown. |
| Facet adapters | `facets/datasets.py`, `journals.py`, `patents.py`, `primary_sources.py` *(PR #166)* | Map each provider's JSON to the unified record. Patent applications are labelled applications. |
| Ranking | `facets/ranking.py` *(PR #166)*, `ranker.py` (articles) | Relevance and credibility per item with a one-line reason. |
| Dataset readers | `dataset_readers.py` *(PR #167)* | Profile local dataset files safely: format allowlist, size and depth limits, formula flagging, no macros, no pickles. |
| Visual patent similarity | `visual_patent.py` *(PR #168)* | Perceptual and structural features of a drawing; ranks entries in a local, provenance-tagged index. Results are labelled candidates with a legal caveat. |
| Claim verification | `claim_verification.py` *(PR #169)*, `evidence_intelligence.py` | Splits a claim into parts, keeps only eligible evidence, gives plain outcomes. Search snippets and model output are never evidence. |
| Research Map | `research_map/` | Saved maps as JSON per map under `data/workspace/research_maps/<project>`. |
| Facet → map import | `facets/saved_map.py` *(PR #171)* | Adds ticked results to a new or existing map; skips duplicates; links by identifier only. |
| PRI / IASR | `model_orchestration.py`, `research_intelligence_workflows.py` | Evidence-ID-constrained reasoning over items; still paper-shaped (gap G7). |
| Licensing and access | `licensing/`, `access_resolver.py` | SPDX catalogue and access states for papers. |
| Autonomous control | `autonomous_control/` | Prompt intake, engineering pipeline, repair policy, judge policy, notifications, cloud supervisor. |
| Egress check | `scripts/ci/verify_tailscale_egress.sh` | Tailscale ACL, port 443 edge, Mac reachability, Squid routes; facet routes *(PR #172)* are non-gating. |

## 3. Trust boundaries

1. **Internet → app:** only through `providers._request`, only to allowlisted HTTPS hosts, only via the
   Squid proxy on Gagan's Mac reached over Tailscale. No proxy configured means no outbound request.
2. **Secrets:** read from environment variables (GitHub secrets in CI). Never placed in URLs, logs,
   status tables, error messages or test fixtures. Errors are redacted to the exception class and HTTP
   status.
3. **Uploaded files:** dataset files and drawings are parsed with format allowlists and hard limits; no
   code execution paths (no macros, pickles or external links).
4. **Models:** LLM output is never evidence and never overrides deterministic gates, licence or access
   state, or human gold labels.

## 4. Data at rest

| Data | Where | Notes |
|---|---|---|
| Provider response cache | SQLite under the workspace data directory | Keyed by request; no credential values stored. |
| Saved maps | `data/workspace/research_maps/<project>/map_<12 hex>.json` | One JSON file per map. |
| Patent drawing index | JSON written by `PatentDrawingIndex.to_json` *(PR #168)* | Versioned; every entry must carry provenance. |

## 5. CI topology

`research-workspace-ci.yml`, `security-platform-ci.yml` and `browser-e2e.yml` run on every PR
(Python 3.11, 3.12, 3.13; Chromium and WebKit). `tailscale-infrastructure-smoke.yml` and
`large-corpus-retrieval-ablation.yml` exercise the live network path. `claude-oauth-smoke.yml` and the
`cloud-*` and `project-*` workflows drive the autonomous engineering loop.
