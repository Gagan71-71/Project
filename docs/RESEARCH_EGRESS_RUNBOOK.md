# Research egress runbook: cloud first, Mac as owner-activated fallback

This is the owner's runbook for the research-provider network path. It covers the architecture,
the run modes, the secrets, what each provider status means, how to switch the Mac fallback on and
off, and how to add a provider. Every command is one line.

- Workflow: https://github.com/Gagan71-71/Project/actions/workflows/research-source-acceptance.yml
- Add or change secrets: https://github.com/Gagan71-71/Project/settings/secrets/actions

Never paste a key into a chat, an issue, a PR or a terminal command. Add it on the secrets page.

## 1. Architecture

```
research or QA workflow
  -> GitHub-hosted ubuntu-24.04 runner
  -> harness runs as the system user "formidable-acceptance"
       (iptables/ip6tables reject everything it sends except to loopback)
  -> job-scoped Squid on 127.0.0.1:3128
       (allowlist = config/egress/research_providers_domains.txt,
        shared policy = config/egress/squid.policy.conf)
  -> public research provider APIs over HTTPS CONNECT
  -> application adapters and the secure transport (providers._request)
  -> research_source_acceptance.json / .md, egress_redteam.json, fallback advisory
```

The runner does not depend on the Mac, Tailscale, Ollama or anything running locally. The Mac
Squid is a second, independent path that is used only when the owner runs the workflow with
`egress_path = mac_fallback`.

## 2. Cloud Squid lifecycle (job `acceptance`)

1. Install Squid, stop and disable the packaged service.
2. Build the settings: `config/egress/squid.ci.conf` + `config/egress/squid.policy.conf`, then
   `scripts/ops/configure_research_egress.sh --apply` adds every manifest host. `squid -k parse` checks it.
3. Start Squid; the job fails unless it listens on `127.0.0.1:3128` and nothing else.
4. `configure_research_egress.sh --check`: allowlisted hosts tunnel, `example.com` is refused.
5. Create the harness user and the iptables rules. The job proves that user cannot reach
   `api.openalex.org` or `1.1.1.1` directly, and can through Squid.
6. Red-team the proxy (section 12). Any probe that gets through fails the job.
7. Run the acceptance harness as the harness user (no secrets on pull requests).
8. Write the Mac fallback advisory, the egress log summary (host and outcome counts only) and
   the job summary.
9. Always: stop Squid, remove the iptables rules, upload the artifact
   `research-source-acceptance-<environment>` (kept 14 days).

Squid logs use the `formidable_research` format: time, duration, client, result code, bytes,
method, host:port and server address. No headers, no query strings (`strip_query_terms on`), no
credentials.

## 3. Provider registry and domain manifest

`src/sycophancy_search/research_source_registry.v1.json` is the single source. From it:

- `python -m sycophancy_search.source_registry manifest > config/egress/research_providers_domains.txt`
- `python -m sycophancy_search.source_registry inventory > docs/RESEARCH_SOURCE_INVENTORY.md`

Tests fail if the committed manifest or inventory differ from what the registry generates, if a
host is a wildcard, or if a web-only, restricted or policy-excluded source has a host. Wikipedia
is excluded by policy (no host, no adapter). Wikidata is used only to resolve entity names.

Every allowed host (exact names, no wildcards, HTTPS port 443 only):

| Host | Provider | Main use | Credential | Kind |
|---|---|---|---|---|
| `api.core.ac.uk` | CORE API v3 | works search | required: CORE_API_KEY | API |
| `api.crossref.org` | Crossref REST API | works query | none | API |
| `api.datacite.org` | DataCite REST API | dois search | none | API |
| `api.govinfo.gov` | GovInfo API (U.S. GPO) | full-text search (POST) | optional: GOVINFO_API_KEY | API |
| `api.lens.org` | Lens.org Patent API | patent search (GET) | required: LENS_API_TOKEN | API |
| `api.openalex.org` | OpenAlex | works search | optional: OPENALEX_API_KEY | API |
| `api.opencorporates.com` | OpenCorporates API v0.4 | company search | required: OPENCORPORATES_API_TOKEN | API |
| `api.semanticscholar.org` | Semantic Scholar Academic Graph API | paper search | optional: SEMANTIC_SCHOLAR_API_KEY | API |
| `api.uspto.gov` | USPTO Open Data Portal (patent file wrapper API) | application search | required: USPTO_ODP_API_KEY | API |
| `api.www.documentcloud.org` | DocumentCloud API | documents search | none | API |
| `archive.org` | Internet Archive (advanced search and metadata APIs) | advancedsearch | none | API |
| `clinicaltrials.gov` | ClinicalTrials.gov API v2 | studies search | none | API |
| `data.sec.gov` | SEC EDGAR (data.sec.gov submissions API) | company lookup (company_tickers.json) | required: SEC_EDGAR_USER_AGENT | API |
| `doaj.org` | DOAJ API | journal search | none | API |
| `eutils.ncbi.nlm.nih.gov` | PubMed / NCBI E-utilities | esearch | optional: NCBI_API_KEY | API |
| `export.arxiv.org` | arXiv API | Atom query | none | API |
| `ops.epo.org` | EPO Open Patent Services (OPS) v3.2 | CQL bibliographic search | required: EPO_OPS_CONSUMER_KEY, EPO_OPS_CONSUMER_SECRET | auth + API |
| `www.courtlistener.com` | CourtListener REST API v4 | opinion search | optional: COURTLISTENER_API_TOKEN | API |
| `www.ebi.ac.uk` | Europe PMC REST API | search | none | API |
| `www.federalregister.gov` | Federal Register API | documents search | none | API |
| `www.loc.gov` | Chronicling America via the loc.gov API | collection search (fo=json, dl=page) | none | API |
| `www.muckrock.com` | MuckRock API | FOIA request list filtered by title | optional: MUCKROCK_API_TOKEN | API |
| `www.sec.gov` | SEC EDGAR (data.sec.gov submissions API) | company lookup (company_tickers.json) | required: SEC_EDGAR_USER_AGENT | API |
| `www.wikidata.org` | Wikidata API | entity resolution only (wbsearchentities) | none | API |
| `zenodo.org` | Zenodo REST API | records search | none | API |

No CDN or redirect host is allowlisted: the transport does not follow redirects to other hosts,
so a provider that starts redirecting shows up as a failed request, not a silent new destination.

## 4. Environment contract and run modes

| Mode | Trigger | `ACCEPTANCE_ENVIRONMENT` | Secrets | Fails the job when |
|---|---|---|---|---|
| PR | pull request touching the egress or provider files | `cloud_pr` | none | engineering QA fails |
| Trusted main | push to `main` (same paths), daily at 11:17 UTC | `cloud_trusted` | all provider secrets | engineering QA fails |
| Manual diagnostic | Run workflow on `main` | `cloud_manual` | all provider secrets | engineering QA fails, or coverage is incomplete with `strict_coverage` |
| Branch dispatch | Run workflow on another branch | `cloud_branch_no_secrets` | none | engineering QA fails |
| Mac fallback | Run workflow on `main`, `egress_path = mac_fallback` | `mac_fallback` | all provider secrets | engineering QA fails |

Non-secret settings: `SYCO_PUBLIC_EGRESS_PROXY` (set by the workflow), `DISABLE_EMBEDDINGS`,
`DISABLE_RERANKER`, `ENABLE_CLAUDE_REPAIR=false`, and the inputs `size`, `only`,
`strict_coverage`, `egress_path`. Every result records the environment it came from.

The transport ignores `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY` and `NO_PROXY` (`trust_env=False`)
and uses only `SYCO_PUBLIC_EGRESS_PROXY`. If that proxy refuses or cannot be reached, the result
is `EGRESS_BLOCKED`; it never retries directly.

## 5. Secrets: names and how to get them

Add each on https://github.com/Gagan71-71/Project/settings/secrets/actions as a repository
secret with exactly this name. The report only ever says "set" or "not set".

| Secret | Provider | Cost | Approval | How to get it |
|---|---|---|---|---|
| `CORE_API_KEY` | CORE | free | no | Register for an API key at core.ac.uk (Services, API); it arrives by e-mail. |
| `USPTO_ODP_API_KEY` | USPTO Open Data Portal | free | identity check | Sign in to MyUSPTO, complete the ID.me identity check, then get the key on the Open Data Portal (data.uspto.gov). See `docs/PATENT_DATA_SOURCES.md`. |
| `EPO_OPS_CONSUMER_KEY`, `EPO_OPS_CONSUMER_SECRET` | EPO Open Patent Services | free tier (weekly volume cap); paid above it | no | Register at developers.epo.org, create an app for OPS, copy its Consumer Key and Secret. |
| `LENS_API_TOKEN` | Lens.org | free for non-commercial use with approval; paid otherwise | yes | Sign in at lens.org, request Patent API access, create a token once approved. |
| `OPENCORPORATES_API_TOKEN` | OpenCorporates | free for approved public-benefit use; paid otherwise | yes | Apply for an API account at opencorporates.com. |
| `COURTLISTENER_API_TOKEN` | CourtListener | free | no | Create an account at courtlistener.com; copy the token from your profile's API page. |
| `MUCKROCK_API_TOKEN` | MuckRock | free | no | Sign in to a MuckRock account and get a token as muckrock.com/api describes. |
| `SEC_EDGAR_USER_AGENT` | SEC EDGAR | free | no | Not a registration: SEC requires a declared identity, e.g. `Formidable research prototype you@example.org`. |
| `SEMANTIC_SCHOLAR_API_KEY` | Semantic Scholar | free | reviewed request | Request a key on semanticscholar.org/product/api. A key raises, but does not remove, the rate limit. |
| `OPENALEX_API_KEY` | OpenAlex | free key; paid premium | no | Optional. Get a key from your OpenAlex account settings. |
| `NCBI_API_KEY`, `NCBI_EMAIL` | PubMed / NCBI | free | no | Optional. NCBI account, Account settings, API Key Management. `NCBI_EMAIL` is your contact address. |
| `GOVINFO_API_KEY` | GovInfo | free | no | Optional. Sign up at api.data.gov. Without it the shared DEMO_KEY is used. |

`OPENALEX_MAILTO` and `CROSSREF_MAILTO` (contact address for the polite pools) are also read
if set. `PATENTSVIEW_API_KEY` is not used: PatentsView is paused (`TEMPORARILY_UNAVAILABLE`).

## 6. Quotas, rate limits and approvals

- The transport retries at most 4 times with exponential backoff and jitter, honours
  `Retry-After` up to 30 s per wait, and stops at once when `Retry-After` is an hour or more:
  that is `QUOTA_EXHAUSTED`, and the next step is to wait or raise the quota, not to retry.
- Semantic Scholar and NCBI are paced per process; responses are cached locally (`SYCO_SEARCH_CACHE`).
- `RATE_LIMITED` and `QUOTA_EXHAUSTED` are never sent to the Mac: a different IP address
  must not be used to get around a provider's limits.
- `ACCESS_APPROVAL_REQUIRED` (Lens, OpenCorporates) stays blocked until the provider grants
  access and the token is added. It is never reported as working.

## 7. Run cloud acceptance by hand

1. Open https://github.com/Gagan71-71/Project/actions/workflows/research-source-acceptance.yml
2. Run workflow, branch `main`. Leave `egress_path` at `cloud`.
3. Optional: `only` = comma-separated ids (e.g. `europe_pmc,semantic_scholar`), `strict_coverage` on
   to fail unless every callable source passed.
4. Read the job summary: "Engineering QA" first, then "Live provider coverage" and the table.

## 8. What each status means

| Status | Meaning | Who acts |
|---|---|---|
| `PASS` | Real records came back through Squid and passed the record checks. | nobody |
| `TEMPORARILY_UNAVAILABLE` | Provider answered 5xx/timeout after bounded retries, or is paused. | wait for the scheduled rerun |
| `RATE_LIMITED` | 429 with a short or no `Retry-After`. | wait; add a key where one exists |
| `QUOTA_EXHAUSTED` | 429 with `Retry-After` of an hour or more. | owner: wait or raise the quota |
| `CREDENTIAL_REQUIRED` | The secret is not set. Not an outage. | owner: add the secret |
| `AUTHENTICATION_FAILED` | The secret is set but the provider rejected it. | owner: replace the secret |
| `ACCESS_APPROVAL_REQUIRED` | The provider must grant access first. | owner: apply for access |
| `EGRESS_BLOCKED` | Squid refused or could not open the tunnel. | engineering (fails QA) |
| `DNS_FAILURE` / `TLS_FAILURE` | Name or certificate problem on the path. | engineering, then the Mac advisory |
| `ADAPTER_ERROR` | The adapter returned nothing usable or broke a record check. | engineering (fails QA) |
| `POLICY_BLOCKED` | Restricted, web-only or excluded by policy; never called. | nobody |
| `NOT_TESTED` | Not run in this report. Never counts as working. | run it |

Each row also records the capability, environment, timestamp, endpoint category, sanitized
evidence (HTTP statuses, tunnel status, attempts, allowlisted response headers such as
`Retry-After` and request ids), whether it is retryable, the remediation, whether the owner must
act, and the next test.

## 9. Turn the Mac fallback on (owner only)

The workflow tells you when this may help: a `::warning` and a "Mac fallback advisory" section in
the job summary, listing the providers, why, and the cloud proxy's health. It recommends the Mac
only for network-path problems (egress, DNS, TLS, connection failures) while the cloud Squid
itself is healthy. On the Mac, in Terminal, from the repository folder:

```
bash scripts/ops/mac_squid_status.sh
```
```
bash scripts/ops/mac_squid_start.sh
```
```
bash scripts/ops/mac_squid_health.sh
```

(Or double-click your existing `start-formidable-proxy.command` instead of the start script.)
The Mac must be awake and Tailscale connected. Then run the workflow on `main` with
`egress_path = mac_fallback` and `only` = the providers the advisory listed. The job runs on the
self-hosted runner, checks the Mac Squid's health first, and never starts it by itself.

The Mac's proxy address is whatever `http_port` says in `/opt/homebrew/etc/squid.conf` (the
scripts read it there). Confirm it matches `tailscale ip -4`. It is never written into the
repository, and the workflow masks it in logs.

## 10. Turn the Mac fallback off

Cloud runs never use the Mac, so nothing needs undoing there. To stop the Mac Squid:

```
bash scripts/ops/mac_squid_stop.sh
```

## 11. Mac hardening (one-time, owner decides)

`config/egress/squid.mac.conf.template` is the reference: listen on the Tailscale address only,
accept clients only from loopback and that address, include the same shared policy as the cloud,
deny everything else. To adopt it, compare it with `/opt/homebrew/etc/squid.conf`, replace
`__TAILSCALE_ADDRESS__` and `__REPO__`, then `squid -k parse` and the health script.
`mac_squid_start.sh` refuses to start a Squid that listens on `0.0.0.0` or a bare port. Port 3128
must never be reachable from the internet.

## 12. Security controls and red-team

`python scripts/ops/egress_redteam.py --proxy 127.0.0.1:3128 --isolated-squid` checks that the
proxy refuses: IP literals in decimal, hex, octal and short forms; loopback, private, CGNAT,
link-local and metadata addresses; IPv6 loopback, ULA, link-local, NAT64 and IPv4-mapped forms;
hosts off the allowlist and look-alike names; ports other than 443; plain HTTP GET and POST;
credentials in the authority; and allowlisted names that resolve to private, loopback or metadata
addresses (DNS rebinding). One allowlisted host must tunnel. The Mac health script runs the same
probes against the Mac Squid.

Other controls already covered by tests: response size cap and streaming
(`tests/security/test_sec_transport_behaviour.py`), archive bombs (`test_sec_safe_archive.py`),
prompt injection in retrieved text (`test_sec_untrusted_text.py`), destination checks
(`test_sec_egress_destinations.py`, `tests/test_secure_egress.py`), no direct fallback after a
proxy refusal (`tests/test_provider_proxy_refusal.py`), the proxy settings and workflow
(`tests/test_squid_policy.py`).

## 13. Troubleshooting

- `EGRESS_BLOCKED` for one provider: its host is missing from the manifest, or it redirected.
  Check the "Runner Squid: requests by host and outcome" table (`TCP_DENIED` means refused).
- `TEMPORARILY_UNAVAILABLE` with `proxy_tunnel_status 200`: the tunnel opened and the provider
  answered 5xx. That is the provider, not Squid. The recorded response headers show its request id.
- Squid did not start: the uploaded `squid-cache.log` has the reason.
- Mac health fails on "manifest hosts are missing": `bash scripts/ops/configure_research_egress.sh --dry-run` shows the edit.

## 14. Known limitations

- Lens and OpenCorporates cannot be tested until access is granted.
- PatentsView is paused by its operator.
- The Mac fallback has been tested only on Linux Squid 6.14 in CI and in a container, not yet on the
  Mac's Homebrew Squid.
- Squid resolves names itself; a provider whose DNS changes between the app's check and Squid's
  connection is still checked by Squid's own destination rule (`formidable_blocked_dst`).

## 15. Add a provider

1. Add an entry to the registry with its exact hosts, access class, credentials and adapter.
2. Regenerate the manifest and inventory (section 3).
3. Write the adapter against `providers._request` (no direct `requests` calls).
4. Add offline tests with recorded responses, then run the workflow with `only` = the new id.
5. It counts as operational only after a live `PASS` in a trusted run.

## 16. Proving a provider really works

A provider is operational only when a trusted or manual run on `main` shows `PASS` for it: real
records through the runner's Squid, the record checks passed, and the result recorded with its
environment and timestamp. A unit test, an untested registry entry or a PR run without its key is
not evidence.
