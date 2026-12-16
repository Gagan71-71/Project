# Branch reconciliation and repo-wide QA (2026-12-16)

## What runs where after this change

| Workflow | Pull requests | Push |
|---|---|---|
| Causal Engine Autonomous QA (focused, full regression on 3 Pythons, app integration, browser E2E, static and security checks, package build, CI tests) | every pull request, any base | `main`, `feature/**`, `repair/**` |
| Research Workspace CI | into `main`, `integration/**`, `automation/**` | `main`, `integration/**`, `automation/**` |
| Security Platform CI | into `main`, `integration/**` (security paths) | `main`, `automation/**`, `integration/**` |
| Branch reconciliation | every pull request | `main` (after each merge) |
| Failure Responder | every workflow (`"**"`), as before | |

Scheduled and plain manual QA runs now test `main`. Before this change they fell back to
`feature/formidable-integrated-release-2026-12-09` (commit `b8046ee`): run 49498466218
("QA schedule main", 2026-12-15) and run 49590482625 ("QA workflow_dispatch main") both
checked out `b8046ee`, not main. The repository variable `QA_TARGET_BRANCH` is no longer read.

QA also audits every dependency declared in `pyproject.toml`, optional groups included
(sentence-transformers, faiss-cpu and pytest were not audited before). The list is built from
`pyproject.toml` at run time. The ratification branches carried a hand-kept copy
(`requirements-audit-extras.txt`) that never reached main.

Other workflows that pointed at old branches now use the default branch:
`ast-rag-lightgbm-500.yml` (was `feature/evidence-integrity-appraisal-v1-2026-12-11`) and
`cloud-engineering-agent.yml` (checked out `feature/causal-retrieval-first-slice-2026-12-08`
and opened PRs into `engineering/cloud-autonomous-build-runner`; it stays disabled unless
`ENABLE_PAID_CODEX_AGENT=true`). Dead base branches were removed from the CI trigger lists.

## Keeping new work reconciled

`.github/workflows/branch-reconciliation.yml` runs `scripts/ci/branch_reconciliation.py`:

- On every pull request it warns when the base is not `main`, and fails when the pull request
  deletes a file under `src/`, `tests/`, `.github/workflows/`, `.github/ci/`,
  `autonomous_control/` or `scripts/` (or `app.py`, `api_server.py`, `mcp_server.py`,
  `pyproject.toml`, `requirements.txt`) unless the label `feature-removal-approved` is set.
  Renames do not count as deletions.
- After every push to `main` it lists each branch that still holds changes main does not have.

Run the same report locally: `git fetch origin && python3 scripts/ci/branch_reconciliation.py audit`.

## Audit of 2026-12-16 (main at 8c3b65d)

129 branches. 63 are fully merged (0 commits ahead of main). Every open pull request
targets main. The remaining branches were checked file by file and, for older lines,
commit by commit (reverse-applying each commit's patch onto main).

- Already on main by other routes: the cached ranker model loaders, citation-neutral
  relevance and venue-free BM25 text, the evidence-chain source-disagreement split, the
  gateway evidence-grounding checks, the cloud supervisor, the Mac runner bootstrap and the
  Chromium/WebKit E2E suite.
- Deliberately not on main: the 2026-12-12 ratification line (`hotfix/ratification-2026-12-12`,
  `release/ratification-*`, `engineering/ollama-gateway-2026-12-12`).
  `autonomous_control/EXECUTION_STATE.json` records that it "was not merged or used as the
  base"; main carries a newer gateway (`autonomous_control/ollama_gateway.py`,
  `scripts/ops/bootstrap_gateway_launchagent.py`). Its release records under
  `releases/ratification-2026-12-12/` exist only on those branches.
- Test and probe branches whose only extra content is a trigger file, a deliberate failing
  test or an Actions policy probe (`feature/qa-selftest-*`, `feature/formidable-*validation*`,
  `ci/diagnose-actions-policy-2026-12-11`, `qa-probe/*`) are not meant to merge.
- `experiment/ast-rag-500-trigger` holds one document (`experiments/ast_rag_lightgbm_500/TEST_PROTOCOL.md`)
  that is not on main.
