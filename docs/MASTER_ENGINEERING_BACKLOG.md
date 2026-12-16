# Master engineering backlog

**Repository:** `Gagan71-71/Project` (Formidable)
**Baseline:** `main` at `3dc2adc3c88e7586ffdca3da18bdd825e16c6ef8` (PR #159), 2026-12-16
**Source of the backlog:** the master directive of 2026-12-16 (sections 3 to 18)
**Maintained with:** `docs/IMPLEMENTATION_STATUS.md` (per-item evidence), `docs/KNOWN_LIMITATIONS.md`,
`docs/RELEASE_READINESS.md`.

## How to read this file

Every item has one status label:

| Label | Meaning |
|---|---|
| COMPLETE | Merged to `main`, tested, and accepted against live or human-labelled evidence where the item needs it. |
| IMPLEMENTED_UNVERIFIED | Code and offline tests exist (merged or in an open PR) but live acceptance has not run. |
| PARTIAL | Some of the item exists; the rest is listed. |
| NOT_IMPLEMENTED | Nothing usable exists yet. |
| FAILING | Exists but a test or workflow run fails. |
| BLOCKED_EXTERNAL | Cannot progress without an outside action (a key, a running service, a human label, an approval). |
| DEFERRED | Deliberately postponed. |

Nothing in this file is marked COMPLETE on the strength of an open pull request. Open PRs are
IMPLEMENTED_UNVERIFIED at best until they are merged and live acceptance runs.

## Dependency order

```
M0 baseline and inventory
 └─ M1 secure transport + facet adapters (#166) ─┬─ M2 dataset readers (#167)
                                                  ├─ M3 claim verification (#169)
                                                  ├─ M4 visual patent similarity (#168)
                                                  └─ M5 Research Facets UI + Saved Map import (#171)
M6 egress: Squid running on the Mac + facet hosts allowlisted (#172 written change, needs approval)
 └─ M7 live provider acceptance (needs M6, PATENTSVIEW_API_KEY)
     └─ M8 25-case benchmark with human gold labels → release decision
```

## Backlog

### Research facets (directive section 3)

| ID | Item | Status | Evidence or blocker |
|---|---|---|---|
| F-ART | Articles: OpenAlex, Crossref, Semantic Scholar, arXiv, Europe PMC search | IMPLEMENTED_UNVERIFIED | Present on `main` in `providers.py`. Live app-path acceptance blocked: Squid on the Mac is not listening (run 49831803679, curl exit 7). |
| F-DS | Datasets: DataCite and Zenodo metadata search | IMPLEMENTED_UNVERIFIED | PR #166 `facets/datasets.py`, tests `tests/facets/test_facet_adapters.py`. Live: BLOCKED_EXTERNAL (egress). |
| F-DS-READ | Safe dataset file readers (CSV, TSV, JSON, JSONL, Parquet, xlsx) | IMPLEMENTED_UNVERIFIED | PR #167 `dataset_readers.py`, 34 tests. Not yet wired into the UI. |
| F-JNL | Journals: DOAJ, Crossref journals, OpenAlex sources | IMPLEMENTED_UNVERIFIED | PR #166 `facets/journals.py`. Live: BLOCKED_EXTERNAL. |
| F-PAT | Patents/IP: PatentsView PatentSearch API | IMPLEMENTED_UNVERIFIED | PR #166 `facets/patents.py`; applications are never shown as granted. Live: BLOCKED_EXTERNAL. USPTO paused the PatentSearch API on 2026-03-20; the adapter reports `provider_paused` until a replacement endpoint exists. |
| F-VIS | Visual-to-patent similarity over a local drawing index | IMPLEMENTED_UNVERIFIED | PR #168 `visual_patent.py`, 13 tests on synthetic shapes. No licensed patent drawing corpus yet: BLOCKED_EXTERNAL for live use. |
| F-PRIM | Verifiable primary sources: Federal Register, ClinicalTrials.gov, CourtListener | IMPLEMENTED_UNVERIFIED | PR #166 `facets/primary_sources.py`. CourtListener token optional. Live: BLOCKED_EXTERNAL. |
| F-CLAIM | Claim verification (atomic claims, outcomes, source eligibility) | IMPLEMENTED_UNVERIFIED | PR #169 `claim_verification.py`, 9 tests. A live verifier model is not wired: with no verifier every part stays Unverified, by design. |

### Unified model, ranking, PRI and IASR (section 4)

| ID | Item | Status | Evidence or blocker |
|---|---|---|---|
| U-SCHEMA | Unified record with facet extension, identifiers, provenance | IMPLEMENTED_UNVERIFIED | `unified_research_item.py` on `main`; PR #166 adds the `extension` field and `facets/schema.py`. |
| U-DEDUP | Identifier-based de-duplication, no title-similarity merging | IMPLEMENTED_UNVERIFIED | PR #166 `facets/search.py::deduplicate`; invalid DOIs are not used as identity (test in `test_facet_search.py`). |
| U-RANK | Facet-aware ranking with explanations | PARTIAL | PR #166 `facets/ranking.py` gives relevance, credibility and a "why retrieved" line per item. Not calibrated against human labels (needs M8). |
| U-PRI-IASR | PRI and IASR over cross-facet items | PARTIAL | `model_orchestration.py` (lines ~398 to 420 on `main`) runs PRI and IASR over normalized items, but the reasoning contracts are still paper-shaped (gap G7 in `docs/MULTI_FACET_ACCEPTANCE_GAP_CLOSURE.md`). |
| U-REL | Typed relationships between records | PARTIAL | Research Map edges exist on `main`; facet import (PR #171) links by identifier only and never invents an edge from similar titles. |

### Saved Map and import (section 5)

| ID | Item | Status | Evidence or blocker |
|---|---|---|---|
| SM-IMPORT | Opt-in import of facet results into a Saved Map | IMPLEMENTED_UNVERIFIED | PR #171 `facets/saved_map.py`, 4 tests incl. Streamlit AppTest. Duplicates skipped by record id. |
| SM-JSON | Manual JSON map import | COMPLETE | On `main` before this work (research_map package and tests). |

### Access, licensing, provenance, security (section 6)

| ID | Item | Status | Evidence or blocker |
|---|---|---|---|
| A-TRANSPORT | Secure provider transport (allowlist, no redirects, size cap, required egress proxy) | IMPLEMENTED_UNVERIFIED | On `main` (`providers._request`) with offline security tests; the live path through Squid has never succeeded (N-SQUID). PR #166 extends the allowlist and adds per-provider credential headers without logging values. |
| A-CRED | Credentials from environment variables only, never in URLs | IMPLEMENTED_UNVERIFIED | PR #166 `_CREDENTIAL_PROFILES`; test `test_facet_transport.py` checks the key goes only to its own origin and is redacted. |
| A-LIC | Licence never inferred from free-to-read pages | PARTIAL | Paper licensing on `main` (`licensing/`). Facet records keep `licence` as `unknown` unless the source states one (PR #166). Dataset and patent reuse terms are not assessed per source yet. |
| A-RESTRICT | Restricted or paywalled records kept apart from main results | IMPLEMENTED_UNVERIFIED | PR #171 shows restricted records in a separate expander; no paywall bypass anywhere. |

### UI/UX and browser tests (section 7)

| ID | Item | Status | Evidence or blocker |
|---|---|---|---|
| UI-FACETS | Research Facets page with provider status table | IMPLEMENTED_UNVERIFIED | PR #171; navigation test now visits ten sections. |
| UI-E2E | Chromium and WebKit browser E2E for the new page | IMPLEMENTED_UNVERIFIED | PR #171 adds `test_research_facets_reports_blocked_providers_and_invents_no_results`; first run is in CI on #171. |
| UI-DATASET | Show dataset file profiles in the UI | NOT_IMPLEMENTED | Reader exists (#167); UI wiring is the next step. |
| UI-VISUAL | Upload a drawing and see similar patents | NOT_IMPLEMENTED | Engine exists (#168); needs a drawing corpus first. |

### Engineering triage, orchestration, Claude QA, judge (sections 8 and 9)

| ID | Item | Status | Evidence or blocker |
|---|---|---|---|
| E-PIPE | Prompt intake, engineering pipeline, repair policy, notifications | IMPLEMENTED_UNVERIFIED | `autonomous_control/` on `main` (PR #146 and earlier). Live cycle blocked by the weekly Claude limit (run 49832022480; resets Fri Dec 18, 1 AM Phoenix). |
| E-JUDGE | LLM judge secondary to deterministic gates and human labels | IMPLEMENTED_UNVERIFIED | `autonomous_control/judge_policy.py` on `main`. |
| E-ROOTUID | Three autonomous-cycle tests fail when run as root | FAILING (environment only) | `tests/test_autonomous_cycle.py` refuses a root host identity by design; passes in CI (non-root). Not a product defect. |
| E-V1V2 | `engineering_pipeline_v1.py`, `engineering_evidence_engine_v2.py` named in the directive | NOT_IMPLEMENTED | These files do not exist in the repo; the equivalent is `autonomous_control/engineering_pipeline.py`. |

### Network: Tailscale and Squid (section 10)

| ID | Item | Status | Evidence or blocker |
|---|---|---|---|
| N-443 | Port 443 gateway attribution and ACL check | COMPLETE | PR #157 merged; run 49831803679 shows ACL, 443 edge, OIDC and Mac reachability PASS. |
| N-SQUID | Squid egress proxy on the Mac | BLOCKED_EXTERNAL | Run 49831803679: every Squid request `curl_exit=7` (nothing listening). Needs Gagan to start Squid on the Mac. |
| N-FACET-HOSTS | Squid allowlist for the seven facet hosts | BLOCKED_EXTERNAL | PR #172 adds non-gating route checks and the written change `docs/FACET_PROVIDER_EGRESS.md`. Not applied; needs Gagan's yes. |

### CI, benchmark, test matrix, operations, docs (sections 11 to 15)

| ID | Item | Status | Evidence or blocker |
|---|---|---|---|
| CI-MATRIX | Python 3.11/3.12/3.13, security, AppTest, browser E2E, package build | COMPLETE | All checks succeed on `main` at 3dc2adc and on PRs #166, #167, #168. |
| CI-LIVE-FACET | Manual live-smoke workflow for facet providers | NOT_IMPLEMENTED | Deferred until egress works; the route checks in #172 are the first step. |
| B-25 | 25-case benchmark per facet plus mixed | BLOCKED_EXTERNAL | Protocol in `docs/RESEARCH_ACCEPTANCE_BENCHMARK_25.md`. Human gold labels pending; none have been invented. |
| OPS-PERF | p50/p95 latency, cache hit rate, provider error rates | PARTIAL | Transport records request events (`_REQUEST_EVENTS`); no dashboard or live numbers yet. |
| DOC-SET | Six backlog docs and a plain-English guide | IMPLEMENTED_UNVERIFIED | This PR. |

## Open pull requests from this backlog

| PR | Branch | Head SHA | What it adds |
|---|---|---|---|
| #166 | feature/research-facets-core | 4a3f7b5 | Dataset, journal, patent and primary-source adapters, ranking, de-duplication, credential headers |
| #167 | feature/dataset-safe-readers | 747b180 | Safe dataset file readers |
| #168 | feature/visual-patent-similarity | f68a873 | Visual similarity over a local drawing index |
| #169 | feature/claim-verification | b46b11c | Atomic claim verification |
| #171 | feature/facet-search-ui (stacked on #166) | 338cb9d | Research Facets page and Saved Map import |
| #172 | ci/facet-provider-egress-routes | 3af85ca | Egress route checks for facet hosts and the written Squid change |

**Merge order:** #166 first, then #171 (stacked on it). #167, #168, #169 and #172 are independent.
**Conflict resolved:** #170 merged to `main` (2b45fdc) and edited the same `def _request(...)` line as #166.
I merged `main` into #166 and #171 (no rebase), kept both changes, and mapped a Squid tunnel refusal to
the facet status `blocked_egress_host_not_allowed`.
