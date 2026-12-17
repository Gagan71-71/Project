# Provider Credential Setup

Repository: `Gagan71-71/Project`

This document separates provider API credentials from the network egress proxy and from LLM credentials. Do not paste secrets into issues, pull requests, chat, source files, workflow logs or benchmark artifacts.

## 1. Existing scholarly provider requirements

| Provider | Environment variable | Required? | Purpose |
|---|---|---:|---|
| OpenAlex | `OPENALEX_API_KEY` | Optional for ordinary search; required by the strict provider-key-check workflow | Authenticated quota/access |
| OpenAlex | `OPENALEX_MAILTO` | Optional in app; required by strict provider-key-check workflow | Contact identity / polite use |
| Crossref | `CROSSREF_MAILTO` | Optional in app; required by strict provider-key-check workflow unless `OPENALEX_MAILTO` is supplied | Contact identity / polite pool |
| Semantic Scholar | `SEMANTIC_SCHOLAR_API_KEY` | Optional for ordinary search; required by the large-corpus real-retrieval benchmark | Authenticated API access |
| arXiv | none | No key | Public Atom API |
| Europe PMC | none | No key | Public REST API |
| PubMed (NCBI E-utilities) | `NCBI_API_KEY` | Optional; raises NCBI's limit from 3 to 10 requests/second. Not used by any workflow (no repository secret is needed) | Quota |
| PubMed (NCBI E-utilities) | `NCBI_EMAIL` | Optional | Contact identity requested by NCBI etiquette |

Crossref does not require an API key. Do not create or purchase one for Crossref. arXiv and Europe PMC do not require keys for the current public search adapters.

The application separately requires `SYCO_PUBLIC_EGRESS_PROXY` for external provider/model/link requests. This is a network-security setting, not an API key. It must point to the approved public-egress proxy; the app disables ambient proxy variables and blocks redirects.

## 2. Add GitHub Actions secrets

In the GitHub repository:

1. Open **Settings → Secrets and variables → Actions**.
2. Under **Repository secrets**, add the values below. Never add them as repository variables.
3. Use the exact names (case-sensitive in the workflow expressions):

   - `OPENALEX_API_KEY`
   - `OPENALEX_MAILTO`
   - `CROSSREF_MAILTO`
   - `SEMANTIC_SCHOLAR_API_KEY`
   - `SYCO_PUBLIC_EGRESS_PROXY` (required by the live benchmark and secure provider transport; the benchmark also has Tailscale OIDC prerequisites)

4. The existing `.github/workflows/provider-key-check.yml` workflow checks OpenAlex and Crossref. Run it manually from **Actions → Provider key check → Run workflow** after adding the OpenAlex key and contact e-mails.
5. The large-corpus retrieval workflow has a separate Semantic Scholar preflight. It requires the Semantic Scholar key and the approved proxy, honours `Retry-After`, retries transient 429/5xx/network failures and fails immediately for 401/403.

GitHub does not reveal stored secret values after saving. A successful preflight is the verification signal; do not attempt to print or retrieve secret contents.

## 3. Configure a local developer environment

Copy `.env.example` to an untracked `.env` in the repository root and fill only the values you have. Confirm `.env` is ignored by Git before adding secrets. Keep the approved `SYCO_PUBLIC_EGRESS_PROXY` value in this local file only.

### How `.env` reaches each process

`.env` is read by `app.py` (Streamlit), `scripts/run_project_monitor.py` (the daily launchd monitor), the `sycophancy-search` and `sycophancy-link-audit` command-line entry points (`python -m sycophancy_search.cli ...`) and `scripts/ops/live_provider_smoke.py`. Values already exported in the shell win over `.env`. Before 2026-12-15 the command-line entry points did **not** read `.env`, so a correctly written proxy never reached them and every provider request failed with `SecureEgressError`.

Code that imports the package directly (for example `PYTHONPATH="$PWD/src" python -c "..."` or a notebook) does **not** read `.env`. Either call `sycophancy_search.runtime_config.load_local_env()` first, or export the file into the shell:

```bash
set -a; source .env; set +a
```

Write the proxy line with the exact name, no spaces around `=`, no credentials, no path, query or fragment:

```
SYCO_PUBLIC_EGRESS_PROXY=http://<approved proxy host>:<port>
```

An exported empty value (`export SYCO_PUBLIC_EGRESS_PROXY=`) takes precedence over `.env` and blocks requests; `unset SYCO_PUBLIC_EGRESS_PROXY` removes it.

### Check the proxy setting without revealing it

```bash
cd ~/Project
PYTHONPATH="$PWD/src" python -m sycophancy_search.cli egress-check
```

It prints JSON with only names, presence, emptiness and validity (never the value), whether `.env` exists and defines the variable, any similarly named variables that are being ignored (for example `YCO_PUBLIC_EGRESS_PROXY`), and hints. Exit code 0 means the process sees a valid proxy; 2 means requests will fail closed.

The ordinary application can run OpenAlex, Crossref, Semantic Scholar, arXiv and Europe PMC without every optional credential. Missing optional credentials must be shown as reduced access/quota, not misreported as provider failure. The full real-corpus benchmark deliberately requires authenticated Semantic Scholar access.

### When the proxy itself refuses a provider

`ALLOWED_PROVIDER_HOSTS` in the application is only half of the allowlist; the
operator's Squid policy must also allow each provider host. A request the proxy
refuses shows up as `ProviderRequestError: ... (ProxyError)` and, with curl, as
`CONNECT tunnel failed, response 403`. On the Mac that runs Squid, this adds
Europe PMC (`www.ebi.ac.uk`) to the same Squid acl that already allows Crossref,
reloads Squid and runs the validation checks in one go:

```bash
cd ~/Project
bash scripts/ops/allow_europe_pmc_in_squid.sh              # asks once before editing
bash scripts/ops/allow_europe_pmc_in_squid.sh --check-only # validation only, edits nothing
```

It backs up the settings file, rejects the edit if `squid -k parse` reports a new
error, never prints the proxy value, and confirms that an unlisted site is still
refused so the allowlist is not opened.

### Run the causal evidence workflow (hypertension and stroke)

```bash
cd ~/Project
python scripts/ops/causal_evidence_run.py
```

It searches Crossref and Europe PMC live (fresh cache) with one query per
relationship, then, only if `RESEARCH_LLM_ENDPOINT`, `RESEARCH_LLM_API_KEY` and
`RESEARCH_LLM_MODEL` point at a working public HTTPS model endpoint that Squid
also allows, extracts and Gatekeeper-reviews quote-validated claims from the
abstracts. Without a model every relationship abstains and only lexical triage
sentences are listed, labelled as not evidence. Mediation is reported only from
quotes that state mediation themselves. The full report is written to
`outputs/causal_hypertension_stroke.json` (git-ignored).

#### Using a Claude subscription instead of an API key

If no `RESEARCH_LLM_*` endpoint is set, the run uses the Claude Code program
(`claude -p`) with `CLAUDE_CODE_OAUTH_TOKEN` (made with `claude setup-token`,
kept in the shell or `.env`, never in Git). Without that variable it uses the
subscription login Claude Code already saved on the computer, when
`claude auth status` reports one (an API-key login is not used). The saved
browser login usually cannot be used through Squid, because it refreshes itself
at `platform.claude.com`, which Squid does not allow. The one-command helper
makes a long-lived token instead (about a year, only `api.anthropic.com` needed),
saves it only to the git-ignored `.env` with permissions 600, then runs the
workflow:

```bash
bash scripts/ops/run_causal_with_claude.sh             # first time, or any later run
bash scripts/ops/run_causal_with_claude.sh --new-token # replace a token that stopped working
```

When a Claude Code call fails, the summary prints a short excerpt of the error
with tokens, bearer values and URL credentials removed. The child process gets only the
token, `PATH`, `HOME` and the Squid proxy; it runs with every tool disabled and
no `ANTHROPIC_API_KEY`. Squid must allow `api.anthropic.com`:

```bash
bash scripts/ops/allow_europe_pmc_in_squid.sh --host api.anthropic.com
python scripts/ops/causal_evidence_run.py
```

Usage control ("rollover"): a subscription's remaining percentage cannot be
read from the command line, so each run has a call budget
(`--max-model-calls`, default 60) and stops cleanly the moment Claude reports a
usage or rate limit. Every answer is saved in `outputs/causal_model_cache.jsonl`
(no token is stored), so running the same command again later resumes where it
stopped and finished papers cost nothing. The report's `model_usage` block shows
calls, budget used and tokens, and `handoff` says `PAUSED_AT_LIMIT` when a
limit stopped the run.

### One file to run everything

From the repository root on macOS, `bash formidable.sh` shows a short menu (or double-click
`Formidable.command` in Finder). Windows users with Git for Windows can double-click
`formidable.cmd`. Options skip the menu: `--run` (update, check, run the review and resume where
it paused), `--check` (everything except the review), `--new-token`, `--from-clipboard` and
`--no-update`. The launcher stops before any network step if `SYCO_PUBLIC_EGRESS_PROXY` is
missing or invalid, and never prints the proxy value or a token.

## 4. Safe verification

- Run **Provider key check** for OpenAlex/Crossref.
- Run the authenticated Semantic Scholar preflight through the dedicated benchmark workflow when the account is not being used by another study.
- Run a small live application-path smoke query with the approved proxy configured: `python scripts/ops/live_provider_smoke.py --output live-provider-smoke.json`. It checks Crossref and Europe PMC for `hypertension AND stroke` through the real provider transport with an empty cache, and reports reachability, HTTP status, record count, DOI/PMID and abstract coverage and provenance fields. It makes no request when the proxy is missing or malformed. PubMed has no adapter yet and is reported as `NOT_IMPLEMENTED`. Confirm per-provider diagnostics show success/cache-hit/zero-results separately from errors.
- Confirm diagnostics, URLs, exception messages, artifacts and workflow logs contain no key, e-mail, proxy credential or authorization header.
- Keep benchmark requests serialized: Semantic Scholar requests are paced at one request per second in-process, and the large-corpus workflow serializes runs to protect the account-wide quota.

## 5. Credentials not to create yet

The new Datasets, Journals, Patents/IP and Verifiable Primary Sources facets do not yet have live provider adapters wired into `providers.py`. Do not create or pay for credentials for candidate sources until the connector and source terms are selected, the official API is verified, its host is allowlisted, and a mocked plus live preflight exists. The future connector plan must explicitly distinguish free public endpoints, free keys with quotas, paid/licensed access and sources that permit only manual/web access.

## 6. Extended research sources (research-source expansion)

Names are final: they match the transport's credential profiles (`src/sycophancy_search/providers.py`) and the registry. Store every one as a **repository secret** (Settings → Secrets and variables → Actions → New repository secret), never as a variable, and never paste a value into a terminal command, chat, issue or PR. For the Mac, put them in the repository's `.env` file with a text editor.

| Secret | Source | Required? | How to get it |
|---|---|---|---|
| `CORE_API_KEY` | CORE API v3 | Required for CORE | Register for a free API key on core.ac.uk (Services → API); the key arrives by e-mail. |
| `EPO_OPS_CONSUMER_KEY` and `EPO_OPS_CONSUMER_SECRET` | EPO Open Patent Services | Required for EPO OPS | Register at developers.epo.org, create an app for OPS (the free non-paying tier), copy its Consumer Key and Consumer Secret. The app exchanges them for a short-lived token; neither is ever sent anywhere except ops.epo.org. |
| `LENS_API_TOKEN` | Lens.org Patent API | Required; access needs Lens's approval | Sign in at lens.org, request Patent API access (non-commercial or trial) under your account's API/subscriptions page, then create a token once approved. |
| `OPENCORPORATES_API_TOKEN` | OpenCorporates | Required; access needs OpenCorporates' approval | Apply for an API account on opencorporates.com (free accounts are granted to open-data and public-benefit projects). |
| `GOVINFO_API_KEY` | GovInfo (GPO) | Optional | Get a free api.data.gov key (api.data.gov → Sign up). Without it the adapter uses the shared `DEMO_KEY`, which has a very low rate limit. |
| `SEC_EDGAR_USER_AGENT` | SEC EDGAR | Required for EDGAR | Not a registration: SEC's fair-access policy requires a declared identity. Use the form `Formidable research prototype <contact e-mail>`. Stored as a secret because it holds a contact address. |
| `COURTLISTENER_API_TOKEN` | CourtListener | Required for CourtListener | Create a free account on courtlistener.com and copy the token from your profile's API page. |
| `MUCKROCK_API_TOKEN` | MuckRock | Needed: the API answered an anonymous request with HTTP 401 on 2026-12-17 | Sign in to a free MuckRock account and get an API token as MuckRock's API documentation (muckrock.com/api) describes. Not yet tested with a real token. |
| `USPTO_ODP_API_KEY` | USPTO Open Data Portal | Required for ODP | See `docs/PATENT_DATA_SOURCES.md` §6 (MyUSPTO account with identity verification). |
| `SEMANTIC_SCHOLAR_API_KEY`, `OPENALEX_API_KEY`, `NCBI_API_KEY` | existing | Optional | As in §1. |

No key is needed for OpenAlex, Crossref, arXiv, Europe PMC, PubMed, Wikidata (entity resolution only), Federal Register, ClinicalTrials.gov, Chronicling America (loc.gov), Internet Archive search, DocumentCloud public search or MuckRock public requests.

Sources that are **not** set up as API providers, by design: Google Scholar, JSTOR, Scopus, Web of Science, Consensus and Elicit (restricted; recorded only), and the web-only sources listed as `POLICY_BLOCKED` in `docs/RESEARCH_SOURCE_INVENTORY.md` (never scraped). Wikipedia is excluded by policy and is not a research provider; Wikidata is used only to resolve entity names.

The research-source acceptance workflow passes these secrets only to trusted runs on `main` (push, the daily schedule, or a manual run on `main`), never to a pull-request job or a run on another branch. Its report shows each one as "set" or "not set". See `docs/RESEARCH_EGRESS_RUNBOOK.md` for the run modes and for what each status means.

## Current status boundary

This file documents the required names and setup procedure. It does not assert that any GitHub secret is currently populated or accepted. The GitHub connection used for repository work cannot read or write repository Actions secret values. A maintainer must add the secret values in GitHub Settings; verification is performed by the existing preflight workflows.
