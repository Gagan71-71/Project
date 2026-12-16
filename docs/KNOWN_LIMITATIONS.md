# Known limitations

**Baseline:** `main` at `eb5927a49ca7d374876be23de5c4f826915bbad2`. The table is generated from
`docs/engineering_inventory.json`: every item that is not done, with what would remove it.

<!-- inventory:open_items:start -->
| ID | Item | Status | What removes it |
|---|---|---|---|
| F-PUBMED | PubMed adapter | DEFERRED | Not added: Europe PMC already returns MEDLINE records with PMIDs; reasons in docs/PROVIDER_RELIABILITY_AND_SCENARIOS.md. |
| F-PAT-PV | Patents: PatentsView PatentSearch API | BLOCKED_EXTERNAL | USPTO paused the PatentSearch API on 2026-03-20. |
| F-VIS-CORPUS | Approved patent drawing corpus | BLOCKED_EXTERNAL | Gagan chooses and approves a drawing source. |
| F-CLAIM-LIVE | Local Ollama claim verifier running live | BLOCKED_EXTERNAL | Ollama on the Mac with SYCO_LOCAL_VERIFIER_URL and SYCO_LOCAL_VERIFIER_MODEL. |
| U-RANK | Facet-aware ranking with explanations | PARTIAL | Calibration needs human labels (DEFERRED). |
| U-REL | Typed relationships from exact identifiers only | PARTIAL | Builder exists; adapters do not yet fetch references, trial numbers or priority claims. |
| A-LIC | Licence never inferred | PARTIAL | Per-source terms review not done. |
| S-PROXY-PROP | Proxy configuration reaches every entry point | PARTIAL | cli.py and link audit wait on draft PR #145 (another task). |
| S-PIN-CODEX | SHA-pin openai/codex-action in cloud-engineering-agent.yml | NOT_IMPLEMENTED | Privileged agent workflow; left for the owner of the autonomous workflow. |
| N-SQUID | Squid egress proxy on the Mac | BLOCKED_EXTERNAL | Gagan starts Squid on the Mac. |
| N-FACET-HOSTS | Squid allowlist for facet hosts and api.uspto.gov | BLOCKED_EXTERNAL | Gagan approves and applies the allowlist. |
| E-OLLAMA-REVIEW | Ollama review endpoint reachable from the cloud | NOT_IMPLEMENTED | Needs a gateway change on the Mac and live verification. |
| E-REPAIR-LIVE | Live autonomous repair | DEFERRED | Live acceptance plus Gagan's explicit authorisation. |
| E-WIRING | Wire the new autonomy modules into workflows | NOT_IMPLEMENTED | No workflow calls them yet. |
| E-CLAUDE-OAUTH | Claude OAuth live smoke | BLOCKED_EXTERNAL | Limit resets Fri Dec 18, 1 AM Phoenix. |
| E-ROOTUID | Three autonomous-cycle tests fail when run as root | FAILING | Environment only; pass in CI (non-root). |
| B-HUMAN | Human-labelled relevance evaluation | DEFERRED | Deferred by the directive; no labels have been generated. |
| CI-174 | Issue #174 retrieval ablation incident | BLOCKED_EXTERNAL | N-SQUID. |
| CI-LIVE-FACET | Manual live-smoke workflow for facet providers | NOT_IMPLEMENTED | Egress. |
<!-- inventory:open_items:end -->

## Lasting limits by design

- Visual similarity is never evidence of novelty, infringement or patentability.
- Patent legal status is never inferred (`unknown_not_assessed`); USPTO's application status is passed
  on as reported.
- Licences stay `unknown` unless the source states one; user statements are recorded as unverified.
- A search snippet is never sufficient primary evidence for a claim, and a model can never upgrade a
  claim part that failed a deterministic check.
- Relationships between records come only from exact identifiers or stated relations, never from
  similar titles, keywords or embeddings.
- The DNS check is not connection pinning; the Squid policy proxy is the primary egress control.
- Three autonomous-cycle tests fail when run as root, by design; CI runs as non-root.
- Browser E2E runs only in CI.
