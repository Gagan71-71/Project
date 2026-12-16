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

The ordinary application can run OpenAlex, Crossref, Semantic Scholar, arXiv and Europe PMC without every optional credential. Missing optional credentials must be shown as reduced access/quota, not misreported as provider failure. The full real-corpus benchmark deliberately requires authenticated Semantic Scholar access.

## 4. Safe verification

- Run **Provider key check** for OpenAlex/Crossref.
- Run the authenticated Semantic Scholar preflight through the dedicated benchmark workflow when the account is not being used by another study.
- Run a small live application-path smoke query with the approved proxy configured. Confirm per-provider diagnostics show success/cache-hit/zero-results separately from errors.
- Confirm diagnostics, URLs, exception messages, artifacts and workflow logs contain no key, e-mail, proxy credential or authorization header.
- Keep benchmark requests serialized: Semantic Scholar requests are paced at one request per second in-process, and the large-corpus workflow serializes runs to protect the account-wide quota.

## 5. Credentials not to create yet

The new Datasets, Journals, Patents/IP and Verifiable Primary Sources facets do not yet have live provider adapters wired into `providers.py`. Do not create or pay for credentials for candidate sources until the connector and source terms are selected, the official API is verified, its host is allowlisted, and a mocked plus live preflight exists. The future connector plan must explicitly distinguish free public endpoints, free keys with quotas, paid/licensed access and sources that permit only manual/web access.

## Current status boundary

This file documents the required names and setup procedure. It does not assert that any GitHub secret is currently populated or accepted. The GitHub connection used for repository work cannot read or write repository Actions secret values. A maintainer must add the secret values in GitHub Settings; verification is performed by the existing preflight workflows.
