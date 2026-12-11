# Validation 1.2 Build Report

Date: 2026-11-25

## Delivered
- Added `citation_graph.py` with directed citation edges, co-citation, bibliographic coupling, node degree metrics, weak components, coverage diagnostics and SQLite snapshot persistence.
- Preserved OpenAlex `referenced_works` in citation-expanded records.
- Added a Citation Network tab to the Streamlit workspace with saved-library/latest-search inputs, metrics, graph visualization, pair tables and JSON export.
- Added 10 targeted citation graph tests.
- Added competitive capability inventory and prioritized roadmap in `docs/COMPETITIVE_FEATURE_GAP_AUDIT_2026-11-25.md`.
- Added graph semantics and limitations in `docs/CITATION_GRAPH_1_2.md`.

## Verification
- Targeted citation graph / engine / research map / workspace tests: 22 passed.
- Full regression suite: 185 passed.
- `python -m compileall -q src app.py tests`: passed.
- ZIP integrity: to be checked at packaging.

## Not verified
- Streamlit is not installed in this environment; app launch and browser interaction were not tested.
- External DNS/network access from the build container is unavailable; no live OpenAlex graph fetch was executed.
- Graph tests use controlled records and verify graph semantics, not provider completeness or real-world citation recall.
- Scite API integration is not implemented; it requires a valid authorized API key and permitted usage.
- The graph is an induced snapshot over supplied records, not a complete global scholarly citation network.

## Important accuracy boundary
Graph degree, co-citation and bibliographic coupling are discovery/structure signals only. They do not indicate paper quality, truth, causal influence, or whether findings agree. The graph module does not mutate relevance scores or ranking fields.
