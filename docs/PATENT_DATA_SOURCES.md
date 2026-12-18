# Patent data sources (Patents / IP facet)

Status on 2026-12-16: the facet searches the **USPTO Open Data Portal (ODP)**
and keeps **PatentsView** listed as `provider_paused`. Nothing here has been
run against the live ODP API: there is no ODP key yet, and `api.uspto.gov` is
not yet on the Squid allowlist. All tests use synthetic responses.

## 1. PatentsView is paused

USPTO paused PatentsView's PatentSearch API on 2026-03-20 while PatentsView
moves into the Open Data Portal, with no relaunch date
([USPTO notice](https://www.uspto.gov/subscription-center/2026/patentsview-migrating-uspto-open-data-portal-march-20)).
`search.patentsview.org` no longer resolves. `facets/patents.py` raises
`ProviderPaused` before any request, and the facet search reports
`provider_paused`. PatentsView stays registered on purpose, so the pause is
visible in the status table instead of the provider quietly disappearing.
Old PatentSearch keys (`PATENTSVIEW_API_KEY`) do not work on ODP.

## 2. The replacement: USPTO Open Data Portal

Adapter: `src/sycophancy_search/facets/uspto_odp.py`, registered in
`facets/search.py` as provider `USPTO Open Data Portal` (searched first).

| Item | Value used | Verified? |
|---|---|---|
| Host | `api.uspto.gov` | Yes, by three independent descriptions (see sources) |
| Search endpoint | `GET /api/v1/patent/applications/search` (POST also exists) | Yes |
| Query parameters | `q`, `offset`, `limit` (also `sort`, `fields`, `filters`, `rangeFilters`, `facets`, not used) | Yes |
| Auth header | `X-API-KEY` (HTTP header names are case-insensitive; some sources write `x-api-key`) | Yes |
| Key requirement | A key is required for every ODP API call | Yes |
| Response records | `patentFileWrapperDataBag`, one entry per application, `applicationNumberText` plus nested `applicationMetaData` | Partly: the bag name and the `applicationMetaData.*` field paths are confirmed; no complete official sample response could be read |
| Result count | `count` (some sources say `totalNumFound`) | No: sources disagree, so the adapter accepts either |
| Field names used inside `applicationMetaData` | `inventionTitle`, `filingDate`, `grantDate`, `patentNumber`, `earliestPublicationNumber`, `earliestPublicationDate`, `applicationStatusDescriptionText`, `applicationStatusCode`, `applicationStatusDate`, `applicationTypeLabelName`, `inventorBag`, `applicantBag`, `firstInventorName`, `firstApplicantName`, `cpcClassificationBag`, `publicationCategoryBag`, `effectiveFilingDate` | Partly: `patentNumber`, `filingDate`, `grantDate`, `applicationTypeCode`, `inventorBag.inventorNameText`, `applicationStatusDescriptionText`, `applicantBag` are confirmed; the rest follow USPTO's naming pattern and are read only if present |
| Continuity | `parentContinuityBag` / `childContinuityBag` with `parentApplicationNumberText`, `childApplicationNumberText`, `claimParentageTypeCodeDescriptionText` | No: field names not confirmed; read only if present, otherwise the record says no continuity was returned |
| Rate limits | Not published in anything we could read. A third-party connector documents 100 calls per 60 s and says USPTO may throttle by volume | No |
| Page size | Default 25; maximum not stated | Partly; the adapter caps `limit` at 50 (the app's own slider maximum) |
| Behaviour on no match | Not documented in what we could read (it may be a 404) | No: only a 200 with an empty bag is reported as `zero_results`; a 404 is reported as `error` |

What "verified" means here: `data.uspto.gov` is a JavaScript application, so
its own pages (Getting Started, the Swagger UI, the data dictionary
`patent-data-schema.json`) returned only an empty shell to the reader used on
2026-12-16, and direct requests to `data.uspto.gov` are refused by this
environment's proxy. The rows above were checked against these readable
sources, read on 2026-12-16:

- data.gov catalog, ODP Patent File Wrapper API: https://catalog.data.gov/dataset/open-data-portal-odp-patent-file-wrapper-pfw-api-search-application-data-continuity-docume (endpoint list, daily refresh, links to the Swagger UI and the data dictionary)
- data.gov catalog, ODP API version 2.3: https://catalog.data.gov/dataset/open-data-portal-odp-api-version-2-3 ("You must get an API Key to use the ODP API")
- Microsoft Power Platform USPTO connector reference: https://learn.microsoft.com/en-us/connectors/uspatenttrademarkoff/ (`x-api-key` header, `GET /applications/search` parameters, throttling note)
- apis.io USPTO Application API (OpenAPI copy): https://apis.io/apis/uspto-gov/uspto-gov-application-api/ (server `https://api.uspto.gov`, `X-API-KEY` header)
- pyUSPTO client source: https://pyuspto.readthedocs.io/en/v0.2.1/_modules/pyUSPTO/clients/patent_data.html (base `https://api.uspto.gov`, path `api/v1/patent/applications/search`, GET by default, `patent_file_wrapper_data_bag`)
- uspto_odp client docs: https://kenneththompson.github.io/uspto_odp/endpoints/patent-applications/search/ (paths, `patentFileWrapperDataBag`, `applicationMetaData.patentNumber` / `grantDate` / `filingDate` field paths)
- JETRO summary of the USPTO notice (2026-05-06): https://www.jetro.go.jp/ext_images/_Ipnews/us/2026/20260506-2.pdf (USPTO.gov account required for all ODP use from 2026-06-18; API keys need an ID.me-verified account)

Official pages to re-check once someone can open them in a browser:
https://data.uspto.gov/apis (Getting Started), https://data.uspto.gov/apis/patent-file-wrapper/search,
https://data.uspto.gov/swagger/index.html and https://data.uspto.gov/apikey (key management).

## 3. How records are normalised

- **Identity.** Every record is identified by its application number
  (`identifiers.application_number`, digits only). A patent number is added as
  `identifiers.patent_number` (for example `US11000001`) only for a grant.
  The earliest pre-grant publication number, when given, is
  `identifiers.publication_number`.
- **Grant versus application.** `record_type` is `granted_patent` only when the
  record states both a patent number and a grant date; `patent_application`
  when it states neither; `unknown_document_status` when it states only one
  (the stated patent number is kept in `extension.reported_patent_number`).
  The application-status text (for example "Patented Case") never decides it.
  An application is never shown as granted.
- **Dates.** `dates.filed`, `dates.granted` (grants only), `dates.published`
  (earliest pre-grant publication); `dates.priority` stays empty because the
  search response does not carry foreign priority.
- **People.** Inventors from `inventorBag` (role `inventor`), applicants from
  `applicantBag` (role `applicant`); when only the first-named person is
  supplied, the entry says so.
- **Continuity.** Parent and child applications are listed in
  `extension.continuity`, marked `source_declared` and unverified, only where
  ODP returns them. No patent family is inferred (`family_id` stays empty).
- **Legal status.** `extension.legal_status` is always `unknown_not_assessed`.
  Where ODP returns an application status it is passed on in
  `extension.reported_application_status`, labelled as the status reported by
  USPTO: not a legal-status assessment (in force, lapsed, expired) and not
  legal advice.
- **Provenance.** Provider, endpoint, application number, the query sent,
  retrieval time and ODP's `requestIdentifier`.
- **Access and licence.** `metadata_only` (the search returns no abstract) and
  `licence_unknown` (no licence statement comes with the record).
- **Query.** The question is sent as plain terms: Lucene operators and field
  syntax (`: " ( ) * ?`, uppercase `AND/OR/NOT`) are stripped so a question
  cannot address fields or break the parser.

## 4. Statuses the facet reports for ODP

| Status | When |
|---|---|
| `blocked_missing_credential` | `USPTO_ODP_API_KEY` is not set. No request is made. |
| `blocked_egress_not_configured` | `SYCO_PUBLIC_EGRESS_PROXY` is not set. No request is made. |
| `blocked_egress_host_not_allowed` | Squid refused the CONNECT (403/407): `api.uspto.gov` is not on the allowlist. |
| `blocked_provider_refused` | ODP answered 401/403 (for example a wrong or revoked key). |
| `rate_limited` | ODP still answered 429 after the transport's retries. The transport waits as long as `Retry-After` says (capped at 30 s), up to 4 attempts. |
| `zero_results` | Only a real HTTP 200 whose body is well formed and has no records (count 0). |
| `success` | At least one record normalised. |
| `error` | Timeouts, other HTTP errors (including 404), non-JSON bodies, and well-formed JSON of an unexpected shape (`MalformedProviderResponse`), such as a count with no records or records with no application number or title. |
| `provider_paused` | PatentsView (not ODP), always, until USPTO relaunches PatentSearch. |

With a key, ODP working and PatentsView paused, the facet reads
`partially_available`, because one of its two providers cannot be searched.

## 5. Security

- The key is read from the environment by the transport
  (`providers._CREDENTIAL_PROFILES["uspto_odp"]`), sent only as the
  `X-API-KEY` header and only to `api.uspto.gov`. It is never put in the URL,
  never logged and never part of diagnostics; the tests check all three.
- Requests use the existing transport only (`providers._request`): fixed host
  allowlist (`FACET_PROVIDER_HOSTS` now includes `api.uspto.gov`), HTTPS on 443,
  the egress proxy, no redirects, an 8 MB response ceiling and the response
  cache.

## 6. What the owner needs to do

None of this can be done by an agent: the ODP key is tied to the owner's
identity.

1. **Get an ODP API key yourself.** Sign in at https://data.uspto.gov with a
   USPTO.gov account. Since 2026-06-18 USPTO asks for an account for all ODP
   use, and an API key needs the account to be identity-verified through
   ID.me (a non-US passport is accepted). Then create the key on the portal's
   "Manage API Key" page (https://data.uspto.gov/apikey). Keep it private.
2. **Add it as a GitHub secret** named `USPTO_ODP_API_KEY` (repository
   Settings > Secrets and variables > Actions). For local runs, put
   `USPTO_ODP_API_KEY=...` in your untracked `.env`. No workflow passes this
   secret to the app yet; whichever workflow runs live facet searches needs
   `USPTO_ODP_API_KEY: ${{ secrets.USPTO_ODP_API_KEY }}` in its `env`.
3. **Allow the host in Squid on the Mac:** add `api.uspto.gov` (exact host,
   HTTPS 443 only), as written in
   [FACET_PROVIDER_EGRESS.md](FACET_PROVIDER_EGRESS.md). Then run the
   Tailscale infrastructure smoke workflow: `facet_uspto_odp` should read
   PROVIDER_UNAVAILABLE (the route is open; the probe sends no key) and
   `facet_patentsview` stays NOT_TESTED.
4. **First live check.** Run one facet search with the key set and compare a
   few records with the portal's own pages: grant versus application, dates,
   and whether the response uses `count` or `totalNumFound` and carries the
   continuity bags. Correct the adapter if a field name differs.

## 7. Limits

- Not live-tested: field names marked "No" or "Partly" above are read only if
  present; anything missing is left empty or `unknown`, never guessed.
- ODP returns bibliographic file-wrapper data. It does not return abstracts,
  claims, citations or a family identifier from this search, so patent-to-
  article citation links (`patents.link_patent_citations_to_articles`) get no
  input from ODP.
- One page of results per search (`offset` 0, up to 50 records).
- Reported application status is USPTO's processing status, not legal status.

## 8. More patent and IP sources (research-source expansion)

| Source | Adapter | Credential | What it returns | Not returned |
|---|---|---|---|---|
| EPO Open Patent Services | `facets/patent_sources.py` `search_epo_ops` | `EPO_OPS_CONSUMER_KEY` + `EPO_OPS_CONSUMER_SECRET` (OAuth client credentials) | publication number with kind code, application number, title, applicants, inventors, IPC/CPC classes, DOCDB family id (source-declared), Espacenet link | legal status, claims, descriptions, drawings, assignments |
| Lens.org Patent API | `search_lens_patents` | `LENS_API_TOKEN` (needs Lens approval) | lens id, jurisdiction + doc number + kind, family id, applicants, inventors, classes, Lens's own reported patent status (shown as reported, not assessed) | claims, drawings, assignments |
| OpenCorporates | `search_opencorporates` | `OPENCORPORATES_API_TOKEN` (needs approval) | company registry records (jurisdiction, company number, status) | any link to patents: a company record never shows ownership of a patent |
| WIPO Global Brand/Design databases, Google Patents, USPTO trademark search, EUIPO DesignView, FreePatentsOnline | none | — | `POLICY_BLOCKED`: web-only, never scraped | — |

Every patent record keeps `legal_status = unknown_not_assessed`; the kind code decides only whether a document is labelled granted or an application publication. The acceptance harness reports patent sources as `PARTIAL` at best and lists each data type (metadata, identifiers, inventors, assignees/applicants, assignments, families, legal status, claims/descriptions, drawings, trademarks, designs, patent-literature links) separately, so a source is never accepted for drawings because its metadata works.

## 9. Patent drawing corpus: assessment (no ingestion yet)

| Source | Drawings available? | Access | Terms and limits | Decision needed |
|---|---|---|---|---|
| USPTO Open Data Portal | Yes: bulk grant/application full-text products with embedded images, and file-wrapper documents per application | API key; bulk downloads | US government data; some drawings can carry third-party notices | Owner approves which bulk product, date range and storage size |
| EPO OPS | Yes: the published-data images service returns drawing pages (TIFF/PDF) per publication | OAuth (same keys as search) | OPS fair-use charter and weekly free quota; redistribution limits apply | Owner approves use under OPS terms and a page budget |
| PatentsView | No images, and the service is paused upstream | — | — | none |
| Lens.org | Not offered through its API as far as its documentation shows (to confirm once access is approved) | Approval | Lens terms | Confirm after approval |

What exists already: the visual patent search UI and the drawing-index evaluation harness (PR #196, `docs/VISUAL_PATENT_SEARCH.md`). What is missing: an approved corpus and its terms, a reproducible ingestion script, and expert relevance labels. No labels are generated and no legal conclusion is drawn; evaluation stays `NOT_RUN` until an approved corpus and human labels exist.
