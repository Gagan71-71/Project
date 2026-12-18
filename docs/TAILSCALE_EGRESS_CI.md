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

## Fetch once, store, then rank (2026-12-16)

Every live shard now writes `candidates.jsonl` next to its report, one line per
topic as soon as that topic is fetched, and uploads it in the shard artifact.
A run that stops part way (the proxy drops, a model fails) keeps every topic
it already fetched.

To re-rank without touching providers, dispatch the workflow with
`mode=rank_stored` and `stored_run_id=<run ID of an earlier fetch_and_rank run>`.
The `rank` job:

- refuses a run of another workflow, another branch or another repository, or
  one that has not finished, and reads only that run's latest attempt;
- has no tailnet, no Squid, no provider secrets and no `id-token` permission;
  it only reads artifacts with the repository token;
- refuses candidates from another topic suite, a query that differs from the
  frozen suite, conflicting duplicates, mixed retrieval settings or any
  selected topic that was never fetched;
- takes `per_provider` and the provider list from the stored fetch, and
  records `retrieval_source: stored_candidates` with the file's SHA-256 and
  the fetch run IDs. The merge refuses to mix live and stored shards.

Live and rank-only runs rank the same JSON round-tripped records, so the same
candidates give the same rankings and blind pool. Runs made before this change
have no `candidates.jsonl` and cannot be re-ranked.

A provider whose tunnel Squid refuses (CONNECT 403/407, i.e. not on the
allowlist) now fails after one request instead of four with backoff, and is
recorded as `ProxyTunnelRefused`. An unreachable proxy and timeouts keep the
four bounded retries.

## After the run: human relevance judgments

> Optional for the current programme (2026-12-17): human judgments are not a required gate; comparative evaluation uses the blinded LLM panel in `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`. Do not enter LLM-panel labels in the `reviewer_*` columns as human labels.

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
| Subject (exact, no wildcard) | `repo:Gagan71-71@353003840/Project@1475972552:ref:refs/heads/fix/formidable-real-corpus-release-gates-2026-12-12` |
| Scope | Keys → Auth Keys → **Write** only (no Devices Write, no other scopes) |
| Tags | `tag:ci` (and `tag:ci` must have a `tagOwners` entry in the policy file) |
| `TAILSCALE_OIDC_CLIENT_ID` | the credential's Client ID |
| `TAILSCALE_OIDC_AUDIENCE` | the credential's Audience, which Tailscale generates as `api.tailscale.com/<that same Client ID>` |

**Immutable subject format.** This repository was created on 2026-11-28,
after GitHub made immutable subject claims the default for new repositories,
so GitHub's default `sub` is `repo:OWNER@OWNER_ID/REPO@REPO_ID:ref:<ref>`
(owner ID 353003840, repository ID 1475972552), not the name-only
`repo:Gagan71-71/Project:ref:<ref>` shown in older examples. A trust
credential holding the name-only subject never matches. The IDs never change
on rename or transfer, so the immutable form is a tighter binding than the
name-only one.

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

**Root cause (run 48994209920, commit 1b168f0, pre-flight on a real runner):**
every check passed (secrets present and paired, audience =
`api.tailscale.com/<client ID>`, issuer, token audience, expiry) except the
subject. GitHub issued
`sub=repo:Gagan71-71@353003840/Project@1475972552:ref:refs/heads/fix/formidable-real-corpus-release-gates-2026-12-12`;
the trust credential is configured with the name-only
`repo:Gagan71-71/Project:ref:refs/heads/fix/formidable-real-corpus-release-gates-2026-12-12`.
Tailscale compares the subject literally, so it returns 403.

All three attempts of run 48992172895 were reruns of the same push on the same
commit and branch, so GitHub issued tokens with the same `sub`. Attempt 2's
successful exchange therefore means the credential's Subject briefly matched
that token (it was presumably edited between 15:34 and 15:48 UTC) and then
stopped matching. The 404 on key creation in that window means the credential
in effect then could not create the requested `tag:ci` auth key (scope or tag
configuration at that moment). Tailscale does not document that status; its
configuration audit log for 15:34–15:48 UTC shows the edits.

**Fix (Tailscale admin, owner action):** edit the existing trust credential
and set Subject to exactly
`repo:Gagan71-71@353003840/Project@1475972552:ref:refs/heads/fix/formidable-real-corpus-release-gates-2026-12-12`.
Leave everything else unchanged: issuer GitHub, scope Auth Keys Write only,
tag `tag:ci`, same client ID and audience. No wildcard is needed or allowed.

## TCP 443 on the Mac and the least-privilege check (2026-12-16)

**What failed.** Large-corpus run #70 (49717472508) and #69 (49615756832), and
infrastructure smoke 49718833165, failed only `tailscale/acl_least_privilege`
with `unexpectedly reachable: 443`. The same check passed on 2026-12-14
(run 49345253215, shards 1 and 2).

**Root cause (observed).** `project-mac-runner-bootstrap.yml` runs
`tailscale serve --bg --https=443 http://127.0.0.1:8766`, publishing the Ollama
gateway on the tailnet. Its first successful run was 2026-12-15 02:42 UTC.
`ollama-gateway-live-acceptance.yml` joins as the same `tag:ci` identity and
reaches the gateway at `<mac-ip>:443` (run 49574954669: `/health` 200, version
1.3.3, unauthenticated triage 401). So 443 is open to `tag:ci` by design: the
Tailscale ACL grants it so the gateway workflows can work. The egress check
predates the gateway and still assumed `tag:ci` could reach only Squid.

**Correction.** 443 stays in the probe. `scripts/ci/verify_gateway_edge.py`
connects directly to `<mac-ip>:443` (never through Squid) with SNI set to the
Mac's MagicDNS name, as the tailnet control plane reports it for that IP, and
accepts the open port only when all of these hold:

| Check | Requirement |
|---|---|
| `tls_identity` | certificate chains to a public CA and is valid for the Mac's `*.ts.net` name (what Tailscale Serve presents) |
| `health` | `GET /health` → 200 with `service: ollama-gateway` |
| `auth_required` | `POST /v1/triage` without a token → 401 |
| `no_catch_all` | `GET` of an unknown path → 404 |

Anything else on 443 fails the gate. The closed-port probe also now covers the
gateway's loopback port 8766, raw Ollama 11434 and the macOS AirPlay receiver
ports 5000 and 7000; any of them reachable from the tailnet fails the gate.

**Threat analysis.** A compromised benchmark job holding `tag:ci` can open a
TLS connection to the gateway. It cannot use it: the gateway requires a bearer
token compared in constant time, the benchmark jobs are never given
`OLLAMA_GATEWAY_TOKEN`, and the gateway exposes only `/health` and
`/v1/triage`. The residual exposure is the unauthenticated `/health` response
(service name and version) and the gateway's request parsing before
authentication. The check makes the gate fail if the gateway ever stops
enforcing authentication or if a different service appears on 443.

**Stronger fix (owner action, Tailscale admin).** Give the two uses separate
identities so each runner reaches only what it needs: for example `tag:ci-egress`
→ Mac `:3128` only (benchmark and smoke workflows) and `tag:ci-gateway` → Mac
`:443` only (gateway acceptance, triage, repair workflows). That needs a
policy-file change and a trust-credential tag change, which only the tailnet
admin can make. Once done, a benchmark runner should see 443 closed and this
check reports `gateway_https_edge` as NOT_TESTED.

**Research provider routes.** arXiv and Europe PMC joined the benchmark's
provider list in PR #153. The egress check now records whether Squid allows
`export.arxiv.org` and `www.ebi.ac.uk` (`provider_route` layer). A refusal is a
coverage gap, not an isolation failure, so it warns instead of blocking; the
benchmark records the provider as SKIPPED.

**Rollback.** Revert the commit; no Mac, Squid or Tailscale setting was changed.
