# Fast PDF Extraction and OCR

## Pipeline
1. Extract native PDF text first (PyMuPDF preferred; pypdf fallback).
2. Identify pages with sparse native text.
3. OCR only those pages, concurrently, using PyMuPDF rendering + pytesseract.
4. Preserve page numbers, extraction method, file SHA-256 and stable evidence chunk IDs.
5. Cache extraction results by file content and OCR configuration.

## Optional OCR system dependency
Python packages are listed as optional extraction dependencies in `requirements.txt`.
The Tesseract executable must also be installed on the host OS and available on PATH.
OCR is not downloaded or installed automatically.

## Speed design
- Native extraction before OCR avoids rendering ordinary digital PDFs.
- OCR only runs for sparse/image-only pages.
- OCR pages are processed concurrently with a bounded worker count.
- Content-addressed caching avoids repeat extraction.

## Limitations
- OCR quality depends on scan resolution, language packs and document quality.
- Tables and figures need dedicated structure extraction and human review.
- The extraction pipeline does not verify scientific claims.
- Uploaded files must be lawfully accessible to the user.

## Safe ingestion wrapper
`document_ingestion.ingest_pdf` adds pre-flight limits (size, pages, decompression bombs, encryption, malformed files), per-page OCR status, table/caption inventory without interpretation, untrusted-text flags and the digest/page link to the original document. See `docs/CLAIMS_INVESTIGATION_AND_INGESTION.md` for the support matrix.
