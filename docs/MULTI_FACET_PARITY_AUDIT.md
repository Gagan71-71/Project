# Multi-Facet Expansion — Baseline Architecture Audit

**Repository:** `Gagan71-71/Project`  
**Audit branch:** `main`  
**Frozen comparison branch:** `party`  
**Audit basis:** current source files and the two supplied research/IP PDFs  
**Status:** architecture inventory; not an implementation acceptance report

## Executive finding

The repository already has a substantial scholarly research pipeline. The correct expansion is to add typed source adapters and a canonical cross-facet record contract around the existing retrieval, ranking, provenance, evidence, persistence and UI mechanisms. A parallel search stack would fragment ranking and saved-map behavior and is rejected.

The current application is not yet a universal multi-facet intelligence platform. Its retrieval and ranking types remain predominantly paper-centric. The four requested new facets are not all wired through the shared pipeline, and the current saved research graph is seeded from saved papers.

## Existing mechanisms confirmed on main

| Layer | Existing implementation | Current boundary |
|---|---|---|
| Search orchestration | `src/sycophancy_search/engine.py::run_search` | Calls the configured scholarly provider registry; paper-oriented record normalization and screening |
| Provider registry | `src/sycophancy_search/providers.py::PROVIDERS` | OpenAlex, Crossref, Semantic Scholar, arXiv and Europe PMC; fixed HTTPS host allowlist, bounded responses, cache, retries, rate pacing and no redirects |
| Relevance ranking | `src/sycophancy_search/ranker.py` via engine | BM25-style lexical ranking, strict topical screening, optional local embeddings and cross-encoder |
| PRI | `model_orchestration.py::model_assisted_pri` | Generates corpus-grounded research directions from paper IDs and evidence units |
| IASR | `model_orchestration.py::model_assisted_iasr` and `intent_alignment.py` | Aligns interpretations against paper records; model scores are advisory, not calibrated |
| Dataset provenance | `dataset_provenance.py` | Provenance manifests and transformation lineage; does not itself establish truth, licensing or representativeness |
| PDF/evidence reading | `hierarchical_evidence.py` and evidence workflows imported by `app.py` | Page-aware document extraction and evidence chunking; generic CSV/Parquet, patent-claim and docket ingestion parity is not established by this audit |
| Persistence | `workspace_store.py` | Projects, saved searches, saved items, artifacts and local persistence |
| Research Map | `app.py` Research Map page and `ResearchMapStore/ResearchMapService` | Saved research graph; legacy seed path starts from a saved paper, and a typed JSON import/attach bridge now exists for normalized records. Automatic import from live facet search results and domain-specific graph edges remain outstanding |
| Access/licensing | `access_resolver.py` and `licensing/` | Scholarly paper access and reuse triage; not a universal source licence resolver |
| Egress security | `providers.py` and `secure_egress.py` | Provider-origin allowlisting, public-egress proxy, DNS validation, redirects blocked and response-size limits; new hosts must be explicitly allowlisted and tested |

## Facet parity matrix

Legend: **Present** = source implementation observed; **Partial** = related capability exists but not complete for this facet; **Missing** = no implementation found in the inspected registry/entry points; **Unverified** = requires a wider code/test inventory.

| Facet | Search adapters | Unified ranking | PRI / IASR | Native ingestion | Saved Map | Verifier / licence / restricted tab |
|---|---|---|---|---|---|---|
| Datasets | Partial | Partial | Unverified | Partial: provenance and PDF/evidence workflows; CSV/Parquet parity unverified | Partial | Partial: DOI/URL and dataset licence parity unverified |
| Articles | Present: OpenAlex, Crossref, Semantic Scholar, arXiv, Europe PMC | Present for scholarly records | Present for paper corpora | Partial: abstracts, metadata and PDF evidence | Partial: saved paper/citation graph | Partial: DOI integrity and paper access exist |
| Journals | Partial: Crossref/Europe PMC metadata overlap | Partial | Partial through paper records | Partial | Partial through saved papers | Missing dedicated DOAJ/PubMed registry and restricted-source tab |
| Patents & IP | Missing in current scholarly provider registry | Missing | Missing cross-facet adapter | Missing patent XML/claims/drawings pipeline | Missing patent/inventor/assignee graph bridge | Missing patent/application verifier and IP-specific licence disclosure |
| Verifiable Primary / Conspiracy | Missing in current scholarly provider registry | Missing | Missing cross-facet adapter | Partial generic PDF evidence capability; docket/FOIA parsers missing | Missing docket/event/agency/entity graph bridge | Missing FOIA/docket verifier and restricted-source separation |

This matrix is a code-inspection result, not a claim that no experimental code exists anywhere in uninspected branches or archives.

## Required canonical record contract

All facets should normalize into one versioned record envelope before ranking or persistence:

- `record_id`, `record_type`, `facet`, `provider`, `title`, `abstract_or_summary`, `full_text_status`
- `identifiers` (DOI, PMID/PMCID, arXiv ID, patent/application number, docket/FOIA/document ID, dataset DOI/URL)
- `people`, `organizations`, `assignees`, `inventors`, `agencies`, `venues`
- `dates`, `jurisdiction`, `classifications` (CPC/IPC and source-specific taxonomy)
- `source_url`, `access_status`, `license_status`, `license_evidence`
- `citation_edges`, `entity_edges`, `provenance`, `verification`
- `retrieval_evidence`, `facet_specific_payload`

Unknown fields must remain unknown; a missing licence, inaccessible record, zero-result query or model inference must not be silently converted into a positive assertion.

## Integration design

1. Add typed adapters to the existing provider registry and reuse its transport, cache, retry, telemetry and allowlist controls. Do not create independent network clients that bypass the current secure egress path.
2. Add schema mappers from native source records into the canonical envelope. Preserve native identifiers, original payload provenance and source-specific evidence.
3. Make the ranker facet-aware without allowing provider count, citation count, CPC guesses, graph degree or model confidence to masquerade as relevance. Keep per-facet relevance evidence and calibrate any cross-facet normalization on a shared judged pool.
4. Add PRI/IASR adapters that supply stable record IDs and extractable evidence units. Preserve abstention and evidence-ID validation. A patent or docket must not be represented as a journal paper merely to fit the current model prompt.
5. Extend ingestion by native format: CSV/Parquet datasets, JATS/XML and metadata JSON, patent XML/JSON and claims, court docket JSON/HTML, FOIA PDFs and page-level exhibits. Use parser-specific limits, provenance and malformed-input tests.
6. Extend Research Map with typed nodes and typed edges. Preserve current paper nodes and migrations; add datasets, patents, inventors, assignees, organizations, dockets, agencies, exhibits and historical events without collapsing uncertain identities.
7. Keep inaccessible/paywalled records out of the main result list. Add a separate restricted/snippet-evaluated collection with the exact accessible snippet, evaluation rationale, access route and licence caveat.
8. Use source-specific verification adapters. Registry existence, exact identifier match, landing-page reachability, access permission and licence grant are separate states.

## Source catalogue reconciliation

The supplied *Comprehensive Research, IP & Primary Source Directory* (3 pages) identifies open and restricted sources across academic literature, IP and primary archives. It includes OpenAlex, Semantic Scholar, arXiv, PMC, CORE, Crossref, DOAJ, PubMed, USPTO, PatentsView, Lens, EPO OPS, WIPO, CourtListener, MuckRock, DocumentCloud, GovInfo, CIA/FBI reading rooms, National Security Archive, Chronicling America, Internet Archive and SEC EDGAR. It also explicitly distinguishes web-only/paywalled sources such as JSTOR, Scopus and Web of Science.

The directory is a candidate-source inventory, not independent verification of current API availability, terms, quotas or licences. Each connector must be checked against its current official documentation and permitted access route before activation.

## Visual-to-patent pipeline assessment

The supplied *Gap-Proof Visual-to-Patent Research Engine* (4 pages) describes:
- OpenCV edge normalization to USPTO-style line art;
- a structured Vision LLM output for object summary, inferred internal mechanics, Patentese terms and CPC codes;
- PatentsView CPC-first retrieval and Lens citation traversal;
- a Wayback/pre-patent fallback when no published patent hits are found.

The document reports a synthetic corrugated beverage-sleeve test, edge density 0.0077 at 320×240, Pydantic schema validation and a validated example PatentsView query payload. These are prototype checks, not measured patent recall, precision, CPC accuracy or evidence of unpublished/sealed filings. Inferred internal mechanisms and CPC labels must be stored as model hypotheses with provenance and confidence, never as observed facts. A zero-hit result or Wayback absence cannot prove that an invention is unpublished or within a legal secrecy window. FCC records are a separate regulatory evidence source, not a patent disclosure oracle.

## Adversarial acceptance requirements

- Compare `party` and candidate `main` on the same fixed query set, source snapshots, judgement pool, environment and timeout budget.
- Report per-facet precision@k, recall@k against an explicit judged pool, nDCG@k, citation/identifier exact-match accuracy, abstention, restricted-tab routing accuracy, map-edge precision, latency p50/p95, provider failures and cost.
- Comparative model-output evaluation is conducted through independent, blinded LLM adjudication using ChatGPT, Claude and Gemini. New human-labelled or human-adjudicated acceptance cases are not required for the current programme. Existing published benchmark annotations may be retained for conventional benchmark metrics, with their original provenance and split definitions preserved. Blind LLM judges to system identity; no model judges its own output; results are labelled `LLM_JUDGED` (see `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`) and cannot override objective identifier checks.
- Keep the baseline ranker as an explicit ablation. Run per-facet and cross-facet ablations so recall gains cannot conceal precision loss.
- Do not promote a connector whose data terms, rate limits, API contract or security posture are unverified.
- Run at least 100 cases for each of the four new facets and at least 100 combined cases. Also retain the existing dataset suite and add dataset parity cases; universal parity requires the Datasets facet to be tested, not assumed.
- A feature that regresses a hard safety invariant (citation mismatch, licence misstatement, SSRF, cross-tenant data leakage, false evidence attribution) is rejected regardless of aggregate ranking gains.

## Current execution boundary

This audit was performed through GitHub source inspection. No local checkout, dependency installation, pytest run, live provider query, API credential test, browser journey or model-as-judge run was executed in this environment. Do not interpret this document as implementation completion or benchmark passage.


## Step 7 implementation update — shared interface bridge

A main-only implementation now provides `UnifiedResearchItem` plus adapters for the existing ranker, evidence-grounded PRI/IASR calls and persisted Research Map service. The implementation preserves native identifiers, provenance, facet labels and licence/access unknowns. It does not force native source schemas to be identical.

| Shared mechanism | Step 7 bridge | Current acceptance |
|---|---|---|
| Re-rank | `score_research_items` delegates to existing `score_papers` | Interface integrated; heterogeneous score calibration not established |
| PRI | `model_assisted_pri_items` delegates to evidence-ID constrained PRI | Adapter added; live model and facet evidence quality not validated |
| IASR | `model_assisted_iasr_items` delegates to evidence-ID constrained IASR | Adapter added; cross-facet score calibration not established |
| Saved Map | Generic typed root/child nodes preserve facet, IDs, provenance and relationship metadata | Service/persistence bridge added; Streamlit UI supports manual typed JSON import/attach; automatic live-result ingestion remains outstanding |

The adapters preserve the existing scholarly implementation and its guardrails rather than replacing it. The five facets are now representable through the common interface, but this does not mean all five have live retrieval connectors or production UI parity. See `REGRESSION_REPORT.md` for exact validation limits.


## Credential and live-provider readiness update

- The current scholarly registry supports optional `OPENALEX_API_KEY`, optional `OPENALEX_MAILTO`, optional `CROSSREF_MAILTO` (or the OpenAlex contact address), and optional `SEMANTIC_SCHOLAR_API_KEY`.
- arXiv and Europe PMC use their current public search endpoints without API keys.
- The strict provider-key workflow requires OpenAlex API key plus contact e-mail(s); the large-corpus real-retrieval workflow requires Semantic Scholar key and the approved egress proxy. The ordinary application also requires `SYCO_PUBLIC_EGRESS_PROXY` for live external requests.
- `.env.example` and `docs/PROVIDER_CREDENTIAL_SETUP.md` now list these names and safe setup/verification steps. Repository secret values cannot be read or written through the available GitHub connection; a maintainer must add them in GitHub Settings and run the preflight.
- No API credential is yet defined for the new facets because their source connectors have not been selected and wired. Do not buy or request credentials before validating official API availability, pricing/quotas, terms, permitted use and secure-host allowlisting.

## Acceptance-gap root cause

The Step 7 compatibility bridge is not a full multi-facet pipeline. It converts native records to a paper-shaped view and delegates to the legacy scholarly scorer and paper-oriented PRI/IASR functions. This preserves existing checks and IDs, but it does not provide native facet semantics. In particular:
- the current strict ranker contains AI/sycophancy-paper-specific screening and must not be treated as a calibrated dataset/patent/docket ranker;
- PRI/IASR instructions and evidence assumptions still describe papers/scholarly records, not native dataset versions, patent claims, docket filings, agency documents or archival exhibits;
- no live provider registry adapters for the four expansion facets are registered;
- dataset provenance manifests do not constitute dataset discovery, CSV/Parquet ingestion or dataset-specific evidence extraction;
- manual JSON import into Research Map does not prove live search-to-map integration;
- the current 100-topic scholarly retrieval ablation is not the required five-facet judged acceptance suite.
