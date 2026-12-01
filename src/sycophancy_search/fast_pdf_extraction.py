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
import time


def _cache_key(path: Path, ocr: bool, lang: str) -> str:
    digest = sha256(path.read_bytes()).hexdigest()
    return sha256(f"{digest}|ocr={ocr}|lang={lang}".encode()).hexdigest()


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
    cache_path = None
    if cache_dir:
        cache_path = Path(cache_dir) / (_cache_key(path, ocr_if_needed, ocr_lang) + ".json")
        if cache_path.exists():
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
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

    for p in pages:
        p["characters"] = len(p["text"])
    full_text = "\n\n".join(f"[Page {p['page']}]\n{p['text']}" for p in pages if p["text"].strip())
    result = {
        "file_name": path.name,
        "file_sha256": sha256(path.read_bytes()).hexdigest(),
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
    if cache_path:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


def to_evidence_chunks(extraction: dict[str, Any], *, chunk_chars: int = 1400,
                       overlap: int = 180) -> list[dict[str, Any]]:
    """Convert extracted pages into bounded chunks with hash-bound page offsets.

    Offsets use Python Unicode code points and index the exact page text returned
    by extraction. Chunk text is an exact trimmed slice of that page text.
    """
    chunks: list[dict[str, Any]] = []
    for page in extraction.get("pages", []):
        text = page.get("text", "")
        if not isinstance(text, str):
            raise ValueError("Extracted page text must be a string before evidence chunking.")
        page_digest = sha256(text.encode("utf-8")).hexdigest()
        start = 0
        while start < len(text):
            end = min(len(text), start + max(200, chunk_chars))
            window = text[start:end]
            leading = len(window) - len(window.lstrip())
            body_start = start + leading
            body_end = start + len(window.rstrip())
            body = text[body_start:body_end]
            if body:
                ident = sha256(
                    f"{extraction.get('file_sha256')}|{page.get('page')}|{start}|{body}".encode()
                ).hexdigest()[:20]
                chunks.append({
                    "evidence_id": ident,
                    "paper_id": extraction.get("file_sha256", extraction.get("file_name", "uploaded-pdf")),
                    "title": extraction.get("file_name", ""),
                    "source": extraction.get("file_name", ""),
                    "page": page.get("page"),
                    "text": body,
                    "chunk_text_sha256": sha256(body.encode("utf-8")).hexdigest(),
                    "page_text_sha256": page_digest,
                    "page_text_length": len(text),
                    "page_char_start": body_start,
                    "page_char_end": body_end,
                    "quote_offset_unit": "unicode_code_points",
                    "extraction_method": page.get("method", "unknown"),
                })
            if end >= len(text):
                break
            start = max(start + 1, end - max(0, overlap))
    return chunks
