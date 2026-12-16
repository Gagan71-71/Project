# Visual patent search

Formidable can rank patent drawings in a **local, provenance-tagged index** by visual similarity to a
drawing you upload. Nothing is sent to any service, no model is called and nothing is downloaded.

> **Caveat shown with every result:** Visual similarity is not evidence of novelty, infringement or
> patentability. These are candidates to read, not a legal opinion: a patent's claims, not its
> drawings, define what it covers.

Results are labelled `visual_similarity_candidate`; no score is ever turned into a "match" verdict.

## Status

| Part | State |
|---|---|
| Upload validation, preprocessing, versioned index, ingestion script, ranking, UI panel | Implemented, tested on synthetic shapes only |
| A real patent drawing corpus | **Not included. External: the owner must supply and approve it.** |
| Retrieval quality on real drawings (precision/recall) | **DEFERRED**: needs a real corpus and human relevance judgements |

## Modules

| File | Purpose |
|---|---|
| `src/sycophancy_search/visual_upload.py` | Upload validation and metadata stripping (`validate_drawing_bytes`) |
| `src/sycophancy_search/visual_preprocess.py` | Deterministic preprocessing and `extract_features` |
| `src/sycophancy_search/visual_index.py` | Versioned index: build, save, load/verify, query |
| `src/sycophancy_search/visual_patent.py` | Feature maths and the original in-memory index (kept for compatibility) |
| `scripts/patents/build_drawing_index.py` | Reproducible ingestion from a local directory + manifest |
| `src/sycophancy_search/ui_panels/visual_panel.py` | "Visual patent search" expander on the Research Facets page |

## 1. Upload validation

Every image, query or corpus drawing, passes through `validate_drawing_bytes` before anything else:

- **Size limit**: 10 MB by default (`UploadLimits.max_bytes`), checked before parsing.
- **Type by magic bytes**, never by file name or browser MIME type. Accepted: PNG, JPEG, TIFF
  (classic `II*\0` / `MM\0*`), GIF, and **single-page PDF only if PyMuPDF is installed**; otherwise a
  PDF is refused with "PDF drawings need the optional PyMuPDF package, which is not installed".
  BMP, WebP, SVG, archives and everything else are refused. Pillow's detected format must agree
  with the magic bytes, so a polyglot file is refused.
- **Decompression-bomb guard**: the header pixel count is checked against an explicit limit
  (25 megapixels by default) before decoding; Pillow's `MAX_IMAGE_PIXELS` is held to the same limit
  (under a lock, restored afterwards) and its `DecompressionBombWarning` is raised as an error. For a
  PDF the page size at the render DPI (150) is checked before rendering. Encrypted PDFs are refused.
- **Multi-frame files** (animated GIF, multi-page TIFF) are refused unless the caller opts into
  first-frame-only processing (`UploadLimits(first_frame_only=True)`, a checkbox in the UI, or
  `--first-frame-only` in the script). The result records how many frames the source had.
- **Corrupt or truncated files** are refused (truncated-image loading stays off).
- **Metadata is stripped**: EXIF orientation is applied, transparency is composited onto white, the
  image is reduced to 8-bit grayscale, then rebuilt from a bare pixel array and re-encoded as a PNG
  with no ancillary chunks. EXIF, GPS, ICC, XMP and text chunks do not survive. The source sha256 and
  the clean-pixel sha256 are both recorded.

## 2. Preprocessing (`drawing-preprocess-v1`)

The same fixed steps run on query and corpus drawings (`visual_preprocess.preprocess`):

1. Grayscale (done during validation).
2. Normalise: linear stretch between the 0.05th and 99.95th intensity percentiles, clipped to
   [0, 1]. Patent line art is sparse (often under 1 % ink), so a 1st to 99th percentile stretch would
   erase it. A stretch range under 0.08 is treated as blank and refused.
3. Binarise: Otsu threshold (256-bin histogram), clamped to [0.2, 0.8]; ink becomes 0, paper 1.
4. Crop to the ink bounding box plus a 5 % margin, padded with paper to a square.
5. Resize to 256 x 256 with box (area-average) resampling; when the reduction is more than 2x, ink is
   thickened first with a min filter so thin lines survive.

There is no randomness. Quality flags (`low_resolution`, `mostly_blank`,
`not_line_art_patent_drawings_are_line_art`) and the line-art / photo style are computed on the
original grayscale, not the binarised image. The features themselves (perceptual hash, difference
hash, edge-orientation histogram, ink layout grid) are those of `visual_patent.compute_features`.

The extractor version is `drawing-preprocess-v1+visual-features-v1`. Changing any step or constant
must bump `PREPROCESS_VERSION`, which makes every saved index refuse queries until it is rebuilt.

## 3. Index format and versioning

One JSON file: `{"manifest": {...}, "items": [...]}`.

Manifest: `schema_version` (`drawing-index-v1`), `feature_extractor_version`, `preprocessing`
parameters, `score_weights`, `created_at` (UTC), `item_count`, `items_sha256` (sha256 of the
canonical items JSON), `corpus` (`name`, `description`, `approved_by`, `manifest_file`) and `limits`
(`max_items`, `estimated_memory_bytes`).

Each item: `patent_number`, `figure_id`, `source_url`, `licence`, `file`, `notes`, `sha256` of the
original drawing file, `clean_sha256`, image facts and features.

`load_index` refuses: a different schema or feature-extractor version (also per item), an item count
or content hash that disagrees with the manifest (altered or damaged file), missing provenance
fields, a malformed sha256, a non-http(s) URL scheme, duplicate (patent number, figure id) pairs,
symlinks and non-files.

**Resource limits** (`IndexLimits`): 20,000 items, 64 MB file, 512 MB estimated memory. Memory is a
rough estimate (12 KB per item, or 6x the file size, whichever is larger), checked before parsing and
again after. These limits suit a laptop; a larger corpus needs an approximate-nearest-neighbour
store, which is not implemented.

## 4. Building an index (reproducible ingestion)

```bash
python scripts/patents/build_drawing_index.py \
    --drawings-dir /path/to/drawings \
    --manifest /path/to/corpus.csv \
    --corpus-name "USPTO grant drawings, owner sample 2026-12" \
    --corpus-approved-by "Owner Name" \
    --output data/drawing_index.json
```

Manifest (CSV with a header row, or a JSON list of objects):

```csv
file,patent_number,figure_id,source_url,licence,notes
US1234567-fig1.tif,US1234567,FIG. 1,https://data.uspto.gov/bulkdata/datasets/ptgrdt,"US government work (USPTO); see terms",
```

- `file` must be a relative path inside `--drawings-dir`; absolute paths, `..`, symlinks and files
  resolving outside the directory are refused.
- `patent_number`, `figure_id`, `source_url` and `licence` are required for every row.
- Every drawing goes through the same validation as an upload. By default the first bad row stops
  the build and nothing is written; `--skip-invalid` skips and reports bad rows instead.
- Items are sorted by (patent number, figure id). With `--created-at` or `SOURCE_DATE_EPOCH` set,
  identical inputs give a byte-identical index.
- The script imports no network library and opens no connection (tests enforce both).
- It refuses to overwrite an existing output unless `--overwrite` is given.

The repository ships **no real patent drawings**. Tests generate a tiny synthetic corpus (square,
circle, cross, triangle) in a temporary directory.

### Legally usable sources: the owner must check and approve

Getting drawings, checking their reuse terms and approving the corpus are the owner's
responsibility. `--corpus-approved-by` records who approved it. What was checked on 2026-12-16:

- **USPTO bulk data.** The data.gov catalogue entry *Patent Grant Full Text Data with Embedded TIFF
  Images (2001 - Present)* lists publisher USPTO, access level public, licence
  `https://creativecommons.org/publicdomain/mark/1.0`, and landing page
  `https://data.uspto.gov/bulkdata/datasets/ptgrdt`. It says the product includes the images and
  drawings of each weekly grant.
  Source: https://catalog.data.gov/dataset/patent-grant-data-xml-2001-present-d0bb4
  (the companion 1976-present full-text entry lists the same mark:
  https://catalog.data.gov/dataset/patent-grant-full-text-1976-present).
- **USPTO terms of use** state that "the text and drawings of a patent are typically not subject to
  copyright restrictions", "subject to limited exceptions reflected in 37 CFR 1.71(d) & (e) and
  1.84(s)", that "there are also instances where a portion of the text or drawings of a patent may
  be under copyright", and that USPTO should be credited. Source: https://uspto.gov/terms-use-uspto-websites

Uncertainty, recorded rather than resolved:

- The Public Domain Mark is a label, not a licence, and it is the catalogue's metadata. The
  data.uspto.gov landing page itself was not read here (the old developer.uspto.gov product page now
  redirects there). Check the current terms on the landing page before use.
- Individual patents can carry a copyright or mask-work notice under 37 CFR 1.71(d)/(e). Such
  drawings should be excluded or their notice recorded in `licence`/`notes`.
- Other offices (EPO, WIPO, JPO, CNIPA and others) and commercial or aggregator sites (Google Patents,
  Lens and others) have their own terms. They are **not** covered by the USPTO statements above.
  Do not use them without checking.
- Public domain status in the US does not settle reuse elsewhere. USPTO notes that it may assert
  copyright internationally. This is not legal advice.

## 5. Retrieval and ranking

`query_index(index, data, top_k=10)` validates the upload, preprocesses it, extracts features and
scores every item with the fixed weights (perceptual hash 0.30, difference hash 0.15, edge orientation
0.30, ink layout 0.25). Ties break on patent number, then figure id. Each candidate returns `rank`,
`patent_number`, `figure_id`, `score`, `score_breakdown` (components, weights, weighted
contributions), a plain-language `explanation` and `provenance` (source URL, licence, drawing sha256,
file, corpus, who approved the corpus, index build time). The response always includes the fixed
caveat. An empty index returns `status: "empty_index"`; a refused upload raises `VisualInputError`,
which the UI shows as an error, never as zero results.

## 6. UI

Research Facets page → **Visual patent search** expander, shown after the facet results.

- Index path: `SYCO_DRAWING_INDEX` environment variable, or a `.json` path typed in the panel for the
  session.
- With no index configured, the panel says "No drawing index configured" and shows no uploader and
  no results.
- An index that fails verification (for example, a different feature version) is shown as an error
  with the reason.
- With a valid index: index summary (items, corpus, approver, build time, extractor), upload (PNG,
  JPEG, TIFF, GIF, single-page PDF), number of candidates, a first-frame-only option, then ranked
  candidates with provenance, score breakdown and the caveat.

## 7. Tests

`tests/visual/`: `test_visual_upload.py` (accepted types, wrong magic, BMP/WebP refusal, oversize,
crafted and real decompression bombs, truncated and corrupt files, animated GIF and multi-page TIFF,
metadata stripping, EXIF orientation, transparency, PDF single/multi-page/over-limit/corrupt/without
PyMuPDF), `test_visual_preprocess.py`, `test_visual_index.py` (manifest fields, version mismatch
refusal, tamper detection, provenance, limits, ranking, caveat), `test_build_drawing_index_script.py`
(CSV and JSON manifests, byte-identical rebuild, refused rows, symlinks, no-network guard, command-line
run), `test_visual_panel.py` (helpers plus Streamlit AppTest journeys: no-index state, version
mismatch, upload and ranking, refused upload). `test_visual_patent.py` still covers the original API.

## Limits

- Features are hand-crafted global descriptors. They capture overall shape and line layout, not
  parts, labels, reference numerals or 3-D correspondence, and they are sensitive to heavy clutter,
  multiple figures on one sheet and hatching.
- Ranking is a brute-force linear scan; fine for thousands of drawings, not millions.
- No OCR of figure labels and no CPC or claim text is used.
- No retrieval quality has been measured on real drawings (**DEFERRED**).
- The original `visual_patent.PatentDrawingIndex` / `load_grayscale` path remains for compatibility.
  It also accepts BMP and WebP and has no manifest. New work should use `visual_index`.
