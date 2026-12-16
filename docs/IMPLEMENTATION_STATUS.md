# Implementation status

**As of:** 2026-12-16. **Baseline:** `main` at `3dc2adc3c88e7586ffdca3da18bdd825e16c6ef8`.
Item IDs match `docs/MASTER_ENGINEERING_BACKLOG.md`.

## Summary counts (backlog items)

| Status | Count |
|---|---|
| COMPLETE | 3 (SM-JSON, N-443, CI-MATRIX) |
| IMPLEMENTED_UNVERIFIED | 19 |
| PARTIAL | 5 (U-RANK, U-PRI-IASR, U-REL, A-LIC, OPS-PERF) |
| NOT_IMPLEMENTED | 4 (UI-DATASET, UI-VISUAL, E-V1V2, CI-LIVE-FACET) |
| FAILING | 1, environment only (E-ROOTUID) |
| BLOCKED_EXTERNAL | 3 (N-SQUID, N-FACET-HOSTS, B-25) |

Most IMPLEMENTED_UNVERIFIED items share the same blocker: no live request can leave through Squid.

## Pull requests and test evidence

| PR | Head SHA | New tests | Local full suite | CI |
|---|---|---|---|---|
| #166 | 4a3f7b57184c9b3ee6d88bdb8d45511eb9373584 | 54 in `tests/facets/` | 3683 passed, 33 skipped (after merging `main` with #170) | 33 checks succeeded at 4cfacf2; re-running after the merge |
| #167 | 747b180cb4258cd6424c9a0dfd3ddb2f8de0521f | 34 in `tests/datasets/` | 3609 passed, 33 skipped | 30 succeeded, 1 skipped |
| #168 | f68a873d0ceb9307e638352bd092082b83491fa8 | 13 in `tests/visual/` | 3588 passed, 33 skipped | 30 succeeded, 1 skipped |
| #169 | b46b11c5b537696b3a948d1003ffb77f74c5214b | 9 in `tests/claims/` | 3584 passed, 33 skipped | see PR |
| #171 | 338cb9d8add0b94d93cb6df9ae6db551c85eb070 | 4 + navigation + 1 browser E2E | 3687 passed, 34 skipped | see PR |
| #172 | 3af85ca920b91a259d9f1fc700d4b6a31b9ef83f | 2 in `test_verify_tailscale_egress_script.py` (21 pass) | n/a (script and docs) | see PR |

Local runs exclude `tests/test_autonomous_cycle.py`, which has 3 failures only because the container
runs as root (35 of its tests pass). Browser E2E cannot run locally (Chromium download blocked) and is
verified only in CI.

## Live and workflow evidence on `main`

| Run | Workflow | Result | What it shows |
|---|---|---|---|
| 49831803679 | Large-corpus retrieval ablation | Failed | ACL, 443 edge, OIDC and Mac reachability PASS. Every Squid request `curl_exit=7`. Egress tally: 10 PASS, 25 FAIL, 2 NOT_TESTED. |
| 49725829576 | Tailscale infrastructure smoke | Failed | The Mac did not answer ping at that time. |
| 49832022480 | Claude OAuth smoke | Failed | Weekly Claude limit reached until Fri Dec 18, 1 AM Phoenix. |
| push CI at 3dc2adc | Research workspace, security, browser E2E | Succeeded | Baseline is green. |

## Local facet search with no proxy (PR #171 branch)

Every provider reported `blocked_egress_not_configured` except PatentsView, which reported
`blocked_missing_credential`. Every facet was shown as unavailable. No records were invented.

## Not verified

- No live provider has returned data through the app's transport in this work.
- The visual similarity numbers (correct shape first, about 0.88 to 0.98 against 0.55 to 0.58 for the
  next best) come from synthetic shapes, not patent drawings.
- No benchmark metric has been computed: human gold labels do not exist yet.
