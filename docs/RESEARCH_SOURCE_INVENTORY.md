# Research source inventory

Generated from `src/sycophancy_search/research_source_registry.v1.json` by
`python -m sycophancy_search.source_registry inventory`. Do not edit by hand.

Built from the source list in the project owner's 2026-12-16 directive; the PDF Research_IP_and_Primary_Sources_Directory.pdf was not available to this change.

OpenAlex is the primary validation baseline. Every other source is supplemental.
Live acceptance status is the last result recorded in the registry; the acceptance
workflow reports each run separately and never folds providers into one percentage.

## A. Scholarly and article sources

| Source | Access | Auth | Credentials (names only) | Egress hosts | Adapter | Live status | Notes |
|---|---|---|---|---|---|---|---|
| [Crossref REST API](https://api.crossref.org/swagger-ui/index.html) | Official public API | none (polite pool via mailto) | none | `api.crossref.org` | articles / Crossref | PASS | none |
| [Europe PMC REST API](https://europepmc.org/RestfulWebService) | Official public API | none | none | `www.ebi.ac.uk` | articles / Europe PMC | FAIL | Issue #191: HTTP 503 seen through the Mac tunnel while Crossref answered 200. |
| [OpenAlex](https://help.openalex.org/api) | Official public API | none_or_optional_key | OPENALEX_API_KEY (optional) | `api.openalex.org` | articles / OpenAlex | PASS | Primary validation baseline for research acceptance. |
| [PubMed / NCBI E-utilities](https://www.ncbi.nlm.nih.gov/books/NBK25497/) | Official public API | api_key_param (optional) | NCBI_API_KEY (optional) | `eutils.ncbi.nlm.nih.gov` | articles / PubMed | PASS | none |
| [Wikidata API](https://www.wikidata.org/wiki/Wikidata:Data_access) | Official public API | none | none | `www.wikidata.org` | articles / Wikidata | PASS | Discovery only; never evidence on its own. |
| [Wikipedia (MediaWiki Action API)](https://www.mediawiki.org/wiki/API:Search) | Official public API | none | none | `en.wikipedia.org` | articles / Wikipedia | PASS | Tertiary source; discovery only. |
| [arXiv API](https://info.arxiv.org/help/api/index.html) | Official public API | none | none | `export.arxiv.org` | articles / arXiv | PASS | none |
| [CORE API v3](https://api.core.ac.uk/docs/v3) | Free API with registration or key | bearer_token | `CORE_API_KEY` | `api.core.ac.uk` | articles / CORE | BLOCKED_CREDENTIAL | Repository copies are never treated as the version of record. |
| [Semantic Scholar Academic Graph API](https://www.semanticscholar.org/product/api) | Free API with registration or key | api_key_header (optional) | SEMANTIC_SCHOLAR_API_KEY (optional) | `api.semanticscholar.org` | articles / Semantic Scholar | FAIL | none |

## B. Patent and IP sources

| Source | Access | Auth | Credentials (names only) | Egress hosts | Adapter | Live status | Notes |
|---|---|---|---|---|---|---|---|
| [EPO Open Patent Services (OPS) v3.2](https://www.epo.org/en/searching-for-patents/data/web-services/ops) | Free API with registration or key | oauth2_client_credentials | `EPO_OPS_CONSUMER_KEY`, `EPO_OPS_CONSUMER_SECRET` | `ops.epo.org` | patents_ip / EPO OPS | BLOCKED_CREDENTIAL | Registration at the EPO developer portal gives the consumer key and secret. |
| [USPTO Open Data Portal (patent file wrapper API)](https://data.uspto.gov/apis/getting-started) | Free API with registration or key | api_key_header | `USPTO_ODP_API_KEY` | `api.uspto.gov` | patents_ip / USPTO Open Data Portal | BLOCKED_CREDENTIAL | Drawings, claims and assignments are separate ODP datasets and are not fetched by the search adapter. |
| [Lens.org Patent API](https://docs.api.lens.org/) | Free limited or research-use access | bearer_token | `LENS_API_TOKEN` | `api.lens.org` | patents_ip / Lens.org Patents | BLOCKED_ACCESS_APPROVAL | Needs an approved access request; the scholarly API (api.lens.org/scholarly/search) uses the same token type but is a separate grant. |
| [OpenCorporates API v0.4](https://api.opencorporates.com/documentation/API-Reference) | Free limited or research-use access | api_token_header | `OPENCORPORATES_API_TOKEN` | `api.opencorporates.com` | patents_ip / OpenCorporates | BLOCKED_ACCESS_APPROVAL | Used to resolve applicants/assignees to registered companies; never asserts patent ownership. |
| [EUIPO DesignView / TMview](https://www.tmdn.org/tmdsview-web/) | Web-only manual lookup | n/a | none | none | none | MANUAL_ONLY | Web lookup; not scraped. |
| [FreePatentsOnline](https://www.freepatentsonline.com) | Web-only manual lookup | n/a | none | none | none | MANUAL_ONLY | Third-party web mirror of patent documents; no API; not scraped. |
| [Google Patents](https://patents.google.com) | Web-only manual lookup | n/a | none | none | none | MANUAL_ONLY | No public search API; not scraped. The BigQuery public patents dataset is a separate, billed Google Cloud product and is not used. |
| [USPTO Trademark Search / TSDR](https://tmsearch.uspto.gov) | Web-only manual lookup | n/a | none | none | none | MANUAL_ONLY | Trademark search is web-only. TSDR has a keyed status API by serial number, not integrated here. |
| [WIPO Global Brand Database / Global Design Database](https://branddb.wipo.int) | Web-only manual lookup | n/a | none | none | none | MANUAL_ONLY | No free public API used here; not scraped. |
| [USPTO PatentsView PatentSearch API](https://patentsview.org) | Restricted or unavailable | api_key_header | `PATENTSVIEW_API_KEY` | `search.patentsview.org` | patents_ip / USPTO PatentsView | BLOCKED_ACCESS_APPROVAL | Paused by USPTO since 2026-03-20; reported as provider_paused, never as zero results. |

## C. Primary sources

| Source | Access | Auth | Credentials (names only) | Egress hosts | Adapter | Live status | Notes |
|---|---|---|---|---|---|---|---|
| [Chronicling America via the loc.gov API](https://www.loc.gov/apis/json-and-yaml/) | Official public API | none | none | `www.loc.gov` | primary_sources / Chronicling America (Library of Congress) | PARTIAL | none |
| [ClinicalTrials.gov API v2](https://clinicaltrials.gov/data-api/api) | Official public API | none | none | `clinicaltrials.gov` | primary_sources / ClinicalTrials.gov | PASS | none |
| [DocumentCloud API](https://www.documentcloud.org/help/api/) | Official public API | none for public search (account token optional) | none | `api.www.documentcloud.org` | primary_sources / DocumentCloud | PASS | Uploaded by newsrooms and researchers; the stated source is the uploader's claim. |
| [Federal Register API](https://www.federalregister.gov/developers/documentation/api/v1) | Official public API | none | none | `www.federalregister.gov` | primary_sources / Federal Register | PASS | none |
| [Internet Archive (advanced search and metadata APIs)](https://archive.org/developers/) | Official public API | none | none | `archive.org` | primary_sources / Internet Archive | PASS | File downloads redirect to per-item data nodes (ia*.us.archive.org) that cannot be listed exactly, so downloads are not allowed through egress; search and metadata only. |
| [SEC EDGAR (data.sec.gov submissions API)](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) | Official public API | declared_user_agent (fair access) | `SEC_EDGAR_USER_AGENT` | `www.sec.gov`, `data.sec.gov` | primary_sources / SEC EDGAR | BLOCKED_CREDENTIAL | Full-text search is a web UI (efts) and is not used. SEC_EDGAR_USER_AGENT is a contact string, stored as a secret so it never appears in logs. |
| [CourtListener REST API v4](https://www.courtlistener.com/help/api/rest/) | Free API with registration or key | token_header | COURTLISTENER_API_TOKEN (optional) | `www.courtlistener.com` | primary_sources / CourtListener | BLOCKED_CREDENTIAL | Free Law Project archive, not the issuing court (mirror). Anonymous v4 search answered HTTP 401 in the 2026-12-17 cloud run; set COURTLISTENER_API_TOKEN. |
| [GovInfo API (U.S. GPO)](https://api.govinfo.gov/docs/) | Free API with registration or key | api_key_header (api.data.gov; DEMO_KEY fallback) | GOVINFO_API_KEY (optional) | `api.govinfo.gov` | primary_sources / GovInfo | PASS | none |
| [MuckRock API](https://www.muckrock.com/api/) | Free API with registration or key | token_header (Authorization: Token) | MUCKROCK_API_TOKEN (optional) | `www.muckrock.com` | primary_sources / MuckRock | BLOCKED_CREDENTIAL | Endpoint path and filter to be confirmed by the first live run; MuckRock announced a newer API version. Anonymous API request answered HTTP 401 in the 2026-12-17 cloud run; a token is sent when MUCKROCK_API_TOKEN is set. |
| [CIA FOIA Electronic Reading Room](https://www.cia.gov/readingroom/) | Web-only manual lookup | n/a | none | none | none | MANUAL_ONLY | Official agency release site; no public API; not scraped. |
| [FBI Records: The Vault](https://vault.fbi.gov) | Web-only manual lookup | n/a | none | none | none | MANUAL_ONLY | Official; no API; not scraped. |
| [National Security Archive (GWU)](https://nsarchive.gwu.edu) | Web-only manual lookup | n/a | none | none | none | MANUAL_ONLY | Independent non-governmental archive of declassified records (third-party). No API; not scraped. |
| [The Black Vault](https://www.theblackvault.com) | Web-only manual lookup | n/a | none | none | none | MANUAL_ONLY | Private third-party archive of FOIA releases; never treated as the official record. No API; not scraped. |

## D. Restricted sources (recorded, never used as free providers)

| Source | Access | Auth | Credentials (names only) | Egress hosts | Adapter | Live status | Notes |
|---|---|---|---|---|---|---|---|
| [Consensus](https://consensus.app) | Restricted or unavailable | commercial | none | none | none | RESTRICTED | Commercial AI search product; no free research API used. |
| [Elicit](https://elicit.com) | Restricted or unavailable | commercial | none | none | none | RESTRICTED | Commercial AI research assistant; no free research API used. |
| [Google Scholar](https://scholar.google.com) | Restricted or unavailable | n/a | none | none | none | RESTRICTED | No public API; automated querying is not permitted. Not scraped, not in egress. |
| [JSTOR](https://www.jstor.org) | Restricted or unavailable | institutional | none | none | none | RESTRICTED | Subscription; no free API. Not in egress. |
| [Scopus (Elsevier)](https://dev.elsevier.com) | Restricted or unavailable | institutional_api_key | none | none | none | RESTRICTED | Requires an institutional subscription and Elsevier API key; not a free provider. |
| [Web of Science (Clarivate)](https://developer.clarivate.com) | Restricted or unavailable | institutional_api_key | none | none | none | RESTRICTED | Subscription API; not a free provider. |

## E. Supporting facet sources already in the product

| Source | Access | Auth | Credentials (names only) | Egress hosts | Adapter | Live status | Notes |
|---|---|---|---|---|---|---|---|
| [DOAJ API](https://doaj.org/api/docs) | Official public API | none | none | `doaj.org` | journals / DOAJ | PARTIAL | none |
| [DataCite REST API](https://support.datacite.org/docs/api) | Official public API | none | none | `api.datacite.org` | datasets / DataCite | PASS | none |
| [Zenodo REST API](https://developers.zenodo.org) | Official public API | none | none | `zenodo.org` | datasets / Zenodo | PASS | none |

## Status vocabulary

- `PASS`
- `PARTIAL`
- `BLOCKED_CREDENTIAL`
- `BLOCKED_NETWORK`
- `BLOCKED_ACCESS_APPROVAL`
- `MANUAL_ONLY`
- `RESTRICTED`
- `FAIL`
- `NOT_TESTED`
