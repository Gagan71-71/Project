# Citation Graph 1.2

## Purpose
Build an auditable directed scholarly citation graph from reference lists already present in supplied paper records. Citation graph analytics are for discovery and context; they do not influence retrieval ranking or relevance classification.

## Graph semantics
- Nodes: papers keyed by OpenAlex ID where available, otherwise DOI, otherwise normalized title.
- Directed edge: `citing_work -> cited_work`.
- Co-citation: two papers cited by the same paper in the current graph snapshot.
- Bibliographic coupling: two papers sharing one or more references in the current graph snapshot.
- Node metrics: in-degree, out-degree and degree centrality.
- Graph diagnostics: input records, unique nodes, in-corpus edges, reference-list coverage, in-graph reference coverage, isolates, weak components and references not represented in the graph.

## Persistence and UI
Snapshots are persisted in SQLite (`data/citation_graphs.sqlite3`). The Streamlit Citation Network tab supports building from saved papers or latest search plus saved papers, visualizing the directed graph, reviewing co-citation/coupling pairs and downloading JSON audit data.

## Limitations
- The graph is an induced subgraph of supplied records, not a complete global citation graph.
- Missing `referenced_works` data means edges are unavailable; no edge is not evidence of no citation.
- Cross-provider identity reconciliation, bounded paginated expansion, disambiguated co-author network and an optional (refusing-by-default) Scite interface are now provided by `citation_intelligence` — see `docs/CITATION_INTELLIGENCE_2026-12-13.md` (synthetic validation only).
- Live refresh and semantic map are future work.
- Citation counts and graph centrality do not measure truth, quality or causal influence.

## Tests
`tests/test_citation_graph.py` covers edge direction, co-citation, bibliographic coupling, unknown references, DOI fallback, empty input, SQLite persistence, non-interference with relevance fields, duplicate collapse and coverage denominators.
