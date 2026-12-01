"""Fast, provenance-preserving PDF text extraction with optional OCR fallback.

Native text extraction is always attempted first. OCR is only invoked for pages
that appear image-only. OCR dependencies are optional and are never downloaded
or installed automatically. Results retain page-level provenance.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
from pathlib import Path
from typing import Any
import json
import os
import re
import tempfile
import time


_CACHE_SCHEMA = "sycophancy-pdf-extraction-cache"
_CACHE_SCHEMA_VERSION = 2


def _canonical_cache_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _cache_key(path: Path, ocr: bool, lang: str, *, ocr_dpi: int = 180,
               min_native_chars: int = 35, file_sha256: str | None = None) -> str:
    """Bind cached extraction to the PDF bytes and every output-affecting option."""
    digest = file_sha256 or sha256(path.read_bytes()).hexdigest()
    identity = {
        "schema": _CACHE_SCHEMA,
        "schema_version": _CACHE_SCHEMA_VERSION,
        "file_sha256": digest,
        "ocr_if_needed": ocr,
        "ocr_lang": lang,
        "ocr_dpi": ocr_dpi,
        "min_native_chars": min_native_chars,
    }
    return sha256(_canonical_cache_json(identity).encode("utf-8")).hexdigest()


def _cache_payload_sha256(payload: dict[str, Any]) -> str:
    return sha256(_canonical_cache_json(payload).encode("utf-8")).hexdigest()


def _read_cache(cache_path: Path, cache_key: str, file_sha256: str) -> dict[str, Any] | None:
    """Return only a structurally and checksum-verified cache payload.

    Invalid, truncated, stale or tampered cache files are treated as misses and
    rebuilt from the source PDF. The digest protects against accidental cache
    corruption; it is not a signature or proof of cache authorship.
    """
    try:
        envelope = json.loads(cache_path.read_text(encoding="utf-8"))
        if not isinstance(envelope, dict):
            return None
        if envelope.get("schema") != _CACHE_SCHEMA or envelope.get("schema_version") != _CACHE_SCHEMA_VERSION:
            return None
        if envelope.get("cache_key") != cache_key:
            return None
        payload = envelope.get("payload")
        if not isinstance(payload, dict) or envelope.get("payload_sha256") != _cache_payload_sha256(payload):
            return None
        if payload.get("file_sha256") != file_sha256:
            return None
        pages = payload.get("pages")
        if not isinstance(pages, list):
            return None
        page_count = payload.get("page_count")
        if isinstance(page_count, bool) or not isinstance(page_count, int) or page_count != len(pages):
            return None
        for index, page in enumerate(pages):
            if not isinstance(page, dict):
                return None
            page_number = page.get("page")
            if isinstance(page_number, bool) or not isinstance(page_number, int) or page_number != index + 1:
                return None
            text = page.get("text")
            if not isinstance(text, str):
                return None
            expected_page_hash = sha256(text.encode("utf-8")).hexdigest()
            if page.get("page_text_sha256") != expected_page_hash:
                return None
            characters = page.get("characters")
            if isinstance(characters, bool) or not isinstance(characters, int) or characters != len(text):
                return None
        expected_full_text = "\n\n".join(
            f"[Page {page['page']}]\n{page['text']}" for page in pages if page["text"].strip()
        )
        if payload.get("full_text") != expected_full_text:
            return None
        extracted_characters = payload.get("characters_extracted")
        if (
            isinstance(extracted_characters, bool)
            or not isinstance(extracted_characters, int)
            or extracted_characters != len(expected_full_text)
        ):
            return None
        return payload
    except (OSError, UnicodeError, TypeError, ValueError):
        return None


def _write_cache(cache_path: Path, cache_key: str, payload: dict[str, Any]) -> None:
    """Atomically persist a checksummed cache envelope."""
    envelope = {
        "schema": _CACHE_SCHEMA,
        "schema_version": _CACHE_SCHEMA_VERSION,
        "cache_key": cache_key,
        "payload_sha256": _cache_payload_sha256(payload),
        "payload": payload,
    }
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".pdf-cache-", suffix=".tmp", dir=cache_path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(envelope, handle, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, cache_path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _native_extract(path: Path) -> tuple[list[dict[str, Any]], int]:
    """Extract text page-by-page using PyMuPDF when installed, else pypdf."""
    pages: list[dict[str, Any]] = []
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(str(path))
        try:
            for i, page in enumerate(doc):
                text = page.get_text("text") or ""
                tables = []
                try:
                    finder = page.find_tables()
                    for table in finder.tables:
                        rows = table.extract()
                        if rows:
                            tables.append({"bbox": list(table.bbox) if table.bbox else None,
                                           "rows": rows, "row_count": len(rows),
                                           "column_count": max((len(r) for r in rows if r), default=0)})
                except Exception:
                    # Table detection is best-effort; preserve page text and report no inferred table.
                    tables = []
                images = []
                try:
                    for image in page.get_images(full=True):
                        images.append({"xref": image[0], "width": image[2], "height": image[3]})
                except Exception:
                    images = []
                pages.append({"page": i + 1, "text": text, "method": "pymupdf",
                              "tables": tables, "embedded_images": images})
            return pages, len(doc)
        finally:
            doc.close()
    except ImportError:
        pass
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("Install PyMuPDF or pypdf to extract PDF text.") from exc
    reader = PdfReader(str(path))
    for i, page in enumerate(reader.pages):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        pages.append({"page": i + 1, "text": text, "method": "pypdf", "tables": [], "embedded_images": []})
    return pages, len(reader.pages)


def _ocr_page(path: Path, page_index: int, lang: str, dpi: int) -> str:
    try:
        import fitz
        import pytesseract
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(
            "OCR fallback requires optional packages: PyMuPDF, pytesseract and Pillow, "
            "plus the Tesseract OCR system executable."
        ) from exc
    doc = fitz.open(str(path))
    try:
        page = doc.load_page(page_index)
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        return pytesseract.image_to_string(image, lang=lang) or ""
    finally:
        doc.close()


def extract_pdf(path: str | Path, *, ocr_if_needed: bool = True, ocr_lang: str = "eng",
                ocr_dpi: int = 180, max_workers: int = 4,
                cache_dir: str | Path | None = None,
                min_native_chars: int = 35) -> dict[str, Any]:
    """Extract a PDF quickly, using native text first and OCR only on sparse pages.

    Cache is content-addressed. OCR failures are reported per page; they do not
    silently turn missing text into verified evidence.
    """
    started = time.perf_counter()
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(path)
    if not isinstance(ocr_if_needed, bool):
        raise ValueError("ocr_if_needed must be a boolean")
    if not isinstance(ocr_lang, str) or not ocr_lang or ocr_lang != ocr_lang.strip():
        raise ValueError("ocr_lang must be a non-empty trimmed string")
    if isinstance(ocr_dpi, bool) or not isinstance(ocr_dpi, int) or ocr_dpi < 1:
        raise ValueError("ocr_dpi must be a positive integer")
    if isinstance(min_native_chars, bool) or not isinstance(min_native_chars, int) or min_native_chars < 0:
        raise ValueError("min_native_chars must be a non-negative integer")

    source_sha256 = sha256(path.read_bytes()).hexdigest()
    cache_key = _cache_key(
        path, ocr_if_needed, ocr_lang, ocr_dpi=ocr_dpi,
        min_native_chars=min_native_chars, file_sha256=source_sha256,
    )
    cache_path = Path(cache_dir) / (cache_key + ".json") if cache_dir else None
    if cache_path is not None and cache_path.exists():
        cached = _read_cache(cache_path, cache_key, source_sha256)
        if cached is not None:
            if sha256(path.read_bytes()).hexdigest() != source_sha256:
                raise RuntimeError("PDF changed while its cached extraction was being read; retry extraction.")
            cached["cache_hit"] = True
            cached["elapsed_seconds"] = round(time.perf_counter() - started, 4)
            return cached

    pages, page_count = _native_extract(path)
    sparse = [p["page"] - 1 for p in pages if len(re.sub(r"\s+", "", p["text"])) < min_native_chars]
    ocr_done, ocr_errors = [], []
    if ocr_if_needed and sparse:
        workers = max(1, min(int(max_workers), len(sparse), 8))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_ocr_page, path, idx, ocr_lang, ocr_dpi): idx for idx in sparse}
            for future in as_completed(futures):
                idx = futures[future]
                try:
                    text = future.result()
                    if text.strip():
                        pages[idx]["text"] = text
                        pages[idx]["method"] = "ocr"
                        ocr_done.append(idx + 1)
                    else:
                        ocr_errors.append({"page": idx + 1, "error": "OCR returned no text"})
                except Exception as exc:
                    ocr_errors.append({"page": idx + 1, "error": f"{type(exc).__name__}: {exc}"})

    if sha256(path.read_bytes()).hexdigest() != source_sha256:
        raise RuntimeError("PDF changed during extraction; retry so evidence provenance matches the source bytes.")

    for p in pages:
        if not isinstance(p.get("text"), str):
            raise ValueError("Extracted page text must be a string.")
        p["characters"] = len(p["text"])
        p["page_text_sha256"] = sha256(p["text"].encode("utf-8")).hexdigest()
    full_text = "\n\n".join(f"[Page {p['page']}]\n{p['text']}" for p in pages if p["text"].strip())
    result = {
        "file_name": path.name,
        "file_sha256": source_sha256,
        "page_count": page_count,
        "pages": pages,
        "full_text": full_text,
        "characters_extracted": len(full_text),
        "native_pages": sum(p["method"] in {"pymupdf", "pypdf"} and p["characters"] > 0 for p in pages),
        "ocr_pages": sorted(ocr_done),
        "ocr_errors": ocr_errors,
        "needs_ocr": [p["page"] for p in pages if not p["text"].strip()],
        "cache_hit": False,
        "elapsed_seconds": round(time.perf_counter() - started, 4),
        "limitations": [
            "Native PDF text extraction is preferred for speed and fidelity.",
            "OCR is attempted only for pages with sparse native text.",
            "Table extraction is best-effort and depends on PyMuPDF layout detection; validate every extracted cell against the PDF.",
            "Embedded image metadata is inventoried, but figure/chart interpretation and OCR of figure labels are not performed.",
        ],
    }
    if cache_path is not None:
        _write_cache(cache_path, cache_key, result)
    return result


def to_evidence_chunks(extraction: dict[str, Any], *, chunk_chars: int = 1400,
                       overlap: int = 180) -> list[dict[str, Any]]:
    """Convert extracted pages into bounded chunks with hash-bound page offsets.

    Offsets use Python Unicode code points and index the exact page text returned
    by extraction. Chunk text is an exact trimmed slice of that page text.
    Supplied page hashes, lengths and page locators are validated before any
    chunks are emitted; malformed source metadata is never silently repaired.
    """
    if not isinstance(extraction, dict):
        raise ValueError("PDF extraction result must be a mapping.")
    if isinstance(chunk_chars, bool) or not isinstance(chunk_chars, int) or chunk_chars < 1:
        raise ValueError("chunk_chars must be a positive integer.")
    effective_chunk_chars = max(200, chunk_chars)
    if isinstance(overlap, bool) or not isinstance(overlap, int) or overlap < 0:
        raise ValueError("overlap must be a non-negative integer.")
    if overlap >= effective_chunk_chars:
        raise ValueError("overlap must be smaller than the effective chunk size.")
    pages = extraction.get("pages", [])
    if not isinstance(pages, list):
        raise ValueError("Extracted pages must be a list.")
    chunks: list[dict[str, Any]] = []
    previous_page_number = 0
    for page in pages:
        if not isinstance(page, dict):
            raise ValueError("Each extracted page must be a mapping.")
        page_number = page.get("page")
        if (
            isinstance(page_number, bool)
            or not isinstance(page_number, int)
            or page_number < 1
            or page_number <= previous_page_number
        ):
            raise ValueError("Extracted page numbers must be positive, unique and strictly increasing integers.")
        previous_page_number = page_number
        text = page.get("text", "")
        if not isinstance(text, str):
            raise ValueError("Extracted page text must be a string before evidence chunking.")
        page_digest = sha256(text.encode("utf-8")).hexdigest()
        supplied_digest = page.get("page_text_sha256")
        if supplied_digest is not None and supplied_digest != page_digest:
            raise ValueError(f"Page {page_number} text does not match its supplied page_text_sha256.")
        for length_key in ("characters", "page_text_length"):
            if length_key in page:
                declared_length = page[length_key]
                if (
                    isinstance(declared_length, bool)
                    or not isinstance(declared_length, int)
                    or declared_length != len(text)
                ):
                    raise ValueError(f"Page {page_number} {length_key} does not match its extracted text.")
        extraction_method = page.get("method", "unknown")
        if (
            not isinstance(extraction_method, str)
            or not extraction_method
            or extraction_method != extraction_method.strip()
        ):
            raise ValueError(f"Page {page_number} extraction method must be a non-empty trimmed string.")
        start = 0
        while start < len(text):
            end = min(len(text), start + effective_chunk_chars)
            window = text[start:end]
            leading = len(window) - len(window.lstrip())
            body_start = start + leading
            body_end = start + len(window.rstrip())
            body = text[body_start:body_end]
            if body:
                ident = sha256(
                    f"{extraction.get('file_sha256')}|{page_number}|{start}|{body}".encode()
                ).hexdigest()[:20]
                chunks.append({
                    "evidence_id": ident,
                    "paper_id": extraction.get("file_sha256", extraction.get("file_name", "uploaded-pdf")),
                    "title": extraction.get("file_name", ""),
                    "source": extraction.get("file_name", ""),
                    "page": page_number,
                    "text": body,
                    "chunk_text_sha256": sha256(body.encode("utf-8")).hexdigest(),
                    "page_text_sha256": page_digest,
                    "page_text_length": len(text),
                    "page_char_start": body_start,
                    "page_char_end": body_end,
                    "quote_offset_unit": "unicode_code_points",
                    "extraction_method": extraction_method,
                })
            if end >= len(text):
                break
            start = max(start + 1, end - overlap)
    return chunks
