# Autonomous Orchestration — Step-by-Step Setup Guide

**Architecture PR:** [#92](https://github.com/Gagan71-71/Project/pull/92)  
**Ratification hotfix:** [hotfix/ratification-2026-12-12](https://github.com/Gagan71-71/Project/tree/hotfix/ratification-2026-12-12)

## Target architecture

- GitHub-hosted ephemeral runners perform checkout, build, test, regression, security and browser validation.
- A trusted workflow on the default branch receives completed-workflow events, validates them, and records durable incident state.
- The controller joins the tailnet with GitHub OIDC and calls a narrow authenticated gateway on the Mac.
- The gateway forwards approved structured requests to Ollama on loopback at `127.0.0.1:11434`.
- Model output is a diagnosis or patch proposal only. Reproducible repairs run in disposable cloud jobs, pass focused and full gates, and are published as reviewable PRs.
- Approved exact feature SHAs are integrated into a dedicated `hotfix/<release-id>` branch; only a frozen, fully validated candidate can be proposed to `main`.

**Do not run arbitrary PR code on a persistent self-hosted Mac runner.** Initially the Mac is an inference/network service only; untrusted build/test jobs remain on ephemeral GitHub-hosted runners.

## Existing components to reuse

- [Failure responder](https://github.com/Gagan71-71/Project/blob/main/.github/workflows/causal-engine-failure-responder.yml) already listens to `workflow_run` for Causal Engine Autonomous QA. Extend it rather than creating a duplicate incident consumer.
- [Failure debugger](https://github.com/Gagan71-71/Project/blob/main/.github/ci/failure_debugger.py) provides classification and incident deduplication.
- [Claude repair workflow](https://github.com/Gagan71-71/Project/blob/main/.github/workflows/causal-engine-repair-agent.yml) is disabled by default and requires a Claude credential. Keep it disabled under the current zero-additional-API budget.
- [Mac runner smoke test](https://github.com/Gagan71-71/Project/blob/main/.github/workflows/mac-runner-smoke.yml) is diagnostic only, not permission to run untrusted PR code on the Mac.
- [Event contract](https://github.com/Gagan71-71/Project/blob/engineering/autonomy-control-plane-m0-m1-2026-12-12/autonomous_control/event_contract.py) and [JSON Schema](https://github.com/Gagan71-71/Project/blob/engineering/autonomy-control-plane-m0-m1-2026-12-12/autonomous_control/schemas/workflow_run_event.schema.json) define the normalized event boundary.

## Step 1 — inventory the Mac

On the Mac that hosts Ollama, Tailscale and Squid:

```bash
git clone https://github.com/Gagan71-71/Project.git
cd Project
git fetch origin
git checkout hotfix/ratification-2026-12-12
bash scripts/ops/inventory_mac_host.sh
```

The script reports macOS version, architecture, RAM, disk, Ollama version/model names/listener, Tailscale status and Squid binary presence. It does not read environment variables, tokens, passwords or proxy configuration. Review hostnames and tailnet IPs before sharing the output.

Do not select/download a model until RAM, free disk and existing model inventory are known.

## Step 2 — install and bind Ollama locally

Official links: [Ollama macOS install](https://ollama.com/download/mac) · [Ollama API](https://docs.ollama.com/api)

1. Install/update Ollama.
2. Keep the service bound to loopback only: `127.0.0.1:11434`. Never bind raw Ollama to `0.0.0.0`, LAN or tailnet interfaces.
3. Verify:

```bash
ollama --version
ollama list
curl --fail http://127.0.0.1:11434/api/tags
lsof -nP -iTCP:11434 -sTCP:LISTEN
```

4. Confirm the listener is loopback-only. Stop if it is not.
5. After inventory, select one model, record its exact digest, set context/token/time limits, and measure single-request RAM and throughput before enabling concurrency.

## Step 3 — establish the private Tailscale path

Official links: [Tailscale macOS](https://tailscale.com/kb/1016/install-mac) · [ACLs/grants](https://tailscale.com/kb/1018/acls) · [GitHub Actions OIDC](https://tailscale.com/kb/1276/tailscale-github-action)

1. Confirm the Mac is online in the intended tailnet.
2. Create narrow tags for the ephemeral GitHub orchestrator and the Mac inference gateway.
3. Configure GitHub OIDC as an identity provider in the Tailscale admin console. Prefer short-lived OIDC identity to a reusable static auth key.
4. Permit only the orchestrator identity to reach one HTTPS gateway port on the Mac. Do not grant general SSH, file sharing or LAN access.
5. Keep Ollama on loopback. Put an authenticated gateway in front of it; validate bearer token, model allowlist, request size, timeout and strict input/output schema.
6. Expose only that gateway to the tailnet using Tailscale Serve for the installed version. Never expose the raw Ollama API.
7. Test authorized access and negative cases: untagged tailnet device, public client and unauthorized workflow must fail.

Never paste auth keys, OIDC secrets, bearer tokens or private ACL data into chat or repository files.

**Observed network evidence:** [Tailscale/Squid smoke run #49043870272](https://github.com/Gagan71-71/Project/actions/runs/49043870272) passed 31 checks with 3 not tested. The OIDC preflight passed, the Mac peer was reachable via DERP, the runner had the expected tailnet tag, TCP 3128 was reachable, and the allow/deny destination probes passed. The public open-proxy exposure check was not tested from an external network vantage. A later [real-corpus run #49043870172](https://github.com/Gagan71-71/Project/actions/runs/49043870172) passed OIDC preflight but failed because the Mac at `100.115.174.34` did not answer the Tailscale ping. That points to intermittent host reachability, not an OIDC subject/audience failure. The same run emitted an error annotation that `SEMANTIC_SCHOLAR_API_KEY` is required.

The current Tailscale trust subject is scoped to the PR #85 source branch. It does not authorize the new hotfix branch. Add a separate narrowly scoped trust credential for the hotfix branch before running the egress workflow there; do not broaden the trust subject to all branches.

## Step 4 — enforce Squid egress

Official link: [Squid documentation](https://www.squid-cache.org/Doc/).

1. Identify the approved proxy listener and URL.
2. Allowlist only required GitHub endpoints and approved scholarly providers. The local Ollama inference path should not require unrestricted internet egress.
3. Deny loopback, private, link-local, IPv6-local, cloud metadata and proxy self-routing destinations.
4. Deny direct-network fallback. If proxy access fails, the worker must fail closed.
5. Test DNS rebinding, redirects to private IPs, alternate IP encodings, proxy self-routing and blocked domains.
6. Record policy version and test evidence, never credentials.

## Step 5 — configure GitHub Actions identity and secrets

Direct settings:
- [Actions secrets and variables](https://github.com/Gagan71-71/Project/settings/secrets/actions)
- [Actions general settings](https://github.com/Gagan71-71/Project/settings/actions)
- [Branch protection](https://github.com/Gagan71-71/Project/settings/branches)
- [Actions runs](https://github.com/Gagan71-71/Project/actions)

After the OIDC provider and gateway exist, configure only the required values. Proposed interface names (align them with the final workflow before entry):

| Name | Kind | Purpose |
|---|---|---|
| `TAILSCALE_OIDC_CLIENT_ID` | Secret | OIDC client identity |
| `TAILSCALE_OIDC_AUDIENCE` | Variable/secret | Exact expected audience |
| `OLLAMA_GATEWAY_URL` | Variable | Tailnet HTTPS gateway |
| `OLLAMA_GATEWAY_TOKEN` | Secret | Gateway authentication |
| `SYCO_PUBLIC_EGRESS_PROXY` | Secret | Existing approved Squid proxy URL; protect embedded credentials |
| `SEMANTIC_SCHOLAR_API_KEY` | Secret, required for real-corpus benchmark | Live scholarly-provider quota |

These are proposed names, not confirmation that the current workflows already consume them. Never put secrets in state JSON, logs, issue comments, artifacts or reports. Keep default workflow token permissions read-only; grant extra permissions per job only. Do not enable paid Codex, OpenAI API calls or Claude repair under the current zero-additional-API budget.

## Step 6 — complete the cloud event controller

1. Add normalized event validation at the trusted default-branch boundary.
2. Allowlist workflow names and workflow file paths.
3. Verify repository, run ID, attempt, branch and exact SHA against GitHub run metadata.
4. Persist idempotency key `Gagan71-71/Project:<run_id>:<run_attempt>`; duplicates must not create duplicate repair cycles.
5. Retrieve only failed-job logs/annotations after validation; redact secrets and apply strict byte limits.
6. Reuse the existing debugger. Separate code defects from runner, network, permission, provider-quota and configuration failures.
7. Start in triage-only mode: no patching, branch creation or repair dispatch.
8. Replay historical success/failure/cancel/timeout/duplicate events; inject malformed payloads and prompt-injection text.
9. Enable isolated repair proposals only after triage acceptance, with at most two attempts per failure fingerprint and one concurrent repair per branch.

A `workflow_run` consumer must exist on the default branch. A workflow present only on a feature/hotfix branch is not the production event consumer until reconciled to the default branch. Test new code with branch push/dispatch CI first.

## Step 7 — bounded engineering loop

`workflow completed → validate event → record incident → collect evidence → classify → reproduce → propose repair → focused tests → full regression/security → repair PR → independent QA → update durable state`

Limits: two repair attempts per failure fingerprint; one active repair per branch; reproduction before patching; focused and full regression/security after a patch; repair PRs never auto-merge; no autonomous deployment or protected-`main` merge. Model output is untrusted and never executed as shell commands. Persist compact state; do not run an unbounded LLM session.

## Step 8 — release and ratification

1. Create `hotfix/<release-id>` from the exact current protected `main` SHA.
2. Freeze a manifest of every promoted feature's PR, branch, exact eligible SHA, dependencies, owner and exclusions.
3. Integrate in dependency order and record conflicts/provenance.
4. Freeze candidate commit/tree SHA; any source change invalidates validation.
5. Run Python regression, package/build/install, static/dependency/security, application integration, browser/platform, evidence/provenance, causal/scientific acceptance and required live-corpus/provider/network gates.
6. Failed, skipped, inconclusive or missing mandatory evidence blocks ratification.
7. Open a reconciliation PR only after all gates pass, branch protection is verified and a human approves the exact candidate.
8. Deployment requires a separate explicit decision.

Artifacts belong in `releases/<release-id>/`: `RELEASE_MANIFEST.json`, `INTEGRATION_LOG.md`, `RELEASE_CANDIDATE.json`, `RECONCILIATION_RECORD.md`.

## Current blockers and verified state

- The Mac inventory script has not yet been run; Ollama version/model, RAM, disk and loopback listener are unknown.
- Tailscale OIDC and Squid egress were verified on the PR #85 source branch (31 PASS, 3 NOT_TESTED), but the real-corpus run later found the Mac unreachable. Keep the Mac awake/online for the entire benchmark and rerun the smoke test immediately before the corpus job.
- The current Tailscale trust credential is branch-specific to PR #85. A separate exact-subject trust credential is required for the hotfix branch.
- The real-corpus workflow emitted an error annotation requiring `SEMANTIC_SCHOLAR_API_KEY`; confirm that repository secret is present before rerunning.
- Public exposure of Squid port 3128 has not been tested from outside the tailnet. On the Mac, verify the listener is bound only to the intended tailnet address.
- The authenticated Ollama gateway and LaunchAgent installer are included in the ratification gateway candidate and pass unit CI, but the candidate PR is not yet merged into hotfix and the service is not installed on the Mac. Model selection, Tailscale Serve, gateway token setup and cloud-to-Mac triage wiring remain pending.
- The normalized event contract, event normalizer, GitHub ledger and workflow-run consumer are implemented and unit/CI tested. The consumer becomes active only when reconciled to the default branch.
- The GitHub branch listing reported `main` as unprotected; the branch-protection endpoint returned 403. Verify/configure rules owner-side before ratification.
- Full live-provider/real-corpus validation, scientific adjudication and final release freeze remain outstanding.

## Step 9 — install the authenticated local Ollama gateway

The gateway is a separate local service. Raw Ollama remains loopback-only on port 11434.

1. Run the Mac inventory script with bash: bash scripts/ops/inventory_mac_host.sh. Choose a model only after checking RAM, free disk and installed models.
2. Copy config/ollama-gateway.env.example to ~/.config/project/ollama-gateway.env.
3. Generate a unique token locally with openssl rand -hex 32. Put it in the local env file and store the same value as the GitHub Actions secret OLLAMA_GATEWAY_TOKEN. Never commit the real env file.
4. Set OLLAMA_MODEL to the exact installed model name. Keep the default timeout and output limits initially.
5. Run bash scripts/ops/install_ollama_gateway_launchagent.sh. It installs a per-user LaunchAgent that keeps the gateway running after login. The service binds only to 127.0.0.1:11435.
6. Test locally with an authenticated request to http://127.0.0.1:11435/healthz. Do not expose port 11435 directly on LAN or tailnet.
7. Configure Tailscale Serve to proxy tailnet HTTPS to http://127.0.0.1:11435. Follow the installed Tailscale version's Serve guide: https://tailscale.com/kb/1242/tailscale-serve. Do not expose Ollama's raw port 11434.
8. Create a separate narrowly scoped Tailscale identity/tag for the autonomy controller. Permit that tag to reach only the Mac gateway's HTTPS port; keep the existing tag:ci proxy access separate.
9. Add OLLAMA_GATEWAY_URL as a GitHub Actions variable and OLLAMA_GATEWAY_TOKEN as a secret. A separate OIDC trust credential is required for the exact workflow/branch subject that will call the gateway.
10. Keep triage disabled until both positive and negative tailnet access tests pass. The gateway returns suggestions only; it cannot execute commands or change GitHub state.

The gateway does not choose a model automatically and does not call a paid API. It accepts bounded, redacted evidence and returns a validated JSON diagnosis. The controller still needs a separate, reviewed integration step before it sends events to this service.
