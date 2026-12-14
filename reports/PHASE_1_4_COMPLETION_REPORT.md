# Phase 1.4 — Access-aware evidence and research currency completion report

**Release:** Research Intelligence Workspace Phase 1.4  
**Package version:** `2.6.5.dev4`  
**Base:** independently audited Phase 1.3.1 release source  
**Scope:** implement the user's requested full-text access resolver, access-aware paper assessment, hierarchical multi-document evidence extraction, evidence-grounded model synthesis and research currency monitoring.

## 1. Requirements and implementation

| Requirement | Implementation | Evidence |
|---|---|---|
| Distinguish metadata, abstract and full-text access | `access_resolver.py` returns `METADATA_ONLY`, `ABSTRACT_ONLY`, `FULL_TEXT_LOCATION_FOUND` | Provider-contract tests |
| Find lawful accessible versions | OpenAlex locations, Crossref metadata, Europe PMC OA metadata and optional DOI-specific Unpaywall | Mocked provider tests; official API contracts documented |
| Do not confuse listed full text with read full text | Resolver sets `full_text_read=false`; license clearance remains `NOT_ESTABLISHED` | Assertions in tests and UI warning |
| Keep relevance separate from evidence/methodological quality | Ranker adds access level, discovery basis/confidence and `NOT_ASSESSED` methodology state when only metadata/abstract is available | Ranking regression tests |
| Multi-document map/reduce | Each PDF mapped independently, then consolidated into an evidence register | PDF tests across multiple generated files |
| Page coverage and unreadable pages | Per-page readable status, coverage ratio, OCR warnings and page-level references | PDF tests and output schema |
| Exact source evidence | Verbatim candidate passages, page and stable evidence IDs | Assertions in tests |
| Optional AI synthesis | Model output constrained to supplied evidence IDs and exact quotations | Adversarial mocked model test rejects invalid IDs and altered quotes |
| Publication status monitoring | Crossref `update-to` and OpenAlex retraction/update metadata | Mocked API tests |
| Scheduled checks | Daily project runner checks up to 50 saved DOI records per project per run | Integration/source test |
| UI integration | New Access & Evidence page; access status in paper cards; Research Map currency report | App AST integration tests; interactive UI not run |

## 2. User-visible behaviour

### Paper access
A researcher can supply a title or DOI and receive available bibliographic metadata, provider sources and known repository/publisher locations. Links are rendered through the existing external URL validator. The application does not bypass login screens, paywalls or authentication. A discovered OA location is not proof the document was downloaded, read completely or can be redistributed.

### Discovery ranking
Topical discovery relevance is kept separate from content completeness and methodological assessment. Abstract-only and metadata-only records have explicit low-information discovery labels and a methodological status of `NOT_ASSESSED`. Missing full text is not interpreted as a low-quality study.

### Multi-document evidence
A researcher can upload multiple PDFs, specify what to find, and receive per-document page coverage, unreadable-page flags and exact candidate passages. The first-stage retrieval is lexical. It does not guarantee semantic recall or exhaustive detection. The optional model synthesis cannot cite unknown evidence IDs or fabricate quotations that do not occur in the candidate register.

### Currency monitoring
A researcher can run DOI checks from the Research Map. Scheduled monitoring includes bounded checks for saved DOI records. Crossref update relationships and OpenAlex retraction metadata are surfaced with provider provenance. A signal requires confirmation against the official publisher notice. Absence of a signal is not proof of no correction, retraction or expression of concern.

## 3. Test evidence

- `python -m compileall -q app.py api_server.py mcp_server.py src scripts tests`: passed.
- `bash -n RUN_RESEARCH_WORKSPACE.command scripts/install_daily_monitor_macos.sh scripts/uninstall_daily_monitor_macos.sh`: passed.
- `pytest -q`: **357 passed**.
- `pip wheel --no-deps --no-build-isolation`: package wheel built successfully before the final two test-only additions; package version `2.6.5.dev4`.
- New tests include DOI parsing, mocked OpenAlex/Crossref/Europe PMC and Unpaywall contracts, OA location handling, metadata-only state, map/reduce page provenance, coverage, no automatic contradiction inference, quote/ID validation, correction signals and ranking/access separation.

## 4. External validation attempted but blocked

Direct requests to OpenAlex, Crossref and Europe PMC were attempted from this environment. All failed because outbound DNS resolution could not resolve their hostnames. Streamlit is not installed in this environment. Therefore:

- Live scholarly API calls are **not validated** here; provider tests use deterministic mocks.
- Interactive Streamlit UI and browser workflows are **not validated** here; source compilation and UI integration checks passed.
- Native macOS and Windows launchers are **not validated** here.
- Real-world semantic recall on a diverse corpus and scientific correctness of model synthesis are **not established**.
- Real publisher notice coverage is not complete; Crossref/OpenAlex metadata cannot guarantee detection of every publisher correction or expression of concern.

## 5. Remaining external validation / limitations

1. Run the app on a network-enabled macOS and Windows environment and test interactive workflows.
2. Run live provider checks using known OA, paywalled, corrected and retracted DOI records.
3. Test real PDFs with varied layouts, scans, multi-column text, tables, figures and supplementary materials.
4. Evaluate candidate evidence recall against manually annotated multi-document corpora.
5. Evaluate model-generated synthesis with blinded subject-matter reviewers.
6. Add publisher-specific notice feeds where the publisher provides a documented feed/API and access rights permit it.

These are external validation and data-coverage limitations, not unimplemented local feature entry points.

## 6. Official technical references used

- OpenAlex Locations: https://help.openalex.org/data/locations/
- OpenAlex Open Access: https://help.openalex.org/data/works/open-access/
- OpenAlex API: https://help.openalex.org/api/
- Unpaywall API: https://unpaywall.org/api (DOI-specific endpoint; search endpoint retired 18 September 2026)
- Europe PMC REST service: https://dev.europepmc.org/RestfulWebService
- Crossref REST API documentation: https://www.crossref.org/documentation/retrieve-metadata/rest-api/
