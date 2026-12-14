# Competitive Feature Gap Audit — 25 November 2026

## Executive finding
The workspace already has a useful research-engine foundation: multi-provider scholarly search (OpenAlex, Crossref, Semantic Scholar, arXiv, Europe PMC), iterative query expansion, optional embeddings/reranking, citation expansion, DOI/link verification, local PDF extraction, claim/evidence analysis, retraction metadata checks, PRI research maps, disagreement classification, licensing checks, and benchmark tooling.

It does **not** yet match the breadth of mature commercial research platforms. This audit distinguishes an implemented local capability from a complete production-grade equivalent. Competitor product descriptions are vendor-published capability claims, not independent evidence of accuracy.

## Citation graph status before this increment
- Present: OpenAlex backward-reference and forward-citing-work discovery.
- Present: citation-discovered candidates receive a `citation_graph` discovery tag and do not receive a relevance-tier boost.
- Present: Research Map DAG for user-saved papers, directions, nested explorations and PRI history.
- Missing: persistent scholarly citation-edge graph, induced network view, co-citation, bibliographic coupling, graph coverage diagnostics and graph snapshot export.

## Implemented in Validation 1.2
- `src/sycophancy_search/citation_graph.py` builds a directed graph from supplied OpenAlex reference lists.
- Adds co-citation and bibliographic-coupling projections within the current graph snapshot.
- Computes in/out-degree, degree centrality, weak components, isolates and explicit reference-list / in-graph edge coverage.
- Persists graph snapshots in SQLite.
- Adds a Citation Network tab with graph visualization, metrics, pair tables and JSON export.
- Preserves reference lists from OpenAlex citation expansion.
- Graph analysis is descriptive only; it cannot change relevance scores, rank, or direct/adjacent screening.

## Competitive capability matrix
Status definitions: **Implemented** means code exists and local tests cover its contract; **Partial** means a component exists but important workflow or scale/coverage is absent; **Gap** means not implemented or not validated as an equivalent capability.

| Capability | Workspace status | Competitor capability / benchmark target | Gap / next action |
|---|---|---|---|
| Multi-provider scholarly search | Implemented | Consensus describes hybrid semantic + BM25 search across a large corpus; Elicit supports systematic-review gathering. | Measure topic-specific recall and source overlap; no corpus-size equivalence claim. |
| Multi-query / agentic search planning | Partial | Consensus Research Agent decomposes requests, performs multiple searches, citation chasing and screening. | Add transparent query plan, stopping rationale, coverage ledger and replay. |
| Backward / forward citation expansion | Partial | Consensus and mapping products support citation chasing. | Add graph-based iterative expansion with bounded frontier and audit trail. |
| Persistent citation graph | Implemented in 1.2, snapshot scope | ResearchRabbit and Litmaps visualize citation networks. | Need pagination, graph refresh, cross-provider edge reconciliation and large-graph performance tests. |
| Co-citation | Implemented in 1.2, induced-graph scope | Litmaps documents co-citation map views. | Validate on a larger reference corpus and report missing-edge sensitivity. |
| Bibliographic coupling | Implemented in 1.2, induced-graph scope | Common scholarly mapping method; compare with established mapping tools. | Add normalization/thresholds and explain shared-reference counts. |
| Co-author network | Gap | Litmaps offers co-author network views. | Add author disambiguation first; avoid merging homonyms. |
| Semantic/topic map | Partial | Litmaps documents semantic maps; ResearchRabbit offers related-paper maps. | Add embedding-based clustering with model/version provenance and cluster stability tests. |
| Citation statement classification | Partial | Scite exposes supporting, contrasting and mentioning citation statements and tallies. | Current local text parser is not equivalent to Scite's indexed full-text citation corpus/model. Consider optional licensed API connector. |
| Reference/retraction checks | Partial | Scite Reference Check includes retractions, editorial notices and contrasting evidence. | Expand registries and publisher notice checks; absence of a signal must remain unknown, not clear. |
| Full-text search | Gap / partial | Scite advertises full-text and citation-statement search; Consensus searches full text where available. | Add lawful full-text corpus connectors, section-aware indexing and access-right controls. |
| PDF ingestion | Partial | Elicit can extract from tables/figures on eligible plans; local workspace extracts text and has OCR limitations. | Add OCR, table/figure extraction and page-coordinate provenance; test scanned PDFs. |
| Systematic-review screening | Partial | Elicit supports title/abstract and optional full-text screening with reasons and quotes, extraction and PRISMA-style reporting. | Build protocol registration, deduplication log, dual review, exclusion reason audit, PRISMA flow and reproducible exports. |
| Structured data extraction | Partial | Elicit supports configurable extraction with source quotes and figure/table extraction options. | Add extraction schemas, pilot validation, cell-level provenance, human correction and inter-rater audit. |
| Cross-paper synthesis | Partial | Consensus and Elicit provide multi-paper synthesis and structured reports. | Integrate claim-level evidence, study context, disagreement and uncertainty into reproducible synthesis. |
| Evidence disagreement | Partial | Consensus Meter and Scite citation classifications cover parts of agreement/contrast. | Build human-labelled scientific finding benchmark and calibrated selective prediction. |
| Research alerts / monitoring | Gap | Scite collections monitor new supporting/contrasting citations; Litmaps supports alerts. | Add saved searches and new-paper/citation alerts after source coverage and dedup reliability are validated. |
| Dataset representation / skew audit | Planned, not implemented | Not a universal competitor feature; important research-quality capability. | Build denominators, missingness, source concentration and sensitivity analysis; never silently reweight. |
| Reproducibility / audit exports | Partial | Elicit offers auditable screening and structured reports; Consensus exposes search steps. | Export queries, filters, versions, raw provider responses, exclusions, decisions, evidence spans and run manifest. |

## Important implementation boundaries
1. OpenAlex reference lists are not complete for every paper. Graph coverage metrics must be displayed with every graph.
2. The current graph is an induced graph over the supplied records. References outside the supplied corpus are counted as external/unrepresented, not silently created as fully described nodes.
3. Co-citation means two works are cited together by a work in this snapshot. Bibliographic coupling means two works share references in this snapshot. Neither establishes intellectual agreement or quality.
4. Scite's indexed citation statements are a proprietary/partner-sourced data asset. A local implementation cannot claim equivalent corpus coverage without an authorized data source and measured recall.
5. Competitor feature parity is not proof of competitive accuracy. All comparisons require the same question, time cutoff, corpus constraints and blinded reference labels.

## Evidence sources for competitor capability inventory
- Consensus documentation: https://help.consensus.app/en/articles/9922673-how-consensus-works
- Consensus Research Agent: https://consensus.app/home/features/research-agent/
- Scite API: https://scite.ai/api
- Scite features: https://scite.ai/features
- Elicit systematic reviews: https://support.elicit.com/en/articles/14759154-systematic-reviews-in-elicit
- Litmaps map views (citation, semantic, co-citation, co-author): https://docs.litmaps.com/en/articles/17702023-map-views-semantic-map-co-citation-and-co-author-networks
- ResearchRabbit citation map: https://learn.researchrabbit.ai/en/articles/17309356-how-to-read-the-citation-map-in-researchrabbit

## Prioritized next development sequence
### P0 — Validate this increment
- Run full test suite and compile checks.
- Run a browser launch smoke test once Streamlit is installed in the target environment.
- Test graph construction on a real, DOI-resolved OpenAlex seed set with reference lists and report coverage denominators.

### P1 — Citation intelligence depth
- Add pagination and rate-aware graph expansion.
- Reconcile OpenAlex, Semantic Scholar and Crossref reference edges with provenance and confidence; do not merge uncertain identity matches.
- Add co-author network only after author disambiguation.
- Add optional Scite API adapter only with a valid key, permitted use and explicit provenance.

### P2 — Systematic-review workflow
- Protocol and inclusion/exclusion criteria.
- Deduplication and screening audit log.
- Human/AI dual review and disagreement resolution.
- Configurable extraction schema with quote/page/figure provenance.
- PRISMA flow and reproducible report.

### P3 — Dataset representation and skew audit
- Discipline, geography, language, population, age, sex/gender reporting, socioeconomic context, study design, year, venue, access status, provider coverage and positive/negative/null findings.
- Denominators, missingness, underrepresented strata, source concentration and sensitivity analyses.
- No automatic reweighting absent a defined target population and approved method.

### P4 — Competitive benchmark programme
- Freeze a shared set of research questions and time cutoffs.
- Collect outputs from this workspace and available competitor products.
- Have independent reviewers label relevance, finding extraction, contradiction, citation correctness and missing evidence blind to system identity.
- Report confidence intervals, per-topic slices, failure examples and abstentions. No leaderboard claim without sufficient gold labels.

## Release principle
The goal is to become demonstrably better on defined tasks, not to declare that the product is “on top.” No feature is complete solely because it exists in code. No accuracy claim is allowed without a suitable independent evaluation set.
