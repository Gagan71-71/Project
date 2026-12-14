# Validation 1.3 — Build, gap fixes and regression audit

Date: 2026-11-25

## Scope
This increment re-audited the Validation 1.2 package, fixed issues exposed by clean-environment execution and expanded citation-graph correctness checks. It does not claim complete competitor parity or scientific validation.

## Defects found and fixed

1. **Clean checkout test discovery failed.** Running `pytest -q` without manually setting `PYTHONPATH=src` failed during collection. Added pytest `pythonpath = ["src"]` and `testpaths = ["tests"]` to `pyproject.toml`; plain `pytest -q` now works.
2. **Citation graph reference coverage could be misreported.** Duplicate input paper records could inflate the count of papers with reference lists. Duplicate reference entries and self-citations were also conflated with external/unrepresented references. The graph now counts unique source-reference pairs, unique papers with reference lists, resolved entries, self-citation entries and unresolved external entries separately.
3. **Identifier normalization was too permissive/incomplete.** Arbitrary IDs could be converted into fabricated OpenAlex URLs, and DOI URL variants were not normalized consistently. OpenAlex work IDs now require a `W` + digits shape when supplied as bare IDs; HTTP/HTTPS DOI resolver variants normalize to the same DOI alias.
4. **Reference input shapes were brittle.** Reference objects and a single string reference could be mishandled. The graph now accepts list/dict reference representations and normalizes individual reference objects.
5. **Bibliographic coupling had avoidable all-pairs work.** Replaced the all-paper-pairs scan with an inverted reference index; only pairs sharing at least one reference are considered.
6. **Graphviz escaping was incomplete.** Citation graph node IDs and titles are now escaped for backslashes, quotes and line breaks before rendering.
7. **Graph output schema was not versioned for added diagnostics.** Bumped citation graph schema to 1.1.

## Verification results

- Full automated test suite: **193 passed**.
- Python compile check: passed (`python -m compileall -q src app.py tests`).
- Synthetic ranking stress: **10,000 records across 100 corpora**, zero failures.
- 100-topic offline synthetic smoke test: **100/100**, zero failures. This is an exact-anchor smoke test, not a semantic/live retrieval evaluation.
- Import smoke test: 20 core package modules imported successfully.
- CLI parser smoke test: passed with `PYTHONPATH=src python -m sycophancy_search.cli --help`.
- Package ZIP integrity: checked after archive creation.

## Environment limitations / not run

- Streamlit is not installed in the build environment. Application startup and browser interaction were not tested.
- Network/DNS is unavailable in the build environment. Live OpenAlex, Crossref, Semantic Scholar and Scite API tests were not run.
- Editable package installation could not complete because isolated build dependencies (`setuptools>=68`) could not be downloaded without network. Source-path imports and CLI parser were tested instead.
- No Scite API credentials were available; no proprietary citation-statement corpus integration is claimed.
- No independent human adjudication was performed in this increment.

## Accuracy boundaries

- Citation graph is an induced graph over the records supplied by the caller. Its coverage diagnostics describe that snapshot only.
- Co-citation and bibliographic coupling are graph-structural relations, not proof of agreement, quality or influence.
- The 100-topic and 10,000-record stress tests evaluate deterministic ranking against synthetic exact-anchor cases. They do not establish general semantic retrieval recall or superiority over competitors.
- No new scientific accuracy or competitor superiority claim is made.
