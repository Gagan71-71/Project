# Release readiness

**Baseline:** `main` at `f859ddec1cd74f00074f256026993081d9c4a0ae`.

**Recommendation (2026-12-16): not ready for release. PRs #180 to #187 are ready for review; none has
been merged or deployed.**

## Why not release

1. No live provider has returned data through the app's transport: Squid on the Mac is not listening
   and the facet hosts are not allowlisted.
2. The patents facet has no working live provider: PatentsView is paused and the USPTO Open Data
   Portal needs a key.
3. The autonomous loop has not run live (Claude weekly limit; no cloud-reachable Ollama review), and
   autonomous repair stays disabled.

## Gate checklist

| Gate | State |
|---|---|
| Offline regression on 3.11, 3.12, 3.13 | PASS on `main`; each open PR runs it in CI |
| Security regression | PASS on `main`; #187 adds the negative egress suite |
| Browser E2E (Chromium, WebKit) | PASS on `main` (issue #177 fixed by #176) |
| Live provider smoke | NOT_TESTED (egress) |
| Application path, live | NOT_TESTED |
| Human-labelled evaluation | DEFERRED |
| Secrets audit | PASS: no credential values in code, fixtures, logs or docs |
| Merge or deploy authorisation | Not given; nothing has been merged or deployed |

## Human actions, in order

<!-- inventory:human_actions:start -->
1. Squid now runs and passes the Tailscale checks; add api.uspto.gov, eutils.ncbi.nlm.nih.gov and the other facet hosts in docs/FACET_PROVIDER_EGRESS.md to its allowlist. Unblocks: N-FACET-HOSTS, F-ART, F-PUBMED.
2. Get a USPTO Open Data Portal API key (ID.me-verified USPTO.gov account) and add the USPTO_ODP_API_KEY secret. Unblocks: F-PAT-ODP.
3. Choose and approve a patent drawing corpus. Unblocks: F-VIS-CORPUS.
4. Run Ollama on the Mac and set SYCO_LOCAL_VERIFIER_URL and SYCO_LOCAL_VERIFIER_MODEL. Unblocks: F-CLAIM-LIVE.
5. None: the Claude weekly limit resets Fri Dec 18, 1 AM Phoenix. Unblocks: E-CLAUDE-OAUTH.
6. None: every open pull request was merged or reconciled on 2026-12-16.
7. Run the Ollama gateway on the Mac behind Tailscale Serve and add the OLLAMA_GATEWAY_URL and OLLAMA_GATEWAY_TOKEN secrets. Unblocks: E-OLLAMA-REVIEW.
8. Before inviting testers, decide hosting (private staging), MFA, tester confidentiality terms, retention period and off-host audit storage. Unblocks: ACCESS.
9. Arrange human relevance labels and drawing-match labels for evaluation. Unblocks: B-HUMAN, F-VIS-CORPUS.
<!-- inventory:human_actions:end -->
