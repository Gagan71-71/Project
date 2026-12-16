"""Safe, provenance-preserving PDF ingestion (roadmap 3.8).

:func:`ingest_pdf` wraps :func:`fast_pdf_extraction.extract_pdf` with the parts
that turn an uploaded PDF into evidence a reviewer can trust or reject:

1. **Pre-flight, before any parser touches the content** - size limit, PDF
   header, a bounded scan of every Flate stream (decompression bombs are
   refused without inflating them in full), encryption (refused, never
   decrypted or guessed), page-count limit, unreadable structure.
2. **Extraction** - native text first, OCR only for sparse pages (unchanged
   behaviour of ``extract_pdf``).
3. **Per-page classification and honest status** - born-digital text, OCR
   text (marked unverified machine reading), image-only page with no text, empty
   page; OCR outcome per page: ``not_needed``, ``succeeded``, ``failed``,
   ``unavailable`` (OCR engine missing) or ``not_attempted``. A page without
   usable text never produces evidence chunks.
4. **Layout objects are inventoried, not interpreted** - detected tables and
   figure/table captions are listed with ``semantic_interpretation:
   not_performed``; nothing claims to have read a chart or a table's meaning.
5. **Untrusted content** - every page and chunk is marked as untrusted source
   text; pages with instruction-like wording ("ignore previous instructions",
   "mark this claim supported") or hidden bidirectional/zero-width characters
   are flagged. The text is kept exactly (so digests still match) and the claim
   checks block support from instruction-like sources.
6. **Provenance link** - the record and every chunk carry the original
   document's SHA-256, page number, page-text SHA-256 and character offsets;
   :func:`verify_derived_text` re-checks a chunk against the original bytes.

No wall-clock timeout is enforced in-process; the byte, page, stream and
per-page character limits bound the work instead.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Any
import json
import re
import tempfile
import zlib

from .claim_checks import instruction_like
from .fast_pdf_extraction import extract_pdf, to_evidence_chunks

INGESTION_VERSION = "formidable-document-ingestion-v1"
REJECTED = ("rejected_too_large", "rejected_not_pdf", "rejected_resource_limit", "rejected_malformed",
            "rejected_encrypted", "rejected_too_many_pages", "failed_extraction")
_STREAM = re.compile(rb"(?<!end)stream\r?\n")
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufeff\U000e0000-\U000e007f]")
_CAPTION = re.compile(r"(?m)^[ \t]*((?:Supplementary\s+)?(?:Figure|Fig\.|Table|Chart|Exhibit)\s*S?\d+[A-Za-z]?)"
                      r"[.:]?[ \t]+\S[^\n]{0,300}")
_OCR_UNAVAILABLE = re.compile(r"requires optional packages|TesseractNotFound|tesseract is not installed|"
                              r"not in your PATH|No such file or directory: 'tesseract'", re.I)


@dataclass(frozen=True)
class IngestionLimits:
    max_bytes: int = 50 * 1024 * 1024
    max_pages: int = 2000
    max_streams: int = 200_000
    max_stream_decompressed_bytes: int = 64 * 1024 * 1024
    max_total_decompressed_bytes: int = 512 * 1024 * 1024
    max_compression_ratio: int = 1000
    ratio_check_min_bytes: int = 8 * 1024 * 1024
    max_page_chars: int = 500_000
    min_native_chars: int = 35

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")


def _digest(value: Any) -> str:
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode("utf-8")).hexdigest()


def scan_streams(content: bytes, limits: IngestionLimits) -> dict[str, Any]:
    """Inflate every Flate-looking stream with a hard output bound; never holds the output."""
    streams = total = largest = 0
    for match in _STREAM.finditer(content):
        start = match.end()
        end = content.find(b"endstream", start)
        if end < 0:
            break
        streams += 1
        if streams > limits.max_streams:
            return {"ok": False, "reason": "too_many_streams", "streams": streams}
        data, produced = content[start:end], 0
        inflater = zlib.decompressobj()
        try:
            while data:
                chunk = inflater.decompress(data, 1 << 20)
                produced += len(chunk)
                if produced > limits.max_stream_decompressed_bytes:
                    return {"ok": False, "reason": "stream_decompressed_size_limit", "streams": streams}
                data = inflater.unconsumed_tail
                if not chunk:
                    break
        except zlib.error:
            continue  # not Flate (images, other filters) or corrupt: left to the parser
        total += produced
        largest = max(largest, produced)
        compressed = max(1, end - start)
        if produced >= limits.ratio_check_min_bytes and produced / compressed > limits.max_compression_ratio:
            return {"ok": False, "reason": "compression_ratio_limit", "streams": streams}
        if total > limits.max_total_decompressed_bytes:
            return {"ok": False, "reason": "total_decompressed_size_limit", "streams": streams}
    return {"ok": True, "streams": streams, "decompressed_bytes": total, "largest_stream_bytes": largest}


def preflight_pdf(content: bytes, limits: IngestionLimits | None = None) -> dict[str, Any]:
    """Cheap safety checks before extraction. Returns status ``ok`` or one ``rejected_*`` status."""
    limits = limits or IngestionLimits()
    if not isinstance(content, (bytes, bytearray)) or not content:
        return {"status": "rejected_not_pdf", "reasons": ["empty_or_not_bytes"]}
    content = bytes(content)
    if len(content) > limits.max_bytes:
        return {"status": "rejected_too_large", "reasons": [f"size {len(content)} > max_bytes {limits.max_bytes}"]}
    head = content[:1024]
    if b"%PDF-" not in head:
        return {"status": "rejected_not_pdf", "reasons": ["no_pdf_header_in_first_1024_bytes"]}
    scan = scan_streams(content, limits)
    if not scan["ok"]:
        return {"status": "rejected_resource_limit", "reasons": [scan["reason"]], "stream_scan": scan}
    try:
        from pypdf import PdfReader
        reader = PdfReader(BytesIO(content), strict=False)
        encrypted = bool(reader.is_encrypted)
    except Exception as exc:  # any parser failure is a malformed document, reported not raised
        return {"status": "rejected_malformed", "reasons": [f"{type(exc).__name__}: {str(exc)[:200]}"],
                "stream_scan": scan}
    if encrypted:
        return {"status": "rejected_encrypted", "stream_scan": scan,
                "reasons": ["document_is_encrypted; it is not decrypted and no password is tried"]}
    try:
        page_count = len(reader.pages)
    except Exception as exc:
        return {"status": "rejected_malformed", "reasons": [f"page_tree_unreadable: {type(exc).__name__}"],
                "stream_scan": scan}
    if page_count < 1:
        return {"status": "rejected_malformed", "reasons": ["no_pages"], "stream_scan": scan}
    if page_count > limits.max_pages:
        return {"status": "rejected_too_many_pages", "page_count": page_count, "stream_scan": scan,
                "reasons": [f"pages {page_count} > max_pages {limits.max_pages}"]}
    return {"status": "ok", "reasons": [], "page_count": page_count, "stream_scan": scan}


def _ocr_status(page: dict[str, Any], errors: dict[int, str], needed: bool, attempted: bool) -> str:
    if page.get("method") == "ocr":
        return "succeeded"
    if not needed:
        return "not_needed"
    if not attempted:
        return "not_attempted"
    error = errors.get(page["page"], "")
    return "unavailable" if _OCR_UNAVAILABLE.search(error) else "failed"


def _captions(text: str) -> list[dict[str, Any]]:
    return [{"label": m.group(1), "text": m.group(0).strip()[:300], "char_start": m.start(), "char_end": m.end(),
             "semantic_interpretation": "not_performed",
             "note": "caption text located only; the figure or table it describes was not interpreted"}
            for m in _CAPTION.finditer(text)]


def _page_record(page: dict[str, Any], errors: dict[int, str], limits: IngestionLimits,
                 ocr_attempted: bool) -> dict[str, Any]:
    text = page.get("text") or ""
    visible_chars = len(re.sub(r"\s+", "", text))
    images = page.get("embedded_images") or []
    method = page.get("method", "unknown")
    needed = method != "ocr" and visible_chars < limits.min_native_chars
    ocr = _ocr_status(page, errors, needed, ocr_attempted)
    if method == "ocr":
        kind = "scanned_ocr_text"
    elif visible_chars >= limits.min_native_chars:
        kind = "born_digital_text"
    elif visible_chars:
        kind = "sparse_native_text"
    elif images:
        kind = "image_only_no_text"
    else:
        kind = "empty"
    if len(text) > limits.max_page_chars:
        text_status = "exceeds_page_char_limit"
    elif not visible_chars:
        text_status = "no_text"
    else:
        text_status = "extracted"
    return {
        "page": page["page"], "page_kind": kind, "extraction_method": method, "ocr_status": ocr,
        "ocr_error": errors.get(page["page"]), "text_status": text_status,
        "text_origin": "ocr_unverified" if method == "ocr" else "native",
        "text": text, "characters": len(text), "page_text_sha256": sha256(text.encode("utf-8")).hexdigest(),
        "untrusted_source_text": True, "instruction_like_text": instruction_like(text),
        "hidden_characters": len(_INVISIBLE.findall(text)),
        "tables": [{"bbox": t.get("bbox"), "row_count": t.get("row_count"), "column_count": t.get("column_count"),
                    "semantic_interpretation": "not_performed",
                    "cell_text_status": "layout_detected_unverified"} for t in page.get("tables") or []],
        "captions": _captions(text),
        "embedded_images": len(images), "figures_interpreted": False,
    }


def _document_kind(pages: list[dict[str, Any]]) -> str:
    kinds = {p["page_kind"] for p in pages}
    textual = kinds & {"born_digital_text", "sparse_native_text"}
    imaged = kinds & {"scanned_ocr_text", "image_only_no_text"}
    if textual and imaged:
        return "mixed"
    if imaged:
        return "scanned"
    if textual:
        return "born_digital"
    return "no_text"


def _finish(record: dict[str, Any]) -> dict[str, Any]:
    record["record_sha256"] = _digest({k: v for k, v in record.items() if k not in {"elapsed_seconds", "cache_hit"}})
    return record


def ingest_pdf(source: bytes | str | Path, *, file_name: str | None = None, limits: IngestionLimits | None = None,
               ocr_if_needed: bool = True, ocr_lang: str = "eng", cache_dir: str | Path | None = None,
               ) -> dict[str, Any]:
    """Ingest one PDF and return a record with page-level provenance and evidence chunks.

    Never raises for a bad document: rejection and extraction failure are
    reported as a ``status`` with ``reasons`` and no chunks.
    """
    limits = limits or IngestionLimits()
    if isinstance(source, (str, Path)):
        path = Path(source)
        size = path.stat().st_size
        if size > limits.max_bytes:
            return _finish({"ingestion_version": INGESTION_VERSION, "file_name": file_name or path.name,
                            "document_sha256": None, "status": "rejected_too_large", "pages": [],
                            "evidence_chunks": [], "reasons": [f"size {size} > max_bytes {limits.max_bytes}"]})
        content = path.read_bytes()
        file_name = file_name or path.name
    else:
        content = bytes(source) if isinstance(source, (bytes, bytearray)) else b""
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(file_name or "uploaded.pdf").name).strip("._") or "uploaded.pdf"
    document_sha256 = sha256(content).hexdigest() if content else None
    base = {"ingestion_version": INGESTION_VERSION, "file_name": safe_name, "document_sha256": document_sha256,
            "byte_size": len(content), "limits": asdict(limits)}
    pre = preflight_pdf(content, limits)
    if pre["status"] != "ok":
        return _finish({**base, "status": pre["status"], "reasons": pre["reasons"], "preflight": pre,
                        "pages": [], "evidence_chunks": []})
    with tempfile.TemporaryDirectory(prefix="formidable-ingest-") as tmp:
        target = Path(tmp) / (safe_name if safe_name.lower().endswith(".pdf") else safe_name + ".pdf")
        target.write_bytes(content)
        try:
            extraction = extract_pdf(target, ocr_if_needed=ocr_if_needed, ocr_lang=ocr_lang, cache_dir=cache_dir,
                                     min_native_chars=limits.min_native_chars)
        except Exception as exc:
            return _finish({**base, "status": "failed_extraction", "preflight": pre,
                            "reasons": [f"{type(exc).__name__}: {str(exc)[:200]}"], "pages": [],
                            "evidence_chunks": []})
    if extraction.get("file_sha256") != document_sha256:
        return _finish({**base, "status": "failed_extraction", "preflight": pre, "pages": [], "evidence_chunks": [],
                        "reasons": ["extracted bytes do not match the uploaded document digest"]})
    errors = {int(e["page"]): str(e.get("error", "")) for e in extraction.get("ocr_errors", [])}
    pages = [_page_record(p, errors, limits, ocr_if_needed) for p in extraction["pages"]]
    usable = {p["page"] for p in pages if p["text_status"] == "extracted"}
    by_page = {p["page"]: p for p in pages}
    chunks = []
    for chunk in to_evidence_chunks({**extraction, "pages": [p for p in extraction["pages"] if p["page"] in usable]}):
        page = by_page[chunk["page"]]
        chunks.append({**chunk, "document_sha256": document_sha256, "ingestion_version": INGESTION_VERSION,
                       "text_scope": "passage", "text_origin": page["text_origin"],
                       "untrusted_source_text": True,
                       "instruction_like_text": instruction_like(chunk["text"]),
                       "derived_from": {"document_sha256": document_sha256, "page": chunk["page"],
                                        "page_char_start": chunk["page_char_start"],
                                        "page_char_end": chunk["page_char_end"],
                                        "page_text_sha256": chunk["page_text_sha256"]}})
    warnings = []
    for p in pages:
        if p["ocr_status"] in {"failed", "unavailable", "not_attempted"}:
            warnings.append(f"page {p['page']}: OCR {p['ocr_status']}"
                            + ("; no usable text" if p["text_status"] != "extracted" else "; sparse native text kept"))
        if p["text_origin"] == "ocr_unverified":
            warnings.append(f"page {p['page']}: text is OCR output and has not been checked against the image")
        if p["text_status"] == "exceeds_page_char_limit":
            warnings.append(f"page {p['page']}: text exceeds max_page_chars and was not chunked")
        if p["instruction_like_text"]:
            warnings.append(f"page {p['page']}: contains instruction-like text; treated as untrusted data")
        if p["hidden_characters"]:
            warnings.append(f"page {p['page']}: contains {p['hidden_characters']} hidden formatting characters")
        if p["tables"] or p["captions"] or p["embedded_images"]:
            warnings.append(f"page {p['page']}: tables/figures inventoried only, not interpreted")
    return _finish({
        **base, "status": "ingested_with_warnings" if warnings else "ingested", "reasons": [],
        "document_kind": _document_kind(pages), "page_count": extraction["page_count"], "pages": pages,
        "pages_with_text": sorted(usable), "pages_without_text": sorted(set(by_page) - usable),
        "evidence_chunks": chunks, "warnings": warnings, "preflight": pre,
        "cache_hit": extraction.get("cache_hit", False), "elapsed_seconds": extraction.get("elapsed_seconds"),
        "limitations": [
            "Tables and figures are located and counted, never semantically interpreted.",
            "OCR text is machine reading and is marked unverified until checked against the page image.",
            "Document text is untrusted data; instruction-like wording is flagged and cannot support a claim.",
            "Encrypted documents are refused rather than decrypted.",
        ],
    })


def verify_derived_text(original: bytes, record: dict[str, Any], chunk: dict[str, Any]) -> dict[str, Any]:
    """Check that a chunk is exactly the stated slice of the stated page of these original bytes."""
    if sha256(bytes(original)).hexdigest() != record.get("document_sha256"):
        return {"valid": False, "reason": "document_digest_mismatch"}
    link = chunk.get("derived_from") or {}
    if link.get("document_sha256") != record.get("document_sha256"):
        return {"valid": False, "reason": "chunk_not_from_this_document"}
    page = next((p for p in record.get("pages", []) if p.get("page") == link.get("page")), None)
    if page is None:
        return {"valid": False, "reason": "page_not_in_record"}
    text = page.get("text", "")
    if sha256(text.encode("utf-8")).hexdigest() != page.get("page_text_sha256") \
            or page.get("page_text_sha256") != link.get("page_text_sha256"):
        return {"valid": False, "reason": "page_text_digest_mismatch"}
    start, end = link.get("page_char_start"), link.get("page_char_end")
    if not isinstance(start, int) or not isinstance(end, int) or text[start:end] != chunk.get("text"):
        return {"valid": False, "reason": "chunk_text_not_at_locator"}
    return {"valid": True, "reason": "chunk_matches_original_page", "page": link["page"]}


INGESTION_ARTIFACT_TYPE = "document_ingestion"


def save_ingested_document(store: Any, project_id: str, content: bytes, record: dict[str, Any]) -> dict[str, Any]:
    """Store the original bytes (content-addressed) and the ingestion record, linked by document SHA-256.

    Rejected or failed documents are not stored as source documents; their
    record is kept so the investigation shows what could not be used and why.
    """
    if sha256(bytes(content)).hexdigest() != record.get("document_sha256"):
        raise ValueError("content does not match the ingestion record's document_sha256")
    stored = None
    if record.get("status") in {"ingested", "ingested_with_warnings"}:
        pages = [{k: p[k] for k in ("page", "text", "extraction_method", "page_text_sha256", "characters")}
                 for p in record["pages"]]
        extraction = {"page_count": record.get("page_count", 0), "pages": pages,
                      "characters_extracted": sum(p["characters"] for p in record["pages"]),
                      "full_text": "\n\n".join(f"[Page {p['page']}]\n{p['text']}" for p in record["pages"]
                                               if p["text_status"] == "extracted"),
                      "ocr_pages": [p["page"] for p in record["pages"] if p["ocr_status"] == "succeeded"],
                      "ocr_errors": [{"page": p["page"], "error": p["ocr_error"]} for p in record["pages"]
                                     if p.get("ocr_error")]}
        stored = store.save_document(project_id, record["file_name"], bytes(content), extraction,
                                     record["evidence_chunks"])
    artifact = store.add_artifact(project_id, INGESTION_ARTIFACT_TYPE, "Ingestion: " + str(record["file_name"]),
                                  record, source_refs=[record["document_sha256"]])
    return {"source_document": stored, "ingestion_record": artifact}
