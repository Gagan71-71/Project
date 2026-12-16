# Known limitations

**Baseline:** `main` at `b35ffe1edf3bd3573c8eac4d01fdb480ea9020b0`. The table is generated from
`docs/engineering_inventory.json`: every item that is not done, with what would remove it.

<!-- inventory:open_items:start -->
| ID | Item | Status | What removes it |
|---|---|---|---|
| F-PAT-PV | Patents: PatentsView PatentSearch API | BLOCKED_EXTERNAL | USPTO paused the PatentSearch API on 2026-03-20. |
| F-VIS-CORPUS | Approved patent drawing corpus | BLOCKED_EXTERNAL | Gagan chooses and approves a drawing source. |
| F-CLAIM-LIVE | Local Ollama claim verifier running live | BLOCKED_EXTERNAL | Ollama on the Mac with SYCO_LOCAL_VERIFIER_URL and SYCO_LOCAL_VERIFIER_MODEL. |
| U-RANK | Facet-aware ranking with explanations | PARTIAL | Calibration needs human labels (DEFERRED). |
| N-FACET-HOSTS | Squid allowlist for facet hosts and api.uspto.gov | BLOCKED_EXTERNAL | Squid runs; the owner adds api.uspto.gov, eutils.ncbi.nlm.nih.gov and the other facet hosts to its allowlist. |
| E-OLLAMA-REVIEW | Ollama review endpoint reachable from the cloud | BLOCKED_EXTERNAL | Needs the Ollama gateway on the Mac behind Tailscale Serve and the OLLAMA_GATEWAY_URL and OLLAMA_GATEWAY_TOKEN secrets; the cloud review path is in E-JUDGE. |
| E-REPAIR-LIVE | Live autonomous repair | DEFERRED | Live acceptance plus Gagan's explicit authorisation. |
| E-CLAUDE-OAUTH | Claude OAuth live smoke | BLOCKED_EXTERNAL | Limit resets Fri Dec 18, 1 AM Phoenix. |
| E-ROOTUID | Three autonomous-cycle tests fail when run as root | FAILING | Environment only; pass in CI (non-root). |
| B-HUMAN | Human-labelled relevance evaluation | DEFERRED | Deferred by the directive; no labels have been generated. |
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
