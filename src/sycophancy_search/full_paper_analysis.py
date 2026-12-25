"""Read a whole paper and pull out evidence claims and causal claims.

Reuses the existing extractors: every claim must carry a verbatim quote found in the
page text, and causal claims get a second Gatekeeper pass. Pages that were OCR-read,
hold tables or hold images are flagged so a person checks them by eye. Figures are
read separately, as pictures (see ``figure_reading``).
"""
from __future__ import annotations

import os
import re
import tempfile
from typing import Any, Callable, Mapping

from .causal_ingestion import adjudicate_causal_propositions, assign_source_evidence_ids, extract_causal_propositions
from .model_orchestration import extract_scientific_evidence

BATCH_CHARS = 12_000
MAX_CALLS = 200


def model_client():
    """The same light Claude model NeuroSync uses (``haiku`` unless NEUROSYNC_CLAUDE_MODEL says otherwise)."""
    from .causal_engine_service import default_client
    return default_client(max_calls=MAX_CALLS)


def _squash(value: Any) -> str:
    return re.sub(r"[\W_]+", "", str(value or "")).casefold()


def title_matches(extraction: Mapping[str, Any], title: str) -> bool:
    opening = _squash(" ".join(p.get("text", "") for p in (extraction.get("pages") or [])[:2]))
    return bool(_squash(title)) and _squash(title) in opening


def extract_bytes(content: bytes, cache_dir=None) -> dict[str, Any]:
    from .fast_pdf_extraction import extract_pdf
    fd, path = tempfile.mkstemp(suffix=".pdf")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
        result = extract_pdf(path, ocr_if_needed=True, cache_dir=cache_dir)
    finally:
        os.unlink(path)
    if not any(str(p.get("text") or "").strip() for p in result.get("pages") or []):
        raise ValueError("No readable text in this PDF. If it is scanned, OCR (Tesseract) must be installed.")
    return result


def saved_document(project: Mapping[str, Any], item: Mapping[str, Any]) -> dict[str, Any] | None:
    """The project's stored PDF for this paper: the one linked to it, else one whose title matches."""
    documents = [a for a in project.get("artifacts", []) if a.get("type") == "source_document"]
    linked = next((a for a in documents if a.get("id") == item.get("full_text_artifact_id")), None)
    return linked or next((a for a in documents if title_matches(a.get("payload") or {}, item.get("title", ""))), None)


def page_flags(page: Mapping[str, Any]) -> list[str]:
    flags = []
    if page.get("method") == "ocr":
        flags.append("scanned page (OCR)")
    if page.get("tables"):
        flags.append("page has a table")
    if page.get("embedded_images"):
        flags.append("page has a figure or image")
    return flags


def _batches(pages):
    batch, size = [], 0
    for page in pages:
        length = len(page.get("text", ""))
        if batch and size + length > BATCH_CHARS:
            yield batch
            batch, size = [], 0
        batch.append(page)
        size += length
    if batch:
        yield batch


def analyse(client, extraction: Mapping[str, Any], paper_id: str, *,
            progress: Callable[[dict[str, Any], float], None] | None = None,
            question: str = "") -> dict[str, Any]:
    """Extract from every page. A failed batch is reported with its pages, never hidden."""
    pages = assign_source_evidence_ids(extraction.get("pages") or [], paper_id)
    if not pages:
        raise ValueError("No page text to analyse.")
    flags = {p.get("page"): page_flags(p) for p in pages}
    result: dict[str, Any] = {"claims": [], "causal": [], "study": {}, "study_evidence": {}, "unread_pages": [], "errors": [],
                              "pages_total": extraction.get("page_count") or len(pages),
                              "model": getattr(client, "model", "")}
    batches = list(_batches(pages))
    for number, batch in enumerate(batches, 1):
        numbers = [p.get("page") for p in batch]
        try:
            found = extract_scientific_evidence(client, batch, question=question.strip())
            for claim in found["claims"]:
                first = claim["evidence"][0]
                result["claims"].append({"statement": claim["statement"], "type": claim["claim_type"],
                                         "quote": first["quote"], "page": first["page"],
                                         "check": flags.get(first["page"], [])})
            for key, value in found["study"].items():
                if value is not None:
                    result["study"].setdefault(key, value)
                    result["study_evidence"].setdefault(key, found.get("study_evidence", {}).get(key, []))
        except Exception as exc:
            result["unread_pages"].extend(numbers)
            result["errors"].append(f"Evidence claims, pages {numbers}: {type(exc).__name__}: {exc}")
        try:
            causal = extract_causal_propositions(client, batch, paper_id, model_name=getattr(client, "model", None))
            try:
                causal = adjudicate_causal_propositions(client, causal, batch, paper_id=paper_id)
            except Exception as exc:
                result["errors"].append(f"Second check, pages {numbers}: {type(exc).__name__}: {exc}")
            for row in causal.get("causal_propositions", []):
                result["causal"].append({**row, "check": flags.get(row.get("page"), [])})
        except Exception as exc:
            result["unread_pages"].extend(numbers)
            result["errors"].append(f"Causal claims, pages {numbers}: {type(exc).__name__}: {exc}")
        if progress:
            progress(result, number / len(batches))
    result["unread_pages"] = sorted(set(result["unread_pages"]))
    if len(result["errors"]) >= 2 * len(batches) and not result["claims"] and not result["causal"]:
        raise RuntimeError(result["errors"][0])
    return result
