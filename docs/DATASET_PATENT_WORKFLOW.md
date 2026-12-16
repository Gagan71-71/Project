# Dataset workflow, visual patent search and research UI usability

This note covers roadmap items DS-01 to DS-10 (dataset workflow), PT-05 to PT-08 (visual patent
search) and the 3.7 research UI usability items. It says what the code does, how to run it, and
what is still outside what tests can show.

## Dataset workflow

One path, in the Research Facets page under "Datasets", and in code as
`dataset_workflow.run_dataset_workflow`:

1. **Upload** (`dataset_upload`, `dataset_readers`). CSV, TSV, JSON, JSONL, Parquet and XLSX. Files
   are refused, with a typed reason, when the extension does not match the content, the file is
   binary or UTF-16/32 text, a spreadsheet contains macros or declares a DTD/entities, a zip or
   Parquet file would expand past 200 MB, JSON nests deeper than 32 levels, or rows/columns/cells
   pass the read limits. Ragged CSV rows are kept and counted as parse issues instead of crashing.
2. **Parse and profile** in a separate process (`dataset_limits`). Limits: time (default 60 s),
   memory (default 1 GiB, polled from `/proc` or `psutil` when present, with an `RLIMIT_CPU` backstop)
   and concurrent parses (default 2 per server process). A parse that passes a limit is stopped and
   reported as `timeout`, `memory_limit` or `busy`; nothing partial is kept.
3. **Licence and terms** (`dataset_terms`). Licence, terms URL, access level
   (open / registered / restricted / confidential / unknown) and conditions are recorded as stated.
   Nothing unstated is filled in: a missing licence stays `unknown`. This is a record of what the
   source said, not a legal determination. Restricted and confidential profiles have their sample
   values hidden by default; the user can reveal them for the session only, and saved records never
   keep them.
4. **Validate** (`dataset_validation`). Against a schema the user pastes (Frictionless-style fields
   and constraints) or one inferred from the file. The report gives counts and row numbers, never cell
   values, and has a status of `valid`, `valid_with_warnings` or `invalid`.
5. **Link to a publication** (`dataset_links`). A DOI/PMID the user types is a **confirmed** link.
   DataCite related identifiers are links **declared by the source, unverified**. Title-similarity
   matches are **inferred suggestions** only and are never stored as relationships.
6. **Cite** (`dataset_citation`). A citation (text, CSL-JSON, BibTeX) with the file digest, licence
   and validation status; a research note marks each statement with the datasets it rests on and
   refuses statements that cite nothing.
7. **Lineage** (`dataset_lineage`). Each step is hash-chained; export as JSON, W3C PROV-JSON or
   Markdown. A chain that does not verify is not exported.
8. **Workspace record** (`dataset_registry`). Records are bound to one project in one workspace.
   Asking for a record from another project, a missing record or a tampered one gives the same
   "Dataset not found in this workspace." answer. Records are included in workspace backups.

A synthetic example file (`dataset_examples`, clearly labelled as invented numbers) drives the
guided example so the whole path can be tried without real data.

### Settings

| Variable | Default | Meaning |
|---|---|---|
| `FORMIDABLE_DATASET_UPLOAD_MAX_MB` | 50 | Largest file accepted |
| `FORMIDABLE_DATASET_TIMEOUT_S` | 60 | Parse time limit |
| `FORMIDABLE_DATASET_MAX_MEMORY_MB` | 1024 | Parse memory limit |
| `FORMIDABLE_DATASET_MAX_CONCURRENT` | 2 | Parses at once, per server process |
| `FORMIDABLE_DATASET_ISOLATE` | 1 | `0` parses in-process (no time/memory enforcement; tests only) |
| `FORMIDABLE_UI_ROLE` | owner | `tester` hides diagnostics, model names, setting names and gateway addresses |

### Limits of what is tested

- The concurrency limit is per server process. Several Streamlit processes each get their own limit.
- Memory is enforced by polling, so a very fast allocation can overshoot briefly before the parse is
  stopped. `psutil` is optional and not a declared dependency.
- Licence handling records what the user or source states; it does not read licence text.

## Visual patent search

- **PT-07/PT-08** (`ui_panels/visual_panel.py`). The user uploads a drawing or picks one already in
  the index, sees the cleaned drawing that is actually compared, searches, and opens "Inspect record"
  on each candidate for its provenance and score components. The panel says, before and with the
  results: retrieval similarity only, not an infringement, novelty or validity finding, not legal
  advice.
- **PT-05** (`visual_index`). Each index records `corpus_sha256` (drawing hashes and provenance),
  `config_sha256` (schema, extractor version, preprocessing, score weights) and the corpus manifest
  file's hash. Loading refuses an index whose recorded digests do not match. `verify_rebuild`
  rebuilds from the same inputs and lists any digest that differs.
- **PT-06** (`visual_eval`, `scripts/patents/evaluate_drawing_index.py`). An evaluation harness only.
  A label set must name its `label_source` (kind and who labelled) and the corpus digest it was made
  for; unlabelled queries are refused. Runs with synthetic labels, or on a corpus that looks like test
  material, are marked `synthetic_smoke_test_not_real_evaluation`, and `--require-real` fails on them.
  **No real evaluation has been run**: it needs a licensed corpus of real patent drawings, approved
  by the owner, and relevance labels made by people (patent professionals or examiner citations).

## Research UI usability (3.7)

- Provider status (`ui_panels/provider_status.py`) shows one of eight states per provider:
  successful, no results, rate limited, unavailable, credential blocked, egress blocked, skipped
  (facet not selected) and not tested (selected but not run).
- A guided example investigation and plain empty states ("No search yet", "No dataset yet").
- Citations and provenance sit next to the dataset and note they support.
- Tester role (`ui_role.py`): error, warning, info and caption text is scrubbed of gateway addresses,
  private or loopback URLs, setting names and model names; the owner sees the internal status codes
  and details.
