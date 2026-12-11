# Evidence Provenance and Reproducibility

Status: implemented on `automation/research-intelligence` (Research Intelligence workstream, 2026-12-01).
Scope: engineering integrity of evidence identity, retrieval ranking, abstention and benchmark inputs.
**Nothing in this document establishes scientific accuracy, calibrated confidence or retrieval quality.**

## 1. Evidence identity (`EvidenceItem`)

`EvidenceItem.from_dict` now carries provenance instead of discarding it:

| Field | Accepted input keys | Validation |
|---|---|---|
| `evidence_id` | `evidence_id`, `chunk_id` | A supplied ID is always kept (including falsy values such as `0`). Only when no ID is supplied is a deterministic content hash derived, and `evidence_id_origin` is set to `derived_content_hash`. Booleans and non-scalar IDs are rejected. |
| `page`, `page_end` | `page`/`page_start`, `page_end` | Positive integers; digit strings are normalized; `page_end >= page`. |
| `char_start`, `char_end`, `offset_unit` | `char_*`, `quote_*_char`, `start_char`/`end_char`; `offset_unit`/`quote_offset_unit` | Non-negative integers; `char_end >= char_start`. |
| `doi`, `url`, `document_sha256` | `doi`; `url`/`source_url`/`canonical_url`; `document_sha256`/`file_sha256` | Preserved as supplied (document hash lower-cased). |
| `passage_sha256` | `passage_sha256` | Always computed from the exact UTF-8 text; a supplied hash that does not match is rejected. |
| `provenance` | `provenance` mapping plus any unrecognised keys | Kept verbatim; must be JSON-serializable without NaN/Infinity. |

The new fields are appended with defaults, so positional construction such as `EvidenceItem("e1", "p1", "text")` is unchanged.

## 2. Deterministic retrieval and ranking

* **Lexical fallback** (`retrieve_candidates` with no retriever) is preserved. Scores are rounded to 6 decimals *before* sorting, then ranked by `(-score, evidence_id)`.
* **Semantic retrievers** are candidate selectors only. Hits must reference a known, unique evidence ID and carry a finite numeric score; anything else is ignored. Surviving hits are re-ranked by `(-score, evidence_id)`, so a retriever returning ties in arbitrary order still gives one ranking. If no hit survives, the lexical fallback is used; no score is manufactured.
* Every candidate carries `rank` (1-based), `score_status: "available"`, `candidate_method` and its `passage_sha256`.
* **`EvidenceRetriever`** (TF-IDF / sentence-transformers / FAISS) ranks by rounded score then `chunk_id`. The FAISS path scores the whole flat index before truncating, so ties at the top-k boundary are decided by `chunk_id`, not index order. Non-finite scores are excluded. Identical duplicate chunks collapse (`duplicate_chunks_collapsed`); a `chunk_id` reused for different content raises `ValueError`. `top_k` must be a positive integer (booleans rejected).
* Duplicate evidence IDs passed to claim assessment remain a hard error (existing policy).

## 3. Abstention and traceability

`abstained` keeps its existing meaning (`verdict == "insufficient_evidence"`). These fields are added; none were removed:

| Field | Meaning |
|---|---|
| `directional_conclusion` | `supported`, `supported_with_unresolved_evidence`, `contradicted`, or `null` |
| `conclusion_withheld` | `true` for `mixed` and `insufficient_evidence` |
| `abstention_reasons` | Any of `no_verifier_configured`, `no_passage_evidence`, `no_confident_directional_evidence`, `contradictory_evidence`, `unresolved_evidence` |
| `support_evidence_ids`, `contradiction_evidence_ids` | Confident passage IDs on each side; conflicting evidence is never dropped |
| `excluded_evidence` | Records not used as passage evidence, with reason `empty_text` or `title_only_metadata_not_passage_evidence` |

A record is title-only when its `source` is `title`, `title_only`, `metadata` or `bibliographic_metadata`, or when its text equals its title. Such records never reach the verifier. Verifiers still may cite only the passage they were given; invented IDs raise `ValueError`.

## 4. Evidence bundle format (`sycophancy_search.evidence_bundle`)

```text
{
  "schema": "research-evidence-bundle", "schema_version": 1,
  "generated_at": "...",              # excluded from the digest
  "context": {...},                   # caller metadata, included in the digest
  "record_count": N, "duplicates_collapsed": K,
  "content_sha256": "<sha256 of canonical JSON of schema, version, context, records>",
  "integrity_scope": "provenance and content integrity only; not scientific validity",
  "records": [                        # sorted by evidence_id
    {"evidence_id", "evidence_id_origin", "paper_id", "title", "source", "entity",
     "document": {"document_sha256", "doi", "doi_canonical", "url", "url_canonical"},
     "location": {"page", "page_end", "char_start", "char_end", "offset_unit"},
     "text", "passage_sha256", "extraction_method",
     "retrieval": null | {"method", "score", "score_status": "available"|"not_reported", "rank"},
     "provenance": {...}}
  ]
}
```

* **Export** (`export_evidence_bundle`) accepts evidence rows, `EvidenceItem`s, retrieval candidates or `EvidenceRetriever` hits. It fails closed on an invalid DOI, a non-HTTP(S) URL, a malformed document hash, a passage-hash mismatch, invalid offsets or pages, a non-finite or non-numeric score, or a score status that contradicts the data. Byte-identical duplicates collapse and are counted; an ID reused for different content is rejected. Output is independent of input order.
* **Import** (`import_evidence_bundle`, `read_evidence_bundle`) re-verifies everything: schema and version, record count, canonical ordering, unique IDs, exact field sets, passage hashes, DOI/URL canonical forms, location bounds, score/status consistency and the content digest. NaN/Infinity in the JSON file is rejected. Import returns flat rows accepted by `EvidenceItem.from_dict`.
* **Round trip:** `export(import(bundle)["records"], context=...)` reproduces the same `content_sha256` and records. Claim assessments run on imported rows match those run on the original rows.
* **Missing scores:** a retrieval method without a score is exported as `score: null, score_status: "not_reported"` and is never written as `0`.
* **Projects:** `export_project_evidence(project)` collects stored `source_document` evidence chunks, attaches the stored document SHA-256 (and rejects a chunk naming a different document), and records `project_id` and `source_artifact_ids`. The same passage stored by several uploads is merged into one record that lists every source artifact.

CLI:

```bash
sycophancy-search export-evidence --workspace data/workspace --project project_xxxxxxxxxxxx --output evidence.json
sycophancy-search verify-evidence-bundle evidence.json   # exit 1 when invalid
```

## 5. Benchmark integrity

* `_evaluate_rows` counts non-mapping system rows (`malformed_returned_rows`) and duplicate identities (`duplicate_returned_rows`) instead of crashing or silently collapsing them. Malformed rows never shift later records up the ranking. Non-mapping gold rows count as invalid labels.
* `compare()` records SHA-256 digests of every input file (`inputs`) so a result is tied to exact data. Its output is otherwise deterministic.
* `sycophancy-search compare` now accepts `--gold-manifest` and an optional `--gold`. Previously it always passed `--gold` without a manifest, which raised an error and made the command unusable.
* **Fixture protection:** `benchmark/FIXTURE_MANIFEST.json` lists SHA-256 digests (CRLF normalized to LF) for all 52 committed `.csv`/`.json`/`.ris` fixtures under `benchmark/` and `data/`. `python scripts/verify_benchmark_fixtures.py` reports modified, missing and unlisted files (exit 1). A regression test runs it on every suite run. Intentional regeneration requires `--update --reason "..."`.
* **Provisional labels:** `data/gold_labels.csv` (12 provisional title-level rows) cannot pass `load_independent_gold` without an independent-review manifest, and `compare()` refuses it without one. No P@10, Recall@10, nDCG@10 or accuracy figure is produced from it.

## 6. Report reproducibility

`build_research_intelligence_report` previously derived `report_id` from the query and the *number* of papers, so different corpora of equal size collided. It now uses `corpus_fingerprint`: a SHA-256 over the query, sorted record identities (DOI/URL/title identity from `benchmark.key`) and sorted `evidence_id:passage_sha256` pairs. It is independent of order. `record_ids` is retained for compatibility; `corpus.unique_records` now uses canonical identities.

## 7. Known limitations

* Bundles verify integrity, not authenticity: `content_sha256` detects accidental or naive modification but is not a signature. Anyone can recompute it after editing.
* A deterministic tie-break is not a relevance judgement. Retrieval scores are not calibrated, and lexical scores measure token overlap only.
* The sentence-transformers/FAISS branch was not executed in this environment (models not installed); its ordering logic is shared with the tested paths but has no runtime evidence here.
* Title-only detection relies on `source` labels and exact title/text equality; near-duplicate titles in a text field are not detected.
* The Streamlit UI does not yet expose bundle export/import buttons; the library and CLI provide it. UI wiring was left for integration to avoid conflicts with the QA workstream's `app.py` work.
* Scientific validation (independent gold labels, expert assessment of support/contradiction) remains open under G-26.


## 8. Streamlit project workflow

Open Projects, select a project, then expand the evidence bundle import/export section.

- Export creates a deterministic JSON bundle from the project's saved source-document evidence chunks. The UI displays the number of exportable passages and does not offer an empty export.
- Import accepts UTF-8 JSON up to 256 MB, rejects NaN/Infinity, validates the complete bundle with import_evidence_bundle, and stores normalized records as a separate imported_evidence_bundle project artefact.
- Re-importing the same content digest is idempotent and does not create a duplicate artefact.
- Imported bundles retain their context, content digest, passage hashes, document identity, page/character offsets and retrieval score availability. They are not silently converted into source-document records and do not claim scientific validity.


## Final application integration

The Projects page exports saved document evidence as a versioned bundle and imports validated bundles as separate project artefacts. Evidence Lab can load a stored bundle; it reconstructs the canonical bundle and verifies the stored content digest before passing the records to claim assessment. Page character offsets from PDF extraction are mapped into the bundle location fields, not left only in opaque provenance metadata.

The integrated browser suite validates this UI round trip and Evidence Lab loading. Chromium and WebKit each passed 26 scenarios in run 46747900942.
