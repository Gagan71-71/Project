# Facet adapter fixtures

These JSON files are **synthetic**. They are shaped after each provider's published
response format (DataCite JSON:API `/dois`, Zenodo `/api/records`, DOAJ v4
`/api/search/journals`, Crossref `/journals`, OpenAlex `/sources`, PatentsView
PatentSearch `/api/v1/patent/`, USPTO Open Data Portal patent file wrapper
search `/api/v1/patent/applications/search` (`uspto_odp_search.json`), Federal Register `/api/v1/documents.json`,
ClinicalTrials.gov `/api/v2/studies`, CourtListener `/api/rest/v4/search/`).
Titles, people and identifiers are invented test values; the two ISSNs are real checksum-valid numbers used only to exercise ISSN validation.

They exercise mapping, unknown-state handling and safety rules. They are not
live captures and passing tests on them is **not** live provider acceptance.
Live acceptance runs only through the secure egress path
(`.github/workflows/facet-provider-live-smoke.yml`).
