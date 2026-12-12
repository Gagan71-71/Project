# Tailscale egress for the large-corpus retrieval benchmark (CI runbook)

Workflow: `.github/workflows/large-corpus-retrieval-ablation.yml`
Egress checks: `scripts/ci/verify_tailscale_egress.sh`
Scoring after human labelling: `benchmark/score_large_corpus_adjudication.py`

## Path

```
GitHub-hosted runner ──(Tailscale, ephemeral node)──▶ Mac 100.115.174.34
                                                      └─ Squid :3128 (allowlist)
                                                           └─▶ OpenAlex, Crossref,
                                                               Semantic Scholar, Hugging Face
```

Research providers send traffic only through `SYCO_PUBLIC_EGRESS_PROXY` (the
provider client ignores ambient proxy variables). Model downloads use
`HTTPS_PROXY`. Python packages are installed before the runner joins the
tailnet, because PyPI and GitHub are not in the Squid allowlist.

## Why the runs failed with zero jobs (Dec 11 2026)

GitHub compares environment variable names case-insensitively. The benchmark
step defined both `HTTPS_PROXY` and `https_proxy` (and `HTTP_PROXY` /
`http_proxy`), so GitHub treated them as duplicate keys, rejected the whole
workflow file, and recorded a failed run with no jobs on every push (runs
48854837078, 48854879775, 48855431102, 48858791111). A probe workflow
containing only that duplicate reproduced the failure (run 48860914063);
probes for third-party and tag-pinned actions ran normally. Earlier zero-job
runs (16:50 UTC) had a different cause: `${{ runner.temp }}` in job-level
`env`, where the `runner` context is not available.

`actionlint` detects both errors; plain YAML parsers do not. The
`Workflow lint` workflow now runs it on every workflow change.

## Gate order in each run

1. Checkout, Python, PyTorch, package, unit tests (direct internet).
2. Join the tailnet (`tailscale/github-action`, pinned SHA, ping the Mac).
3. `verify_tailscale_egress.sh`: tailnet identity, Mac reachability,
   other Mac ports closed, Squid port reachable, approved providers reachable,
   and 17 denial checks. A denial passes only if Squid itself refused it
   (HTTP 403 with `X-Squid-Error: ERR_ACCESS_DENIED`); every probe forces
   `--noproxy ''` so a `NO_PROXY` value cannot route a test around Squid.
   Provider rate limits/outages are `PROVIDER_UNAVAILABLE`, not failures.
4. Benchmark (only if step 3 passed and the authenticated Semantic Scholar key is configured), report summary, artifact upload
   (always, even when an earlier step failed).

A push to the working branch runs 5 topics as an end-to-end check. The full
study runs from **Actions → Large-corpus real retrieval model ablation → Run
workflow** (defaults: 100 topics, 100 records per provider per topic).

## Owner actions

| Action | Why |
|---|---|
| Configure a Tailscale OIDC federated identity credential with writable `auth_keys` scope, restricted to `tag:ci`, and a GitHub repository/ref trust policy. Store its client ID in `TAILSCALE_OIDC_CLIENT_ID` and its configured audience in `TAILSCALE_OIDC_AUDIENCE`. The workflow grants `id-token: write` only to the two Tailscale-using jobs and requests `tags: tag:ci`; the action creates an ephemeral node and logs it out after the run. No long-lived Tailscale client secret is stored. The workflow hard-enforces `TAILNET_IDENTITY_GATE: enforce`. | Run 48863585356 showed the prior runner joined **untagged**, acting as the key owner rather than using the intended tag-scoped ACL. |
| On the Mac: `sudo lsof -nP -iTCP:3128 -sTCP:LISTEN` should show only `100.115.174.34:3128` (not `*:3128`). | Squid must not be an open proxy on the LAN or the internet. This cannot be tested from inside the tailnet. |
| Configure repository secret `SEMANTIC_SCHOLAR_API_KEY` with a valid provider key. The workflow fails fast when it is absent and makes an authenticated Semantic Scholar API request through the restricted proxy; anything other than HTTP 200 stops before retrieval. Provider failures during the actual run remain visible and cannot be counted as complete coverage. | The prior full run recorded provider-side 429s and partial coverage. |
| Keep the Mac awake, online in Tailscale and running Squid for the full run (`caffeinate -dimsu` in a terminal). | The full 100-topic run can take hours. |
| Remove stale `gh-ci-*` machines in the Tailscale admin console if they appear. | Untagged, non-ephemeral keys can leave devices behind after runs. |

## After the run: human relevance judgments

Download the artifact. In `blind_adjudication_pool.csv`, two reviewers
independently fill `reviewer_a_*` and `reviewer_b_*` (label 0/1/2,
counter-evidence yes/no). A third person fills `adjudicated_*` only where they
disagree. Then:

```
python benchmark/score_large_corpus_adjudication.py <run-dir>
```

Unjudged records are excluded from metrics, never counted as irrelevant; every
metric carries judged@k coverage, and no system is called better than BM25
unless the paired bootstrap 95% CI over at least 10 fully judged topics
excludes zero.


## Release gate changes — 2026-12-12

- The workflow now sets `TAILNET_IDENTITY_GATE: enforce`; untagged/user-owned auth keys stop the run before retrieval. This is intentionally fail-closed. Configure `TAILSCALE_OIDC_CLIENT_ID` and `TAILSCALE_OIDC_AUDIENCE` for a federated identity with `auth_keys` write scope, restricted to `tag:ci`, before expecting the smoke or full study to pass.
- Each shard verifies `SEMANTIC_SCHOLAR_API_KEY` is present before joining the tailnet, then performs an authenticated Semantic Scholar API request through Squid and requires HTTP 200 before retrieval. The key, proxy URL and response body are never printed. This prevents wasting multi-hour runs with missing/invalid credentials or a provider already rate-limiting unauthenticated traffic.
- The benchmark still requires all shard-level provider-coverage gates and exact frozen-topic coverage. No coverage threshold is relaxed.
- Owner-side checks remain mandatory: bind Squid only to `100.115.174.34:3128`, verify it is not publicly exposed, and perform a controlled DNS-rebinding test with a dedicated temporary hostname. CI cannot prove those host-side properties from inside the tailnet.

## GitHub OIDC → Tailscale trust credential contract (2026-12-12)

The Tailscale action calls `core.getIDToken(<TAILSCALE_OIDC_AUDIENCE>)`, then
`tailscale up --client-id=<TAILSCALE_OIDC_CLIENT_ID>?preauthorized=true&ephemeral=true
--id-token=<JWT> --advertise-tags=tag:ci`. `tailscaled` exchanges the JWT at
`POST https://api.tailscale.com/api/v2/oauth/token-exchange`, then creates a
single-use, ephemeral, pre-authorized `tag:ci` auth key with
`POST /api/v2/tailnet/-/keys` (source: tailscale v1.104.4
`feature/identityfederation/identityfederation.go`). Tailscale accepts the
exchange only if every value below matches:

| Item | Required value |
|---|---|
| Credential type | OpenID Connect, issuer **GitHub** |
| Issuer URL | `https://token.actions.githubusercontent.com` |
| Subject (exact, no wildcard) | `repo:Gagan71-71/Project:ref:refs/heads/fix/formidable-real-corpus-release-gates-2026-12-12` |
| Scope | Keys → Auth Keys → **Write** only (no Devices Write, no other scopes) |
| Tags | `tag:ci` (and `tag:ci` must have a `tagOwners` entry in the policy file) |
| `TAILSCALE_OIDC_CLIENT_ID` | the credential's Client ID |
| `TAILSCALE_OIDC_AUDIENCE` | the credential's Audience, which Tailscale generates as `api.tailscale.com/<that same Client ID>` |

GitHub builds `sub` from the *triggering* ref. It becomes
`repo:…:environment:<name>` if the job sets `environment:`, and
`repo:…:pull_request` for pull_request events, and changes completely if a
repository OIDC subject template is customised. None of these apply to the two
workflows today (push / workflow_dispatch, no environments, no reusable
workflows), but a `workflow_dispatch` started from any branch other than the
trusted one produces a different `sub` and is correctly refused.

### Pre-flight diagnostic

`scripts/ci/tailscale_oidc_preflight.py` runs immediately before every
Tailscale join. It requests the same GitHub ID token the action will request
and fails, naming the check, if: a secret is missing or malformed; the
audience secret is not `api.tailscale.com/<client ID secret>`; `iss` is not
GitHub's; `sub` differs from `TAILSCALE_TRUST_SUBJECT` (it prints the actual
`sub`, which is public for this public repo, plus the likely cause); the token
`aud` differs from the audience secret; or the token is expired. It never
prints the token, the client ID or the audience, and it refuses a broad
expected subject (`*`, `repo:*`, `repo:<owner>/<repo>:*`). Results go to the
step summary and `tailscale-oidc-preflight*.json`. Tests:
`tests/test_tailscale_oidc_preflight.py`.

If the pre-flight passes and `tailscale up` still returns
`403 Unauthorized`, the mismatch is inside Tailscale, which deliberately
withholds the reason from the API response. Open **Settings → Trust
credentials → (credential) → View**: the most recent exchange error is shown
there and clears only after a successful exchange.

### Run 48992172895 evidence

| Attempt | Time (UTC) | Result |
|---|---|---|
| 1 (job 150689017858) | 15:34 | token exchange **403** |
| 2 (job 150692548829) | 15:45 | token exchange **accepted**; key creation **404 not found** |
| 3 (job 150693546874) | 15:48 | token exchange **403** |

All three attempts were reruns of the same push event on the same commit and
branch, with no environment, so GitHub issued tokens with the same `iss`,
`sub` and `aud`. Tailscale accepted that token once and rejected it before and
after, so the change was outside the repository: the trust credential (or the
two secrets) changed between 15:34–15:45 and again between 15:45–15:48. The
404 on key creation after a successful exchange indicates the credential in
effect at 15:45 could not create the requested `tag:ci` auth key (scope or tag
configuration); Tailscale does not document that status, so confirm on the
credential's View page.
