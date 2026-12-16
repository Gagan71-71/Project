# Mac Ollama Gateway Activation

This runbook activates the existing Mac inference host as a private, authenticated Ollama gateway. It does not enable autonomous repair.

## Important legacy-script warning

Do not run an older copy of `Complete_Autonomous_Workflow.command`. It targeted the retired `hotfix/autonomous-orchestrator-2026-12-14` branch. The repository copy is now a deprecation launcher that opens this runbook. Use the three current activation tools instead.

## Verified starting point

- The GitHub Actions runner named `Causal-Research-Mac-Runner` is registered and has executed Browser E2E on `MacBookAir`.
- The runner is macOS ARM64.
- The installed model names previously reported by the operator are `engineering-triage:v4` and `engineering-rca:v1`; the live workflow checks their current digests before acceptance.
- The gateway must bind only to `127.0.0.1:8766`. Tailscale Serve provides the private HTTPS edge.
- Browser E2E is moved to ephemeral GitHub-hosted Ubuntu runners so untrusted pull-request code no longer runs on the persistent Mac runner.

## Activation sequence

### 1. Create the gateway bearer secret on the Mac

After this change is merged to `main`, download:

`scripts/ops/prepare_ollama_gateway_secret.command`

Open it on the Mac. It creates a 48-byte-entropy URL-safe token at:

`~/Library/Application Support/ProjectAutonomy/ollama-gateway-token.txt`

The file and containing directory are owner-only. If the GitHub CLI is installed and already authenticated with permission to manage repository Actions secrets, the script creates or replaces the secret directly and attempts to dispatch the Mac bootstrap workflow on `main`. Otherwise it copies the token to the clipboard and opens the repository's Actions secrets page; save the secret and manually dispatch the bootstrap workflow.

Verify that this repository Actions secret exists:

| Name | Kind | Value |
|---|---|---|
| `OLLAMA_GATEWAY_TOKEN` | Secret | Created by the GitHub CLI path, or paste the clipboard value in the browser fallback |

Do not put the token in chat, commits, workflow outputs, issue comments or artifacts.

### 2. Run the Mac bootstrap and acceptance workflow

Open **Actions → Project Mac Runner Bootstrap and Acceptance → Run workflow**. Select `main`.

The workflow is manual-only and uses the already registered runner's built-in labels. It will:

- Verify macOS ARM64 and the Ollama listener is loopback-only.
- Verify both required model names and record their exact digests.
- Install the gateway code into a stable Application Support directory, not the temporary Actions checkout.
- Install or refresh a user LaunchAgent with a mode-0600 plist and logs.
- Verify local health and unauthenticated HTTP 401.
- Send a synthetic authenticated probe through both models and require valid triage/RCA output, exact event identity, model digests and `repair_authorized=false`.
- Configure Tailscale Serve and verify tailnet health and unauthenticated HTTP 401.
- Compile and run the control-plane tests.

A failed or missing test is not acceptance. Review the uploaded `project-mac-runner-acceptance-<run-id>` artifact.

### 3. Configure the gateway endpoint variable

Read the exact HTTPS endpoint from the bootstrap artifact's `gateway-endpoint.txt`, then open `scripts/ops/set_ollama_gateway_url.command` on the Mac and paste that URL into its dialog. If GitHub CLI is authenticated with permission to manage repository variables, the script sets `OLLAMA_GATEWAY_URL` and dispatches live acceptance automatically. Otherwise it copies the URL and opens the repository variables page for the browser fallback.

| Name | Kind | Value |
|---|---|---|
| `OLLAMA_GATEWAY_URL` | Variable | Exact URL from the artifact, ending in `/v1/triage` |

Do not guess the MagicDNS hostname.

### 4. Verify GitHub-to-Mac OIDC access

The cloud acceptance workflow consumes the same Tailscale OIDC settings used by the existing repair diagnosis workflow. Verify these repository Actions secrets are present and match the Tailscale OIDC provider:

| Name | Kind |
|---|---|
| `TAILSCALE_OIDC_CLIENT_ID` | Secret |
| `TAILSCALE_OIDC_AUDIENCE` | Secret |

The audience must be the exact Tailscale value `api.tailscale.com/<client-id>` for the same client ID; the preflight rejects a client ID pasted as the audience or values from different credentials. The expected GitHub subject is bound to this repository's `main` ref. The workflow uses the existing `tag:ci` Tailscale identity and does not request general access to the Mac.

Then run **Actions → Ollama Gateway Live Acceptance → Run workflow** on `main`.

A pass proves all of the following in one run:

- GitHub OIDC successfully joins the intended tailnet identity.
- The endpoint is reachable over the configured private tailnet route.
- An unauthenticated request receives HTTP 401.
- An authenticated request reaches both allowlisted Ollama models.
- The response contains exact event/SHA identity, valid model names and digests, and `repair_authorized=false`.

Review the `ollama-gateway-live-acceptance-<run-id>` artifact.

### 5. Verify subscription-backed Claude OAuth without enabling repair

After the gateway live acceptance passes, obtain the Claude Code subscription OAuth token through the eligible subscription sign-in flow (not an Anthropic API key). Open `scripts/ops/prepare_claude_oauth_secret.command` on the Mac and paste the token into its hidden input dialog.

If GitHub CLI has the required permissions, the script sets `CLAUDE_CODE_OAUTH_TOKEN` and dispatches the existing **Claude subscription OAuth smoke** workflow on `main`. Otherwise it copies the token and opens Actions secrets for the browser fallback, then you can manually run the smoke workflow.

That workflow permits one Claude turn with no tools and no repository file access. It tests authentication only. A successful smoke test does not enable repair.

## Repair activation remains a separate gate

Keep both repository variables unset or false for now:

- `ENABLE_CLAUDE_REPAIR`
- `AUTONOMOUS_REPAIR_LIVE_ACCEPTED`

The repair workflow now has a hard-coded `CODE_GATE: "false"` and also requires `AUTONOMOUS_REPAIR_LIVE_ACCEPTED=true` **and** `ENABLE_CLAUDE_REPAIR=true`, plus a valid subscription OAuth credential, before it can proceed. The code-level gate cannot be enabled from repository settings; it requires a separate reviewed code change after all acceptance tests pass.

After live gateway acceptance, the remaining repair gates are:

1. Verify the existing Claude subscription OAuth credential is valid without using a paid API key.
2. Verify the independent Claude reviewer path, including exact patch SHA and exact changed-file coverage.
3. Verify the repair runner trust boundary, sandbox/network restrictions, allowlisted paths and no-secret exposure.
4. Run a complete synthetic failure → triage → RCA → candidate → independent review → test → rollback simulation.
5. Verify event idempotency, concurrency limits, retry/runtime budgets, audit ledger and rollback evidence.
6. Review the resulting acceptance artifacts and explicitly authorize the repair milestone. Only then set both repository variables to `true`; keep them false until that explicit decision.

The Ollama gateway is advisory only. It cannot authorize repairs. No auto-merge, protected-branch merge or deployment is enabled by this runbook.

## Repository settings

- [Actions secrets and variables](https://github.com/Gagan71-71/Project/settings/secrets/actions)
- [Actions workflows](https://github.com/Gagan71-71/Project/actions)
- [Tailscale OIDC documentation](https://tailscale.com/kb/1276/tailscale-github-action)
