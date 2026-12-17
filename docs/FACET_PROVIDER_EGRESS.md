# Research-facet providers: egress allowlist change (prepared, not applied)

> **Superseded for the host list:** the allowlist is now generated from the source registry into `config/egress/research_providers_domains.txt` and applied with `scripts/ops/configure_research_egress.sh` (see `docs/RESEARCH_EGRESS_AND_MAC_STARTUP.md`). This page is kept for its history.

Status: **written change for review. Nothing on the Mac, in Squid or in the
Tailscale policy has been changed.** Applying it is an operator action on the
egress host and needs the owner's approval.

## Why

The facet search (datasets, journals, patents, primary sources) sends every
request through the same fixed-host, proxied transport as the article search
(`src/sycophancy_search/providers.py`, `FACET_PROVIDER_HOSTS`). The Squid proxy
on the egress host must allow those hosts too; until it does, the facet search
reports each of them as blocked, and the egress check records them as refused
`provider_route` entries. Nothing is silently skipped.

## Hosts to allow (HTTPS, port 443 only)

| Host | Facet | Provider | Key needed |
|---|---|---|---|
| `api.datacite.org` | Datasets | DataCite REST API | No (may already be allowed; the link checker uses it) |
| `zenodo.org` | Datasets | Zenodo records API | No |
| `doaj.org` | Journals | DOAJ search API v4 | No |
| `api.uspto.gov` | Patents / IP | USPTO Open Data Portal API (patent file wrapper search, `facets/uspto_odp.py`), which replaces the PatentSearch API that USPTO paused on 2026-03-20 (see below) | Yes: `USPTO_ODP_API_KEY`, an ODP key from a USPTO.gov account with ID.me verification |
| `www.federalregister.gov` | Primary sources | Federal Register API | No |
| `clinicaltrials.gov` | Primary sources | ClinicalTrials.gov API v2 | No |
| `www.courtlistener.com` | Primary sources | CourtListener REST v4 | Optional: `COURTLISTENER_API_TOKEN` raises rate limits |

Crossref (`api.crossref.org`) and OpenAlex (`api.openalex.org`) are already on
the allowlist and also serve the journal facet.

## The change, in Squid syntax

Add exact host names (no leading dot, so subdomains are not opened) to the
file or `acl` line your Squid configuration already uses for research
providers. If it uses a domain list file, append:

```
api.datacite.org
zenodo.org
doaj.org
api.uspto.gov
www.federalregister.gov
clinicaltrials.gov
www.courtlistener.com
```

If it uses inline ACLs instead, the equivalent is one more `dstdomain` line on
the existing research-provider ACL name (shown here as `research_providers`;
use the name your configuration already has):

```
acl research_providers dstdomain api.datacite.org zenodo.org doaj.org api.uspto.gov www.federalregister.gov clinicaltrials.gov www.courtlistener.com
```

Leave every other rule as it is: the `CONNECT` port restriction to 443, the
private-address denials and the final `http_access deny all` stay unchanged.
Then validate and reload:

```
squid -k parse
squid -k reconfigure
```

## How to check it worked

1. Run the **Tailscale infrastructure smoke** workflow (or any workflow that
   runs `scripts/ci/verify_tailscale_egress.sh`).
2. In the step summary, each `facet_*` check in the `provider_route` layer
   should read PASS, or PROVIDER_UNAVAILABLE for the USPTO Open Data Portal
   without a key (the proxy allowed the route; the provider asked for its key).
   `facet_patentsview` reads NOT_TESTED while PatentsView is paused upstream.
3. The deny suite must still pass unchanged (17 checks), and the
   `acl_least_privilege` check must be unchanged.

## Rollback

Remove the seven lines and run `squid -k reconfigure`. The facet search then
reports these providers as blocked again; nothing else changes.

## Risk

These are public, read-only research APIs reached over HTTPS on port 443.
Opening them widens which public hosts the runner can reach through the proxy;
it does not change Tailscale reachability, the open-port policy or the private
address denials. Each host is exact, so no subdomain is opened with it.


## PatentsView paused upstream (2026-12-16)

USPTO moved PatentsView to its Open Data Portal on 2026-03-20 and paused the
PatentSearch API, with no relaunch date
([USPTO notice](https://www.uspto.gov/subscription-center/2026/patentsview-migrating-uspto-open-data-portal-march-20),
updated 2026-06-04). On 2026-12-16 Squid on the Mac answered CONNECT 503 for
`search.patentsview.org` while the other five facet hosts answered 200, which
fits a name that no longer resolves.

Until USPTO publishes a replacement search endpoint:

- `facets.patents.search_patentsview` raises `ProviderPaused` without any
  network call, and the facet search reports `provider_paused`.
- The egress check records `facet_patentsview` as `NOT_TESTED` (never `PASS`).
- The Squid allowlist swaps `search.patentsview.org` for `api.uspto.gov`, the
  host of USPTO's Open Data Portal API, and the egress check probes that route
  as `facet_uspto_odp`. Old PatentSearch keys do not carry over.

## USPTO Open Data Portal adapter (added 2026-12-16)

`src/sycophancy_search/facets/uspto_odp.py` now searches
`GET https://api.uspto.gov/api/v1/patent/applications/search` through the same
fixed-host transport. Its key comes from `USPTO_ODP_API_KEY` and is attached
only by the transport, as the `X-API-KEY` header, and only to `api.uspto.gov`
(credential profile `uspto_odp`). `api.uspto.gov` is in `FACET_PROVIDER_HOSTS`.
The patents facet tries ODP first and keeps PatentsView listed as
`provider_paused`. Details, what was verified and the owner's steps are in
[PATENT_DATA_SOURCES.md](PATENT_DATA_SOURCES.md).

Allowlist change for this adapter: **none beyond the table above.** The line
`api.uspto.gov` is already in the written change; it is still not applied
(the Squid allowlist lives on the owner's Mac). Until it is applied, the facet
reports ODP as `blocked_egress_host_not_allowed` (with a key) or
`blocked_missing_credential` (without one), never as zero results.

To re-enable once a working endpoint is confirmed, point
`PATENTSVIEW_ENDPOINT` at it, set `PATENTSVIEW_PAUSED = False`, restore the
`provider_route facet_patentsview` probe and update the allowlist.
