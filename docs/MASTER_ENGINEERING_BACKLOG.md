# Master engineering backlog

**Repository:** `Gagan71-71/Project` (Formidable)
**Baseline:** `main` at `a36af4522b8158f368e19a5438d55ae48f88b486` (PR #178), 2026-12-16
**Source of truth:** `docs/engineering_inventory.json`. The tables below are generated from it by
`python scripts/ci/check_engineering_docs.py --write`; CI fails if they drift. Edit the inventory, not
the tables.
**Directive:** the master execution directive of 2026-12-16 (complete all engineering and workflow
automation).

## How to read this file

| Label | Meaning |
|---|---|
| COMPLETE | Merged to `main`, tested, and accepted against live or human-labelled evidence where the item needs it. |
| IMPLEMENTED_UNVERIFIED | Code and offline tests exist (on `main` or in an open PR) but live acceptance has not run. |
| PARTIAL | Some of the item exists; the rest is listed. |
| NOT_IMPLEMENTED | Nothing usable exists yet. |
| FAILING | Exists but a test or workflow run fails. |
| BLOCKED_EXTERNAL | Cannot progress without an outside action (a key, a running service, an approval). |
| DEFERRED | Deliberately postponed. |

`Where` says whether the code is on `main` or only in an open pull request. Nothing in an open PR is
COMPLETE. Human-labelled evaluation is DEFERRED by the directive and blocks nothing else.

## Dependency order

```
Merged on main: secure transport, facet adapters, readers, Facets page, Saved Map import (#166 to #173, #176, #178)
 ├─ #180 provider reliability ─┐
 ├─ #181 dataset upload panel  │
 ├─ #182 USPTO ODP patents     ├─ independent of each other; #187 security tests accept #180 and #185 in any merge order
 ├─ #183 visual patent search  │
 ├─ #184 PRI/IASR contracts    │
 ├─ #185 claim checks          │
 ├─ #186 autonomy gap closure  │
 └─ #187 security hardening ───┘
Live acceptance: Squid on the Mac + allowlist → live provider smoke → USPTO ODP key → Ollama verifier
Autonomous repair: stays disabled until live acceptance and Gagan's explicit authorisation
```

## Backlog

<!-- inventory:items:start -->
### Research facets

| ID | Item | Status | Where | PRs | Evidence | Blocker |
|---|---|---|---|---|---|---|
| F-ART | Articles: OpenAlex, Crossref, Semantic Scholar, arXiv, Europe PMC | IMPLEMENTED_UNVERIFIED | main | #180 | Adapters on main; PR #180 adds pagination, Retry-After, shape validation and identifier preservation (84 tests). | Squid on the Mac (N-SQUID). |
| F-HEALTH | Provider health report and honest status groups | IMPLEMENTED_UNVERIFIED | main | #180 | provider_health.py and the provider-health CLI; blocked or broken providers never shown as empty success. | No live numbers until egress works. |
| F-PUBMED | PubMed adapter | DEFERRED | main | #180 | Not added: Europe PMC already returns MEDLINE records with PMIDs; reasons in docs/PROVIDER_RELIABILITY_AND_SCENARIOS.md. |  |
| F-DS | Datasets: DataCite and Zenodo metadata search | IMPLEMENTED_UNVERIFIED | main | #166 | facets/datasets.py with offline tests. | Egress (N-SQUID, N-FACET-HOSTS). |
| F-DS-READ | Safe dataset file readers | IMPLEMENTED_UNVERIFIED | main | #167 | dataset_readers.py, 34 tests. |  |
| UI-DATASET | Dataset upload panel with profile, provenance and Saved Map link | IMPLEMENTED_UNVERIFIED | main | #181 | dataset_upload.py and ui_panels/dataset_panel.py; 68 tests plus 2 AppTests. |  |
| F-JNL | Journals: DOAJ, Crossref journals, OpenAlex sources | IMPLEMENTED_UNVERIFIED | main | #166 | facets/journals.py with offline tests. | Egress. |
| F-PAT-PV | Patents: PatentsView PatentSearch API | BLOCKED_EXTERNAL | main | #166 | Adapter reports provider_paused. | USPTO paused the PatentSearch API on 2026-03-20. |
| F-PAT-ODP | Patents: USPTO Open Data Portal provider | IMPLEMENTED_UNVERIFIED | main | #182 | facets/uspto_odp.py; grant vs application rules; legal status never assessed. | USPTO_ODP_API_KEY secret (ID.me-verified USPTO account) and api.uspto.gov on the Squid allowlist. |
| UI-VISUAL | Visual patent search: safe upload, versioned index, UI panel | IMPLEMENTED_UNVERIFIED | main | #183 | visual_upload.py, visual_preprocess.py, visual_index.py, build_drawing_index.py; 81 new tests. |  |
| F-VIS-CORPUS | Approved patent drawing corpus | BLOCKED_EXTERNAL | none |  | Only synthetic drawings are committed. | Gagan chooses and approves a drawing source. |
| F-PRIM | Primary sources: Federal Register, ClinicalTrials.gov, CourtListener | IMPLEMENTED_UNVERIFIED | main | #166 | facets/primary_sources.py with offline tests. | Egress. |
| F-CLAIM | Claim verification with deterministic atomic checks | IMPLEMENTED_UNVERIFIED | main | #185 | claim_checks.py and verify_claim_checked; 82 new tests incl. prompt injection. |  |
| F-CLAIM-LIVE | Local Ollama claim verifier running live | BLOCKED_EXTERNAL | main | #185 | local_claim_verifier.py talks to loopback only. | Ollama on the Mac with SYCO_LOCAL_VERIFIER_URL and SYCO_LOCAL_VERIFIER_MODEL. |

### Unified model

| ID | Item | Status | Where | PRs | Evidence | Blocker |
|---|---|---|---|---|---|---|
| U-SCHEMA | Unified record with facet extension, identifiers, provenance | IMPLEMENTED_UNVERIFIED | main | #166 | unified_research_item.py and facets/schema.py. |  |
| U-DEDUP | Identifier-only de-duplication | IMPLEMENTED_UNVERIFIED | main | #166 | facets/search.py::deduplicate. |  |
| U-RANK | Facet-aware ranking with explanations | PARTIAL | main | #166 | facets/ranking.py; heuristic scores. | Calibration needs human labels (DEFERRED). |
| U-PRI-IASR | Per-facet PRI contracts and IASR relationships | IMPLEMENTED_UNVERIFIED | main | #184 | facet_reasoning.py; model output scoped after the call; 49 tests. Closes gap G7. |  |
| U-REL | Typed relationships from exact identifiers only | PARTIAL | main | #184 | Builder exists; adapters do not yet fetch references, trial numbers or priority claims. |  |

### Saved Map

| ID | Item | Status | Where | PRs | Evidence | Blocker |
|---|---|---|---|---|---|---|
| SM-IMPORT | Opt-in import of facet results into a Saved Map | IMPLEMENTED_UNVERIFIED | main | #171 | facets/saved_map.py with AppTest. |  |
| SM-JSON | Manual JSON map import | COMPLETE | main |  | research_map package and tests. |  |

### Access and security

| ID | Item | Status | Where | PRs | Evidence | Blocker |
|---|---|---|---|---|---|---|
| A-TRANSPORT | Secure provider transport | IMPLEMENTED_UNVERIFIED | main | #187 | providers._request with offline security tests; PR #187 adds the negative suite. | Live path through Squid has never succeeded. |
| A-CRED | Credentials from the environment only, never in URLs | IMPLEMENTED_UNVERIFIED | main | #182, #187 | _CREDENTIAL_PROFILES; key-redaction tests. |  |
| A-LIC | Licence never inferred | PARTIAL | main |  | Facet and dataset records keep licence unknown unless stated. | Per-source terms review not done. |
| A-RESTRICT | Restricted records kept apart | IMPLEMENTED_UNVERIFIED | main | #171 | Separate expander on the Research Facets page. |  |
| S-NEG | Egress negative suite and NAT64, multicast and redaction fixes | IMPLEMENTED_UNVERIFIED | main | #187 | tests/security: 239 passed, 4 xfailed; 13 fail with the fixes reverted. |  |
| S-PROXY-PROP | Proxy configuration reaches every entry point | PARTIAL | pr | #187, #145 | app.py and project monitor already load .env; #187 adds api_server.py and mcp_server.py. | cli.py and link audit wait on draft PR #145 (another task). |
| S-ARCHIVE | Safe archive and untrusted-text utilities | IMPLEMENTED_UNVERIFIED | main | #187 | safe_archive.py and untrusted_text.py with tests; not yet adopted by callers. |  |
| S-DEPS | Dependency and action-pin integrity check | IMPLEMENTED_UNVERIFIED | main | #187 | scripts/ci/check_dependency_integrity.py: 0 dangerous, 1 warning. |  |
| S-PIN-CODEX | SHA-pin openai/codex-action in cloud-engineering-agent.yml | NOT_IMPLEMENTED | none |  | Flagged by the integrity check. | Privileged agent workflow; left for the owner of the autonomous workflow. |

### Network

| ID | Item | Status | Where | PRs | Evidence | Blocker |
|---|---|---|---|---|---|---|
| N-443 | Port 443 gateway attribution and ACL check | COMPLETE | main | #157 | Run 49831803679: ACL, 443 edge, OIDC and Mac reachability PASS. |  |
| N-SQUID | Squid egress proxy on the Mac | BLOCKED_EXTERNAL | none |  | Run 49831803679: every Squid request curl_exit=7; issue #174. | Gagan starts Squid on the Mac. |
| N-FACET-HOSTS | Squid allowlist for facet hosts and api.uspto.gov | BLOCKED_EXTERNAL | main | #172, #182 | Written change in docs/FACET_PROVIDER_EGRESS.md; not applied. | Gagan approves and applies the allowlist. |

### Autonomous system

| ID | Item | Status | Where | PRs | Evidence | Blocker |
|---|---|---|---|---|---|---|
| E-PIPE | Prompt intake, pipeline, repair policy, notifications | IMPLEMENTED_UNVERIFIED | main | #146 | autonomous_control on main. | Live cycle needs Claude OAuth (E-CLAUDE-OAUTH). |
| E-QUEUE | Queue priority, dependencies, branch isolation, timeout, resume, execution ledger | IMPLEMENTED_UNVERIFIED | main | #186 | cloud_supervisor.py additions with tests. |  |
| E-TASKSPEC | Validated engineering task specification | IMPLEMENTED_UNVERIFIED | main | #186 | task_spec.py and schema. |  |
| E-LEDGER | Hash-verified, replay-protected event ledger | IMPLEMENTED_UNVERIFIED | main | #186 | event_ledger.py. | Needs a durable CI location (state branch). |
| E-RCA | Separate triage and RCA contracts with evidence-backed claims | IMPLEMENTED_UNVERIFIED | main | #186 | rca_contract.py plus schemas. |  |
| E-JUDGE | Review: Claude, then Ollama, then review_unavailable | IMPLEMENTED_UNVERIFIED | main | #186 | review_judge.py; review_unavailable never counts as a pass. |  |
| E-OLLAMA-REVIEW | Ollama review endpoint reachable from the cloud | NOT_IMPLEMENTED | none |  | The Mac gateway serves only /v1/triage. | Needs a gateway change on the Mac and live verification. |
| E-NOTIFY | Durable notification outbox, three kinds only | IMPLEMENTED_UNVERIFIED | main | #186 | notification_outbox.py; delivery recorded only on a confirmed receipt. |  |
| E-REPAIR-SIM | Repair controller with limits and rollbacks (simulation only) | IMPLEMENTED_UNVERIFIED | main | #186 | repair_controller.py refuses any mode but simulation. |  |
| E-REPAIR-LIVE | Live autonomous repair | DEFERRED | none |  | ENABLE_CLAUDE_REPAIR stays off. | Live acceptance plus Gagan's explicit authorisation. |
| E-WIRING | Wire the new autonomy modules into workflows | NOT_IMPLEMENTED | none |  | No workflow calls them yet. |  |
| E-CLAUDE-OAUTH | Claude OAuth live smoke | BLOCKED_EXTERNAL | main |  | Run 49832022480: weekly limit reached. | Limit resets Fri Dec 18, 1 AM Phoenix. |
| E-ROOTUID | Three autonomous-cycle tests fail when run as root | FAILING | main |  | Environment only; pass in CI (non-root). |  |

### Benchmark

| ID | Item | Status | Where | PRs | Evidence | Blocker |
|---|---|---|---|---|---|---|
| B-SCENARIO | Provider scenario runner over the five frozen cohorts | IMPLEMENTED_UNVERIFIED | main | #180 | --offline replays labelled synthetic fixtures; --live records blocked states. | Live run needs egress. |
| B-HUMAN | Human-labelled relevance evaluation | DEFERRED | none |  | Deferred by the directive; no labels have been generated. |  |

### UI and CI

| ID | Item | Status | Where | PRs | Evidence | Blocker |
|---|---|---|---|---|---|---|
| UI-FACETS | Research Facets page with provider status table | IMPLEMENTED_UNVERIFIED | main | #171 | Browser E2E passes in CI. | Live results need egress. |
| CI-177 | Issue #177 browser E2E incident | COMPLETE | main | #176 | Fixed by PR #176; QA run on d657095 passed. Issue still open. |  |
| CI-174 | Issue #174 retrieval ablation incident | BLOCKED_EXTERNAL | none |  | Cause is Squid not listening on the Mac. | N-SQUID. |
| CI-MATRIX | Python 3.11 to 3.13, security, AppTest, browser E2E, package build | COMPLETE | main |  | All checks succeed on main at eb5927a. |  |
| CI-LIVE-FACET | Manual live-smoke workflow for facet providers | NOT_IMPLEMENTED | none |  | Scenario runner --live is the building block. | Egress. |

### Operations

| ID | Item | Status | Where | PRs | Evidence | Blocker |
|---|---|---|---|---|---|---|
| OPS-PERF | Latency, cache hit rate and error-rate report | IMPLEMENTED_UNVERIFIED | main | #180 | scripts/ops/ops_report.py from request events. | No live numbers until egress works. |

### Docs

| ID | Item | Status | Where | PRs | Evidence | Blocker |
|---|---|---|---|---|---|---|
| DOC-FRESH | Single engineering inventory with a freshness check | IMPLEMENTED_UNVERIFIED | main | #188 | This inventory, scripts/ci/check_engineering_docs.py and its tests. |  |
<!-- inventory:items:end -->

## Pull requests

<!-- inventory:pull_requests:start -->
| PR | Branch | State | Owner | Purpose |
|---|---|---|---|---|
| #180 | `feature/provider-reliability-health` | merged | this work | Provider reliability, health report, scenario runner, ops report |
| #181 | `feature/dataset-upload-panel` | merged | this work | Dataset upload panel |
| #182 | `feature/uspto-odp-patents` | merged | this work | USPTO Open Data Portal patents provider |
| #183 | `feature/visual-patent-workflow` | merged | this work | Visual patent search workflow |
| #184 | `feature/facet-pri-iasr` | merged | this work | Per-facet PRI and IASR |
| #185 | `feature/claim-checks-local-verifier` | merged | this work | Atomic claim checks and loopback Ollama verifier |
| #186 | `feature/autonomy-gap-closure` | merged | this work | Autonomous control gap closure (simulation-only repair) |
| #187 | `security/egress-hardening-suite` | merged | this work | Egress negative suite and hardening |
| #188 | `docs/engineering-inventory-freshness` | merged | this work | Engineering inventory, generated status docs and freshness check |
| #179 | `feature/expert-labelled-validation` | open | another task | Expert-labelled validation |
| #145 | `fix/secure-egress-proxy-propagation` | draft | another task | Proxy propagation to cli and link audit |
| #125 | `research/rag-ast-real-eval-2026-12-15` | draft | earlier work | RAG-AST experiments |
| #110 | `codex/shared-agent-workflow-20261214` | draft | earlier work | Codex shared agent workflow |
| #178 | `fix/egress-route-warning-wording` | merged | earlier work | Egress route warning wording |
| #176 | `fix/patentsview-paused` | merged | earlier work | Browser E2E fix for issue #177 |
<!-- inventory:pull_requests:end -->

**Shared files across the open PRs.** `app.py` gets small hooks from #181 (end of the Research Facets
block), #183 (before the facet result rendering) and #185 (Evidence Lab). `providers.py` is changed by
#180 and additively by #182. `ui_panels/__init__.py` is an identical empty file in #181 and #183. All
eight branches merged together on top of `eb5927a` pass the full suite (4513 passed, 4 xfailed; only the
3 root-UID tests fail, as on `main` in this container).
