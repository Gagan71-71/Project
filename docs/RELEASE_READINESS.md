# Release readiness

**Baseline:** `main` at `a36af4522b8158f368e19a5438d55ae48f88b486`.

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
1. Start Squid on the Mac and apply the allowlist in docs/FACET_PROVIDER_EGRESS.md, including api.uspto.gov. Unblocks: N-SQUID, N-FACET-HOSTS, CI-174, F-ART.
2. Get a USPTO Open Data Portal API key (ID.me-verified USPTO.gov account) and add the USPTO_ODP_API_KEY secret. Unblocks: F-PAT-ODP.
3. Choose and approve a patent drawing corpus. Unblocks: F-VIS-CORPUS.
4. Run Ollama on the Mac and set SYCO_LOCAL_VERIFIER_URL and SYCO_LOCAL_VERIFIER_MODEL. Unblocks: F-CLAIM-LIVE.
5. None: the Claude weekly limit resets Fri Dec 18, 1 AM Phoenix. Unblocks: E-CLAUDE-OAUTH.
6. Decide on draft PRs #125 and #110 only if the reconciliation report asks (PRs #180 to #188 merged on 2026-12-16).
<!-- inventory:human_actions:end -->
