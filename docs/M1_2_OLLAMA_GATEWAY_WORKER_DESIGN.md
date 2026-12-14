# M1.2 — Authenticated Mac Ollama Gateway and Cloud Worker Design

**Status:** design baseline; implementation and runtime validation pending  
**Working branch:** `hotfix/autonomous-orchestrator-2026-12-14`  
**Base:** `main` at `8ad3cc2d8689006713acd8a98204541799facf4e`  
**Scope:** inference gateway and one-shot GitHub-hosted worker integration. Triage only.

## 1. Existing components to preserve

- `autonomous_control/event_contract.py` is the strict, versioned workflow-run event contract.
- `autonomous_control/event_normalizer.py` allowlists repository/workflow identity and retains the exact source SHA.
- `autonomous_control/github_ledger.py` stores immutable run/attempt events on the dedicated `autonomous-ledger` branch.
- `.github/workflows/autonomous-orchestrator-ledger.yml` is manual-dispatch only. Keep it manual until live replay, redaction and worker-offline acceptance tests pass.
- `.github/workflows/causal-engine-failure-responder.yml` already handles CI incident classification/deduplication. Extend it only after the gateway is accepted; do not create a competing incident pipeline.
- `autonomous_cycle/runner.py` remains the research/build/test/release runner. Its container-only, no-network build boundary must not be weakened.

## 2. Network and trust topology

1. GitHub-hosted ephemeral Actions jobs remain the control-plane execution environment.
2. A trusted workflow joins the tailnet using GitHub OIDC and the existing Tailscale GitHub Action.
3. Tailnet ACLs permit only the tagged CI identity to reach the Mac gateway HTTPS service port.
4. Tailscale Serve terminates HTTPS and proxies to a loopback-only gateway process on the Mac.
5. The gateway binds only to `127.0.0.1`; raw Ollama remains bound only to `127.0.0.1:11434`.
6. The gateway forwards only fixed, structured triage requests to the fixed local model allowlist.
7. No self-hosted Mac runner executes repository or pull-request code. No public listener is created.

The exact Tailscale Serve command and hostname are intentionally not hard-coded until the Mac's current Tailscale version, device identity and Serve state are verified.

## 3. Gateway contract

- One endpoint: `POST /v1/triage`; minimal unauthenticated `GET /health`.
- Bearer authentication using a high-entropy local token; constant-time comparison.
- HTTPS is required at the tailnet edge. The gateway itself listens on loopback behind Tailscale Serve.
- Exact request keys: normalized event plus bounded evidence records. Reject unknown fields.
- Event is revalidated using the existing event contract.
- Evidence records have stable IDs, source labels and bounded text. No raw environment dumps or artifacts.
- Hard-coded model allowlist: `engineering-triage:v4` and `engineering-rca:v1`. The caller cannot select a model or supply arbitrary system prompts.
- One concurrent inference request initially; bounded request bytes, evidence count, per-record text, model timeout and output-token budget.
- Ollama requests use non-streaming JSON mode and disable model thinking where supported. Empty, malformed or schema-invalid responses are recorded as unavailable; they are never treated as successful analysis.
- Model output is untrusted. Evidence IDs are checked against the request; invented IDs are rejected. The gateway always returns `repair_authorized: false`.
- Audit metadata includes event ID, exact source SHA, model name/digest, prompt version, evidence digest, timing and response status. No bearer token or raw secret is logged.

## 4. Cloud worker protocol

The first worker is a one-shot GitHub Actions job, not a persistent Mac daemon:

1. The existing **Autonomous Orchestrator Event Ledger** workflow runs first and records the normalized event on the dedicated `autonomous-ledger` branch. Its write permission remains isolated to that workflow.
2. The triage workflow accepts only an eligible event whose exact run/attempt record is already present in the immutable ledger; it verifies the ledger content before continuing.
3. Retrieve failed-job logs from GitHub using the job-scoped read token.
4. Extract bounded diagnostic lines and redact credential-like values before model submission.
5. Send only the normalized event and extracted evidence to the gateway over the tailnet.
6. Validate the response envelope and write a redacted triage report to the Actions summary/artifact.
7. If the Mac/gateway is offline, fail closed. The previously persisted event remains in the GitHub ledger for explicit replay. The triage workflow itself has no ledger-write permission. Do not fall back to a public model API.

The worker never executes artifacts, log content, model output or shell commands supplied by a model.

## 5. Model roles and autonomy boundary

- Triage model: classify failure type/severity and identify missing evidence.
- RCA model: propose evidence-linked causal hypotheses and verification steps.
- The two outputs remain advisory and separately status-labelled.
- M1.2/M1.3 do not edit source, create commits, open PRs, merge, deploy or change Mac network settings.
- M1.4/M1.5 must pass historical replay, redaction, prompt-injection and worker-offline tests before any repair workflow is considered.
- Existing Claude repair workflow stays disabled. No Anthropic API key, hosted inference API or new API spend is introduced.

## 6. Configuration required before live integration

Store credentials only in their intended secret stores; never commit or paste them into chat:

- GitHub Actions secrets: Tailscale OIDC client ID/audience (reuse the existing repository secrets), gateway bearer token, and the gateway HTTPS URL if not represented as a non-secret variable.
- Tailscale policy: narrow CI-tag-to-Mac-gateway-tag access on the single HTTPS port; no general SSH/LAN access.
- Mac local config: matching gateway token in a user-readable-only env file; gateway bound to loopback; Tailscale Serve forwarding to the loopback port.

No repository secret, Tailscale policy, branch protection, GitHub variable or Mac network setting is changed by this design commit.

## 7. Acceptance tests

- Gateway health reveals no model inventory or credentials.
- Missing/wrong bearer token is rejected.
- Non-HTTPS or non-tailnet worker destination is rejected by the client.
- Invalid event, extra request keys, oversized payload and excessive evidence are rejected.
- Unknown model selection is impossible because the caller supplies no model field.
- Ollama empty response, malformed JSON, timeout, HTTP error and model-not-installed are explicit non-success states.
- Model evidence references must be a subset of submitted evidence IDs.
- Prompt injection inside evidence cannot change the fixed response contract or authorize repair.
- Audit records contain model digest, prompt version and evidence digest but no secret values.
- Worker offline leaves the immutable ledger event available for replay.
- No test or workflow has write permissions to source, branch refs, PRs or deployments.

## 8. Deferred work

The M1.2 gateway is not the full autonomous loop. Research synthesis, research acceptance, isolated coding, focused tests, full regression, bounded repair attempts, release candidate packaging and human release acceptance remain separate gated stages. The existing `autonomous_cycle` runner is reused only after the worker protocol and trust boundaries are accepted.

## 7. RCA structured-output correction — 2026-12-14

The first live authenticated HTTPS diagnostic established that the gateway, tailnet HTTPS,
bearer authentication, local Ollama listener and triage model were healthy. The RCA model
was the only failing component: its output omitted one or more required RCA fields. The
gateway correctly returned `partial` and kept `repair_authorized=false`.

The gateway correction on the working hotfix branch:

- Uses Ollama structured JSON Schema output for `engineering-rca:v1`, with all eight
  required RCA fields, strict field types, enumerated confidence/status values and no
  additional keys.
- Expands the generation budget to 1,400 tokens to reduce truncation of the causal
  explanation and ordered verification plan.
- Requires substantive primary hypothesis and causal mechanism, at least one alternative,
  at least one evidence-linked supporting quote, and a non-empty verification plan.
- Allows an empty contradictory-evidence list when the supplied evidence contains no
  contradiction; it does not invent contradictory evidence.
- Retries one malformed or contract-invalid RCA response using the same immutable evidence
  and a stricter correction prompt. No unbounded retry loop is allowed.
- Records the installed model digest even when inference returns an HTTP error, unavailable
  state or invalid response.
- Keeps the triage model and RCA model allowlisted; model output cannot authorize repair.

The cloud worker remains read-only and the gateway workflow remains manual-dispatch only
until the updated code has been deployed to the Mac LaunchAgent and a live synthetic
two-model HTTPS inference returns `status=ok` with both model digests present. The
authenticated Mac diagnostic is not a substitute for the GitHub-hosted OIDC worker test.

### Required acceptance after code CI

1. Deploy the committed gateway source to the Mac LaunchAgent and restart only that
   gateway service; preserve loopback binding and existing Tailscale Serve configuration.
2. Confirm local and tailnet `/health` both return HTTP 200 and unauthenticated POST
   returns HTTP 401.
3. Run authenticated synthetic inference and require triage and RCA statuses `ok`,
   both model digests present, matching event ID/source SHA/evidence digest, and
   `repair_authorized=false`.
4. Dispatch **Autonomous Ollama Gateway Triage** for a real completed failure already
   present on `autonomous-ledger`; verify OIDC, ACL, event identity, evidence redaction,
   artifact and summary. A partial/unavailable response is a failed gate.
5. Keep automatic repair disabled until the separate Claude OAuth and end-to-end repair
   acceptance gates are complete. Do not merge or deploy the application.

## 9. Tailscale GitHub OIDC trust is main-only — verified 2026-12-14

The Tailscale trust credential is intentionally restricted to this exact GitHub
immutable-ID subject:

```text
repo:Gagan71-71@353003840/Project@1475972552:ref:refs/heads/main
```

Do not replace it with a wildcard, a hotfix subject, or a subject copied from
the branch that happens to trigger a run. Checking out `main` does not change
the OIDC `sub` claim: the triggering ref must itself be `refs/heads/main`.

Every workflow that invokes `tailscale/github-action` now:
- guards `GITHUB_REF == refs/heads/main` before requesting the OIDC token;
- runs the shared OIDC preflight with the exact subject above;
- uses the existing `TAILSCALE_OIDC_CLIENT_ID` and
  `TAILSCALE_OIDC_AUDIENCE` repository secrets; and
- joins with `tags: tag:ci`.

This is enforced in the infrastructure smoke and large-corpus workflow on
`main`, and in the new gateway-triage and repair-diagnosis workflows on the
hotfix branch. The latter workflows must be reconciled into the default branch
before they can be dispatched as the active default-branch workflows. Dispatch
them from `main` only.

**Live verification:** GitHub Actions run
[49367523398](https://github.com/Gagan71-71/Project/actions/runs/49367523398)
passed on `main`. The preflight confirmed that the issued subject exactly
matched the configured immutable-ID subject, the audience matched the client
ID, the token was valid, and Tailscale accepted the OIDC join. The runner
reported `tag:ci`, reached the Mac peer, and passed the configured Squid
allow/deny checks. This verifies the GitHub-to-Tailscale OIDC join and tag
assignment; it is not a substitute for the separate authenticated
GitHub-to-Ollama inference test.
