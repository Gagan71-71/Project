# Release readiness

**Recommendation (2026-12-16): not ready for release. Ready for review and merge of PRs #166 to #172,
with Gagan's authorisation.**

## Why not release

1. No live provider has returned data through the app's transport: Squid on the Mac is down (L1) and
   the facet hosts are not allowlisted (L2).
2. No benchmark metric exists, because human gold labels have not been made (B-25).
3. Patents need a key that only Gagan can request (L3).

## What is ready

- Offline code and tests for all six research facets, claim verification, safe dataset readers,
  visual patent similarity, the Research Facets page and Saved Map import (PRs #166 to #171).
- A written, not-applied Squid change and non-gating route checks for the new hosts (PR #172).
- The full CI matrix is green on `main` and on #166, #167 and #168.

## Gate checklist

| Gate | State |
|---|---|
| Offline regression on 3.11, 3.12, 3.13 | PASS on merged code and on #166, #167, #168 |
| Security regression | PASS |
| Browser E2E (Chromium, WebKit) | PASS on `main`; new facet test first runs in CI on #171 |
| Live provider smoke | NOT_TESTED (blocked by L1, L2, L3) |
| Application path, live | NOT_TESTED |
| 25-case benchmark | NOT_TESTED (no gold labels) |
| Secrets audit | PASS: no credential values in code, fixtures, logs or docs |
| Merge or deploy authorisation | Not given; nothing has been merged or deployed |

## Next actions in order

1. Gagan reviews and, if happy, merges #166, then #171; #167, #168, #169 and #172 independently.
2. Gagan starts Squid on the Mac and approves the allowlist change in `docs/FACET_PROVIDER_EGRESS.md`.
3. Gagan requests the free PatentsView key and adds `PATENTSVIEW_API_KEY` as a GitHub secret.
4. Run the live provider smoke (acceptance plan stage 2) and the application path (stage 3).
5. Recruit two reviewers and an adjudicator for the 25-case gold labels, then run stage 4.
