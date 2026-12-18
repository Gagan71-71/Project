# Multi-Facet Acceptance Gap Closure Plan

**Repository:** `Gagan71-71/Project`  
**Baseline:** frozen `party`; candidate implementation on `main`  
**Scope:** Datasets, Articles, Journals, Patents/IP, Verifiable Primary Sources  
**Policy:** interface parity, not identical native schemas; fast mocked/cached routine CI; live benchmarks at major milestones or explicit reconciliation; blinded multi-LLM adjudication (`LLM_JUDGED`) for comparative evaluation, separate from published-annotation metrics; strict rejection of safety regressions.

## Executive verdict

Step 7 is a structural compatibility bridge, not an accepted end-to-end multi-facet release. The common item model, adapter methods and manual Research Map JSON import are useful foundations. The core blockers are source retrieval, native record ingestion/evidence, facet-aware ranking and reasoning, source verification/licensing, automatic graph integration, and a missing five-facet benchmark.

No live API key or source connector can be marked accepted from repository configuration alone. Credentials are only one prerequisite.

## A. Provider credentials and source access

### Existing scholarly sources

| Provider | Credential | State in code | Acceptance action |
|---|---|---|---|
| OpenAlex | `OPENALEX_API_KEY`, `OPENALEX_MAILTO` | Optional key/contact supported; strict key-check workflow requires both | Add repository secrets; run provider-key-check; run app-path smoke through secure proxy |
| Crossref | `CROSSREF_MAILTO` or `OPENALEX_MAILTO` | No API key; contact e-mail supported | Add contact secret; verify polite pool and app-path smoke |
| Semantic Scholar | `SEMANTIC_SCHOLAR_API_KEY` | Optional for app; required by real-corpus benchmark; 1 request/sec pacing | Add repository secret; authenticated retrying preflight; serialize live studies |
| arXiv | none | Public Atom adapter | Live smoke and rate/response checks |
| Europe PMC | none | Public REST adapter | Live smoke and response-schema checks |

The live application transport requires `SYCO_PUBLIC_EGRESS_PROXY`. This is separate from provider credentials. It must be configured to enforce public-address-only egress and to block private, loopback, link-local, reserved and metadata destinations. The provider preflight and the app transport smoke are separate acceptance checks.

### New facets: credential decision gate

Do not collect keys for hypothetical connectors. First select each source based on official API status, terms, quotas, price, source coverage, stable identifiers, evidence access and permitted storage/reuse. Only then add a credential adapter and secret name.

Candidate source families to assess:
- Datasets: DataCite, Zenodo, repository-specific Dataverse instances and other dataset registries. Dataset download and bulk-data terms must be assessed separately from metadata search.
- Journals: DOAJ and journal/publisher registries; Crossref/OpenAlex metadata remains a fallback, not complete journal registry coverage.
- Patents/IP: USPTO Open Data Portal and EPO/WIPO or other jurisdictional registries. Confirm current API availability, key requirements, bulk-data licensing and rate limits before choosing.
- Primary sources: GovInfo, CourtListener and agency/archive-specific public APIs. FOIA vendors and archives may have account, export or licensing restrictions. Paywalled/web-only sources remain in the restricted tab and are not scraped around access controls.

## B. Acceptance-gap register

| ID | Gap | Root cause | Required implementation | Evidence required |
|---|---|---|---|---|
| G1 | No live retrieval for datasets, journals, patents/IP, primary sources | `providers.py::PROVIDERS` remains five scholarly providers | Select official connectors; add adapters through the existing secure transport/cache/retry/telemetry path; add host allowlist entries only after review | Mocked contract tests, source-specific fixtures, live smoke, provider diagnostics and terms record |
| G2 | Dataset provenance is mistaken for dataset discovery/ingestion parity | `dataset_provenance.py` validates lineage manifests but does not discover or parse datasets | Dataset registry adapter; CSV/Parquet/JSONL readers; schema/type profiling; row-level lineage; licence/access checks; safe file-size/row limits | Format fixtures, malformed/zip-bomb/resource tests, lineage round trips, source hash verification |
| G3 | Journal records are paper-shaped | Crossref/Europe PMC return article metadata, not a dedicated journal/issue/title record model | Journal/ISSN source adapter; journal, publisher, issue, article and indexing-status entities; exact ISSN/DOAJ/PubMed matching | ISSN identity tests, registry mismatch cases, publisher/issue metadata fixtures |
| G4 | Patent/IP ingestion absent | No patent source adapter or claims/drawings parser in the current registry | Patent-family and application records; jurisdiction, status, priority dates, inventors, assignees, CPC/IPC; claims and drawings with page/claim locators; visual inference kept separate from observed filing facts | Exact application/publication-number matching, family dedup, claim quote locators, jurisdiction/status snapshots |
| G5 | Primary-source ingestion absent | Generic PDF evidence extraction does not parse dockets, FOIA releases, agency records or archival exhibits | Source adapters and typed parsers for chosen docket/agency/archive formats; preserve document ID, agency/court, filing/event dates, exhibits and chain of custody | Stable locator checks, document hash, page/paragraph quotes, redaction and unavailable-record tests |
| G6 | Ranking is not facet-aware | `score_research_items` delegates to paper scorer and strict topical screening | Define per-facet relevance features and explanations; keep separate calibrated scales unless a judged cross-facet pool supports normalization; never use provider counts/citation counts as truth | Per-facet ablations, judged precision/recall/nDCG, calibration analysis and hard negative sets |
| G7 | PRI/IASR are paper-prompt adapters | Wrapper delegates to paper-oriented prompt/evidence assumptions | Facet-specific reasoning contracts: dataset coverage/version/variables; journal scope/indexing; patent claims/family/status; primary-source provenance/context; common stable IDs and exact locators | Evidence quote validation, adversarial prompt-injection fixtures, abstention tests, blinded LLM-panel review (`LLM_JUDGED`) |
| G8 | Saved Map automatic ingestion absent | Current typed import is user-entered JSON, not search-result integration | Map live normalized search results; typed node/edge kinds; preserve uncertain entity links; source/record provenance and event history | Search-to-map E2E per facet, export/import round-trip, graph edge precision review |
| G9 | Verification and licensing are paper-centric | Existing DOI/access resolver and SPDX catalogue do not establish dataset/patent/archive permissions | Separate registry existence, identifier match, source reachability, access scope, copyright/licence grant and reuse permission; no inferred licence | Source-specific positive/negative fixtures; unknown-state preservation; restricted-tab routing |
| G10 | Restricted/paywalled source path not implemented end-to-end | No separate collection and routing acceptance for accessible snippets and restricted metadata | Keep inaccessible/paywalled results out of main results; separate restricted/snippet tab with exact snippet, access route, rationale, provenance and licence caveat | No leakage into main result set; no full-text reconstruction; UI and export routing tests |
| G11 | Benchmark suite does not test five-facet parity | Current 100-topic retrieval ablation compares scholarly rankers, not facet-specific records | Build fixed, blinded, adjudicated five-facet datasets and a combined cross-facet pool | At least 100 judged cases per facet plus at least 100 combined cases; blinded LLM-panel labels (`LLM_JUDGED`), reported separately from any published annotations |
| G12 | Live credentials and secure transport not accepted together | Secret existence cannot be inferred from workflow YAML; provider key-check may bypass app's secure-egress path | Add GitHub secrets; provider-specific preflight; app transport smoke; secret-redaction audit | Passing provider key-check, live app smoke, redacted logs, recorded quota/latency/error rates |

## C. Benchmark acceptance design

Minimum labelled suite:
- Datasets: 100 cases.
- Articles: 100 cases.
- Journals: 100 cases.
- Patents/IP: 100 cases.
- Verifiable Primary Sources: 100 cases.
- Combined cross-facet retrieval/ranking: 100 cases.

Pilot total: 150 judged cases. The combined set must include cross-facet duplicates, conflicting identifiers, same-entity/different-record cases, misleading titles, missing abstracts, partial snippets, restricted/paywalled sources, negative and ambiguous examples. The five per-facet suites must not be replaced by a general paper-search suite.

For each facet and combined pool, report:
- Precision@k, recall@k against the explicitly judged pool, nDCG@k and judged coverage.
- Identifier exact-match accuracy, duplicate/family resolution accuracy and provenance/quote locator accuracy.
- Correct abstention, restricted-tab routing accuracy, licence/access-state accuracy and false verification rate.
- Map node/edge precision and graph round-trip integrity.
- Provider success/429/5xx rates, p50/p95 latency, cache hit rate and request/cost accounting.
- Baseline-versus-candidate ablations with the same frozen records and judgement pool.

Comparative model-output evaluation is conducted through independent, blinded LLM adjudication using ChatGPT, Claude and Gemini. New human-labelled or human-adjudicated acceptance cases are not required for the current programme. Existing published benchmark annotations may be retained for conventional benchmark metrics, with their original provenance and split definitions preserved. LLM judges must be blinded, must not judge their own output, and their results are labelled `LLM_JUDGED` and reported separately (see `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`); they cannot overrule objective identifier, licence, source-provenance or safety checks.

Hard rejection conditions regardless of aggregate scores:
- fabricated or mismatched identifier/citation;
- quote not present in the source locator;
- unsupported licence or access assertion;
- paywalled content routed into the main list or reconstructed from snippets;
- SSRF, credential leakage, cross-user data leakage or unbounded resource use;
- inferred patent mechanism/CPC or historical allegation presented as observed fact.

## D. Delivery sequence

1. **Credential readiness:** populate the existing repository secrets, verify OpenAlex/Crossref and Semantic Scholar separately, then verify the app's secure-egress path. Do not start a long live benchmark until these pass.
2. **Source selection:** create a source contract for each new facet with official docs, hostnames, terms, quota, cost, identifiers and permitted storage/reuse.
3. **Connectors and ingestion:** implement each source through the shared secure transport; add typed native parsers and provenance.
4. **Facet semantics:** replace paper-shaped ranker/PRI/IASR assumptions with facet-specific evidence contracts and explicit abstention.
5. **Verification/access/licensing:** implement source-specific checks and restricted-tab routing.
6. **Research Map:** wire live typed search results into saved maps and test graph persistence/export.
7. **Routine CI:** mocked fixtures, schema, security, deterministic ranking, parser and map tests; do not run large live API benchmarks on every commit.
8. **Milestone reconciliation:** run 100+ per facet and 100+ combined, blinded LLM-panel adjudication, baseline ablations and regression gates. Promote only if all hard invariants pass.

## E. Current acceptance status

- Step 7 common record envelope: implemented; structural tests added.
- Ranker adapter: implemented; cross-facet calibration and facet semantics not accepted.
- PRI/IASR adapters: implemented; native facet reasoning not accepted.
- Research Map typed JSON import/attach: implemented; automatic live-result ingestion not accepted.
- Existing scholarly providers: implemented; secret population and live app-path acceptance not established by this audit.
- New-facet provider connectors: not accepted.
- Native dataset/patent/docket ingestion: not accepted.
- Restricted/paywalled tab: not accepted.
- Five-facet benchmark and 100+ combined adjudication: not accepted.
- Deployment/production activation: not performed.

## F. Out of scope until explicitly authorized

- Do not modify the frozen `party` branch.
- Do not merge into or deploy a production environment.
- Do not enable autonomous repair.
- Do not purchase paid data/API subscriptions without explicit budget approval.
- Do not scrape around paywalls, login barriers or source terms.
