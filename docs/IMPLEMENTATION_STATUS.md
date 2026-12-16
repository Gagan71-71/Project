# Implementation status

**As of:** 2026-12-16. **Baseline:** `main` at `b35ffe1edf3bd3573c8eac4d01fdb480ea9020b0`.
Item IDs and counts come from `docs/engineering_inventory.json`.

## Summary counts

<!-- inventory:counts:start -->
| Status | Count | Items |
|---|---|---|
| COMPLETE | 8 | SM-JSON, S-PIN-CODEX, N-443, N-SQUID, CI-177, CI-174, CI-MATRIX, B-EXPERT |
| IMPLEMENTED_UNVERIFIED | 39 | F-ART, F-HEALTH, F-PUBMED, F-DS, F-DS-READ, UI-DATASET, F-JNL, F-PAT-ODP, UI-VISUAL, F-PRIM, F-CLAIM, U-SCHEMA, U-DEDUP, U-PRI-IASR, U-REL, SM-IMPORT, A-TRANSPORT, A-CRED, A-LIC, A-RESTRICT, S-NEG, S-PROXY-PROP, S-ARCHIVE, S-DEPS, E-PIPE, E-QUEUE, E-TASKSPEC, E-LEDGER, E-RCA, E-JUDGE, E-NOTIFY, E-REPAIR-SIM, E-WIRING, B-SCENARIO, UI-FACETS, CI-LIVE-FACET, OPS-PERF, DOC-FRESH, ACCESS |
| PARTIAL | 1 | U-RANK |
| NOT_IMPLEMENTED | 0 |  |
| FAILING | 1 | E-ROOTUID |
| BLOCKED_EXTERNAL | 6 | F-PAT-PV, F-VIS-CORPUS, F-CLAIM-LIVE, N-FACET-HOSTS, E-OLLAMA-REVIEW, E-CLAUDE-OAUTH |
| DEFERRED | 2 | E-REPAIR-LIVE, B-HUMAN |
| Total | 57 | |
<!-- inventory:counts:end -->

Most IMPLEMENTED_UNVERIFIED items share one blocker: no live request can leave through Squid yet.

## Test evidence for the open pull requests

Each branch was run on its own with the full suite (`pytest -q`) on Python 3.11 in a Linux container.
The 3 root-UID failures in `tests/test_autonomous_cycle.py` appear on every branch and on `main` here,
because the container runs as root; they pass in CI.

| PR | Branch | New tests | Full suite on the branch |
|---|---|---|---|
| #180 | feature/provider-reliability-health | 84 in `tests/providers/` | 3832 passed |
| #181 | feature/dataset-upload-panel | 68 + 2 AppTests in `tests/datasets/` | 3816 passed |
| #182 | feature/uspto-odp-patents | `tests/facets/test_uspto_odp.py` | 3774 passed |
| #183 | feature/visual-patent-workflow | 81 in `tests/visual/` | 3829 passed |
| #184 | feature/facet-pri-iasr | 49 in `tests/reasoning/` | 3797 passed |
| #185 | feature/claim-checks-local-verifier | 82 in `tests/claims/` | 3830 passed |
| #186 | feature/autonomy-gap-closure | 136 in `tests/autonomous_control/` | 3884 passed |
| #187 | security/egress-hardening-suite | `tests/security/` 239 passed, 4 xfailed | 3987 passed, 4 xfailed |
| all eight merged | local integration only | | 4513 passed, 4 xfailed |

Baseline `main` at `eb5927a` in the same container: 3748 passed, 3 failed (root UID). CI on `main`:
35 check runs succeeded, 54 skipped, none failed. Browser E2E runs only in CI (Chromium download is
blocked in the container).

## Live and workflow evidence

| Run | Workflow | Result | What it shows |
|---|---|---|---|
| 49831803679 | Large-corpus retrieval ablation | Failed | ACL, 443 edge, OIDC and Mac reachability PASS; every Squid request `curl_exit=7` (issue #174). |
| 49832022480 | Claude OAuth smoke | Failed | Weekly Claude limit reached until Fri Dec 18, 1 AM Phoenix. |
| QA on d657095 | Causal Engine Autonomous QA | Succeeded | Issue #177 was fixed by PR #176. |

## Not verified

- No live provider has returned data through the app's transport.
- The provider scenario runner has run only `--offline`, on synthetic fixtures labelled as synthetic.
- No real patent drawing corpus exists; visual results come from synthetic drawings.
- No Ollama model has verified a claim; no Ollama review endpoint is reachable from the cloud.
- The new autonomy modules are not called by any workflow yet.
- No human-labelled metric exists; that work is DEFERRED.
