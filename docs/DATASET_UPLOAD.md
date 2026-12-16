# Dataset upload (Research Facets page)

The **Dataset upload** section at the end of the Research Facets page lets a
user profile a dataset file they already hold, record where it came from, and,
only if they choose, add it to a Saved Map. It wires the bounded readers in
`dataset_readers.py` into the application.

## Where the code lives

| Part | File |
| --- | --- |
| Validation, profile, provenance, linking, Saved Map conversion | `src/sycophancy_search/dataset_upload.py` |
| Streamlit rendering | `src/sycophancy_search/ui_panels/dataset_panel.py` |
| Page hook (one import, one call at the end of the page block) | `app.py`, `elif page=="Research Facets"` |
| Parsing within limits (unchanged) | `src/sycophancy_search/dataset_readers.py` |
| Lineage manifest (unchanged) | `src/sycophancy_search/dataset_provenance.py` |
| Tests | `tests/datasets/test_dataset_upload.py` |

## What happens to an uploaded file

Checks run in this order and stop at the first refusal. Each refusal is a typed
`DatasetUploadError` subclass with a stable `code`, shown in the UI as
"Upload refused (code): message".

1. **Size** (`too_large`, `empty`). The default limit is 25 MB. Set
   `FORMIDABLE_DATASET_UPLOAD_MAX_MB` (whole megabytes) to change it; values
   above the reader's 50 MB hard limit are clamped, and invalid values fall back
   to the default. The Streamlit server's own upload cap still applies first.
2. **File name** (`unsafe_file_name`). Names containing `/`, `\`, `..`, a drive
   prefix, NUL or other control characters, or starting with a dot are refused.
   Other unusual characters are replaced with `_` for display. The user's name
   is never used as a path: the bytes are written to a private temporary
   directory as `upload.<format>` and deleted after reading.
3. **Extension** (`refused_file_type`). Accepted: `.csv`, `.tsv`, `.tab`,
   `.json`, `.jsonl`, `.ndjson`, `.parquet`, `.xlsx`. Archives, executables,
   scripts, pickles and legacy or macro-enabled workbooks are refused by name.
4. **Content** (`refused_file_type`, `format_mismatch`). The bytes are checked
   for executable signatures (PE, ELF, Mach-O, WebAssembly, `#!` scripts),
   archives (gzip, bzip2, xz, 7z, RAR, zstd, lz4, tar, plain zip), pickles, PDF,
   images, OLE documents, SQLite, HTML/XML and NUL bytes. A zip container is
   accepted only when its directory lists `[Content_Types].xml` and
   `xl/workbook.xml` (an Excel workbook); nothing is extracted. Parquet needs
   `PAR1` at both ends. Text is classified as JSON (starts with `[` or `{`) or
   delimited (tab versus comma in the header). The detected format must equal
   the extension's format; for example JSON content named `.csv`, or JSON Lines
   named `.json`, is refused with a message saying which it is.
5. **Parsing** (`malformed`, `refused_file_type`, `empty`). The safe reader
   parses the file within row, column, cell and nesting limits. Formulas are
   never evaluated (only cached values are read), macros are refused, workbook
   containers with a high compression ratio or large uncompressed size are
   refused as possible zip bombs, and formula-like text is kept as text and
   counted.

## Profile

`process_upload(data, file_name)` returns:

- detected format, sanitised file name, byte size, SHA-256 of the uploaded bytes,
  upload time (UTC);
- rows read, rows seen, a truncation flag, column count;
- per column: inferred type, missing-value count and percent (over the rows read;
  empty, `NA`, `null`, `None`, `-` count as missing);
- a bounded preview (20 rows, cells cut at 200 characters);
- the reader's warnings and safety flags, plus `contents_executed: false`.

## Provenance and licence

`build_upload_provenance(profile, source_url=, source_doi=, licence=)` records:

- origin `user_upload`, file name, SHA-256, size, format and upload time;
- the source URL and dataset DOI **as the user states them**, marked
  `user_stated_unverified`, or `null` with basis `not_stated`. A URL must be a
  full `https://` address without credentials; a DOI must be syntactically valid;
- the licence exactly as typed, or `unknown`. The licence is never inferred from
  the file, its name or its contents;
- a manifest from `dataset_provenance.build_dataset_provenance_manifest`
  (`origin_type: user_upload`, source time `unknown`), which verifies with
  `verify_dataset_provenance_manifest`.

## Linking a dataset to a publication

The user may type one exact identifier: a DOI, PMID, PMCID or arXiv id.
`link_dataset_to_publication` validates its syntax and returns a
`TypedRelationship` of type `dataset_supplements_article`, origin
`user_asserted`, verification `user_asserted_unverified`. Titles are never used:
text that is not a valid identifier is refused, and no title-similarity matching
exists.

## Saved Map

Nothing is saved automatically. The **Add to Saved Map** button (disabled while a
provenance field or the identifier is invalid, and when no project is chosen):

- converts the upload with `to_research_item` into a `UnifiedResearchItem` with
  facet `datasets`, record type `dataset_ingested` (distinct from
  `dataset_search_result` for registry hits), `extension.kind: dataset`, the
  column profile, warnings, safety flags, provenance and the lineage manifest.
  Data rows and preview values are not copied into the map;
- if the destination map already holds a non-dataset node whose DOI/PMID/PMCID/
  arXiv id equals the linked identifier exactly, attaches the dataset under that
  node with relation `dataset_supplements_article`;
- otherwise uses the existing facet import path
  (`facets.saved_map.import_items_to_map`). The record id is derived from the
  file's SHA-256, so adding the same file twice is reported and skipped.

## Limits

- Detection is signature- and structure-based. It refuses common dangerous and
  mismatched files; it is not a malware scanner.
- Missing-value percentages and types describe the rows read; a truncated file
  is flagged.
- Only the first worksheet of a workbook is profiled.
- Source URL, dataset DOI, licence and publication links are the user's
  statements and are not checked against any registry (no network calls are
  made by this feature).
- The upload stays in the Streamlit session until it is added to a map.

## Tests

`tests/datasets/test_dataset_upload.py` covers the profile for each format,
oversize, empty, traversal names, refused extensions, wrong magic bytes,
extension/content mismatches, plain zip archives, a zip-bomb-like workbook, a
macro workbook, malformed CSV and JSON, xlsx formulas kept as data, provenance
and licence handling, identifier parsing, map import with duplicate skipping and
exact-identifier attachment, and two Streamlit `AppTest` runs through the real
Research Facets page (a CSV profile plus Saved Map save, and a refused disguised
executable).
