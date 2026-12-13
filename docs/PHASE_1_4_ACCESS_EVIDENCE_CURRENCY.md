# Phase 1.4 — Access-aware evidence, hierarchical extraction and research currency

## User-visible capabilities

### Paper Access Resolver

Given a DOI or title, checks OpenAlex, Crossref and Europe PMC. An optional email enables DOI-specific Unpaywall lookup. It returns metadata, discovered locations, host, version, OA flag and licence metadata when available.

Access states:
- `METADATA_ONLY`
- `ABSTRACT_ONLY`
- `FULL_TEXT_LOCATION_FOUND`

`FULL_TEXT_LOCATION_FOUND` means a provider lists a potentially readable location. It does not mean the application downloaded or read the paper, that every page is available, or that reuse/redistribution is licensed. The resolver never bypasses a login or paywall.

### Separate relevance from evidence completeness

Paper ranking now adds `access_level`, `evidence_completeness_status` and `methodological_assessment_status`. Metadata-only and abstract-only records receive `NOT_ASSESSED` for methodology. Their discovery relevance is not reduced simply because full text is unavailable.

### Multi-document map/reduce evidence extraction

Each PDF is processed separately. The report includes content hash, page count, readable-page count, page coverage, unreadable pages, extraction warnings, candidate passages, matched query terms and stable evidence IDs. Consolidation preserves document and page provenance.

The first-stage candidate finder is lexical/high-recall candidate generation, not a semantic recall guarantee. It can miss synonyms and implicit references. The reduce stage does not infer consensus or contradictions. Optional model synthesis is constrained to evidence IDs and exact quotations already present in the register. This validates provenance, not scientific interpretation.

### Research Currency Monitor

On-demand DOI checks query Crossref update-to metadata and OpenAlex retraction/update metadata. The scheduled project monitor includes up to 50 saved DOI checks per project per run. Provider responses, errors, timestamps and signals are retained in project artifacts.

A signal requires publisher confirmation. No signal is not proof of no correction, retraction or expression of concern. The monitor does not automatically rewrite a claim or research conclusion.

## Validation

The new test suite includes DOI normalization, mocked OpenAlex/Crossref/Europe PMC responses, explicit OA location handling, PDF map/reduce page provenance, unreadable coverage reporting, model synthesis rejection of unknown IDs and altered quotations, Crossref correction signals, and access/methodology separation in ranking.

Provider tests use deterministic mocks. Live scholarly API checks could not execute in the build environment because DNS resolution to external provider hosts failed. Streamlit is not installed in the build environment, so interactive UI execution remains outstanding.

## Official API references

- OpenAlex locations: https://help.openalex.org/data/locations/
- OpenAlex open access: https://help.openalex.org/data/works/open-access/
- OpenAlex API: https://help.openalex.org/api/
- Unpaywall DOI API: https://unpaywall.org/api
- Europe PMC REST service: https://dev.europepmc.org/RestfulWebService
- Crossref REST API documentation: https://www.crossref.org/documentation/retrieve-metadata/rest-api/
