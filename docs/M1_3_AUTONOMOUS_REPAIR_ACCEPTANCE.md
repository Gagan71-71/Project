# M1.3 — Evidence-Gated Autonomous Repair

**Status:** source implementation complete; latest contract CI pending; live Mac/Tailscale/Claude acceptance pending  
**Working branch:** `hotfix/autonomous-orchestrator-2026-12-14`  
**Safety posture:** no automatic merge or deployment

## 1. End-to-end repair path

1. The completed QA event triggers two isolated trusted workflows: the dedicated ledger writer persists one immutable normalized event on `autonomous-ledger`, while the failure responder reads the exact run/logs, classifies it and records/updates the incident. The repair diagnosis job waits for and verifies the exact ledger record before it joins Tailscale or contacts Ollama. Ledger workflow concurrency is keyed by run/attempt so distinct completions are not dropped; the ledger client retries optimistic branch-head conflicts while preserving immutable event identity.
2. Only same-repository, completed failures classified as product-code or test defects are repair candidates. Forks, timeouts, synthetic failures, infrastructure failures, dependency/configuration/security failures, unknown classifications, and repair branches do not trigger source repair.
3. The responder derives a stable SHA-256 failure fingerprint from the classification, failing test IDs and normalized error signature. It requires exact failing test IDs and verifies repair history before dispatch.
4. The repair workflow re-fetches the exact run and verifies repository, branch, full source SHA and workflow allowlist. It joins the tailnet using GitHub OIDC and calls the authenticated Mac Ollama gateway over HTTPS.
5. Ollama triage and RCA must both succeed, cite supplied evidence IDs, use the fixed model names and report their model digests. The deterministic candidate policy only nominates an item for independent review; Ollama cannot authorize a repair.
6. Claude Code uses `CLAUDE_CODE_OAUTH_TOKEN` from the eligible Claude subscription. No Anthropic API key is required. During credentialed Claude steps, shell execution and test/build commands are not allowed.
7. A second, separate Claude session reviews the exact patch with read/write tools only. It must approve at high confidence and low risk, cite evidence, and cover the exact changed-file set.
8. A trusted deterministic validator checks the review schema, event/source identity, patch digest, evidence IDs, path allowlist and pinned controller/evidence hashes.
9. Before publishing, the original failing test IDs must reproduce on the exact source SHA. The candidate patch must then pass focused tests, full regression, dependency audit, package build, test-inventory preservation, no-new-skip/xfail, no-assertion-removal and diff checks.
10. A final deterministic publication gate binds all results to the exact event, source SHA and patch SHA. Only then can a separate credential-free job apply the patch and open a draft PR. QA is dispatched on the repair branch.
11. If verification fails, the patch is never published. If PR publication fails after branch creation, a cleanup job deletes only the exact orphaned repair branch when no PR exists. A branch with an existing PR is retained.
12. A passing repair PR is not merged or deployed automatically.

## 2. Bounded autonomy

- At most one repair attempt per source commit.
- At most two attempts per stable failure fingerprint.
- Maximum three repair workflow attempts per day.
- One active repair workflow per source branch; queued runs serialize.
- If repair-history lookup is unavailable or truncated, the system fails closed.
- No repair-of-repair loop.
- Only `src/**`, `tests/**`, and the three existing root entrypoints `app.py`, `api_server.py`, and `mcp_server.py` are eligible patch paths.
- Critical-severity, security, scientific-acceptance, dependency, configuration and infrastructure cases are escalated rather than autonomously patched.

## 3. Credential and network boundaries

- Ollama remains on loopback at `127.0.0.1:11434`.
- The gateway binds only to `127.0.0.1:8766`; Tailscale Serve is the HTTPS tailnet edge.
- GitHub-hosted ephemeral jobs join Tailscale with OIDC and the narrow `tag:ci` identity.
- The gateway requires a high-entropy bearer token. Raw Ollama is never exposed to the tailnet.
- The GitHub workflow requires `TAILSCALE_OIDC_CLIENT_ID`, `TAILSCALE_OIDC_AUDIENCE`, `OLLAMA_GATEWAY_TOKEN`, and `vars.OLLAMA_GATEWAY_URL`.
- The Claude repair workflow requires `CLAUDE_CODE_OAUTH_TOKEN` and `vars.ENABLE_CLAUDE_REPAIR=true`; the variable remains disabled until acceptance is complete.
- No API key, public model endpoint, self-hosted runner, Mac firewall change, DNS change, proxy change or route change is part of this design.

## 4. Contract validation completed

- Latest repair-controller contract CI run: [49356421265](https://github.com/Gagan71-71/Project/actions/runs/49356421265)
- Python 3.11, 3.12 and 3.13 jobs all succeeded.
- 155 tests passed in each Python version.
- `compileall` passed.
- Ruby YAML parsing of the repair workflow passed.
- Tests cover gateway evidence-digest binding, model identity/digest requirements, evidence-grounded candidate policy, independent review schema, exact patch/source binding, attempt/concurrency limits, failure fingerprint stability, history lookup fail-closed behavior, workflow permissions and credential isolation.

The CI-validated code/test revision is `493917d3f11b75edabbf5dc265caf850f78e11f3`; the following documentation-only commit does not change executable code or tests.

## 5. Live acceptance still required

| Gate | Required evidence | Current status |
|---|---|---|
| Mac host | corrected model digests, Ollama health and loopback bind | preflight confirms loopback; digest query in old script failed |
| Tailscale Serve | HTTPS Serve status and MagicDNS health check | not configured |
| Tailnet ACL | only `tag:ci` can reach the Mac gateway HTTPS port | not verified/configured |
| GitHub OIDC | trust restricted to this repo, branch and workflow | not verified/configured |
| Gateway | authenticated health, valid token rejection, both model calls | not run |
| Claude subscription OAuth | `CLAUDE_CODE_OAUTH_TOKEN` accepted by the pinned action without API key | not run |
| End-to-end triage | actual failed run, evidence IDs and model digests in report | not run |
| End-to-end repair | reproducible defect, independent review, focused/full tests and draft PR | not run |
| Rollback | failed test and failed publication simulations leave no repair branch | contract logic added; live simulation pending |

## 6. Activation rule

Keep `ENABLE_CLAUDE_REPAIR` unset/false and the workflow manual until every live acceptance gate above passes. Do not enable automatic dispatch merely because contract CI is green. Once live acceptance is complete, automatic failure-response dispatch can be enabled while merge and deployment remain human-approved.


## 7. Post-publication QA and rollback behavior

The failure responder now reconciles a repair draft PR when its follow-up QA workflow completes:

- A successful QA run adds `repair-validation-passed` and records that the PR remains a draft for human review.
- A first failure classified as transient infrastructure adds `repair-validation-pending-retry` and allows only the existing single failed-job retry.
- A terminal failure (including a failed retry) adds `repair-validation-failed`, closes the draft PR, and attempts to delete the exact managed `repair/claude-<sha>-run-<id>` branch.
- Branch deletion is attempted only after GitHub confirms the PR is closed. If closure cannot be confirmed, the branch is retained.
- A repair branch is never eligible for another repair dispatch. There is no repair-of-repair loop.

Contract tests exercise the pass, transient-retry, terminal-failure cleanup and close-failure fail-closed paths.

Latest complete contract CI: [49360344036](https://github.com/Gagan71-71/Project/actions/runs/49360344036), 169 tests passed on each of Python 3.11, 3.12 and 3.13. Workflow lint: [49360344028](https://github.com/Gagan71-71/Project/actions/runs/49360344028), passed.

## 8. Mac gateway installer

A consolidated Mac installer is prepared at `Install_Mac_Ollama_Gateway.command`. It fetches the approved hotfix branch, installs the gateway as a loopback-only LaunchAgent, checks both required model digests (accepting the optional `sha256:` prefix), configures Tailscale Serve only after explicit confirmation, verifies tailnet HTTPS health, tests unauthenticated rejection and runs a synthetic authenticated triage/RCA request. It copies the gateway token to the clipboard without printing or placing it in the report.

The installer itself passed Bash syntax validation after adding failure-report capture and optional sha256-prefixed model digest support. It has **not** been run on the Mac; therefore no gateway, LaunchAgent, Serve configuration, GitHub secret or ACL change is claimed as complete.


The final publication controller also independently enforces one attempt per full source commit (not just per failed-run ID). The failure-publication cleanup job now closes an unverified PR and deletes its exact branch after publication or QA-dispatch failure; if multiple PRs exist or a human has merged it, cleanup refuses destructive action. The dependency audit now scans the complete installed project environment (`pip-audit --strict`), not only `requirements.txt`.
