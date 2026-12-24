"""Download a paper's free PDF into a project.

Only arXiv copies are downloaded: their host is on the research egress list. The
file is checked (a real, readable PDF whose first pages carry the paper's title)
before it is saved.
"""
from __future__ import annotations

import os
import re
import tempfile
from typing import Any, Callable, Mapping

from .document_ingestion import preflight_pdf
from .licence_lookup import ARXIV_HOST, arxiv_id_of

MAX_PDF_BYTES = 30_000_000


def fetch_arxiv_pdf(arxiv_id: str) -> bytes:
    from .secure_egress import managed_get
    response = managed_get(f"https://{ARXIV_HOST}/pdf/{arxiv_id}", timeout=60, max_response_bytes=MAX_PDF_BYTES,
                           allowed_hosts={ARXIV_HOST}, headers={"User-Agent": "ResearchWorkspace/2.0"})
    try:
        response.raise_for_status()
        return response.content
    finally:
        response.close()


def collect_pdf(store, project_id: str, paper: Mapping[str, Any], *,
                fetch: Callable[[str], bytes] = fetch_arxiv_pdf) -> dict[str, str]:
    """{status, message}. status is saved, manual (no downloadable copy) or failed."""
    arxiv_id = arxiv_id_of(paper)
    if not arxiv_id:
        return {"status": "manual", "message": "No arXiv copy found. Open the access link and upload the PDF."}
    try:
        content = fetch(arxiv_id)
    except Exception as exc:
        return {"status": "failed", "message": f"Download failed ({type(exc).__name__})."}
    if preflight_pdf(content).get("status") != "ok":
        return {"status": "failed", "message": "The downloaded file is not a readable PDF."}
    from .hierarchical_evidence import map_reduce_documents
    fd, path = tempfile.mkstemp(suffix=".pdf")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
        title = str(paper.get("title") or "")
        doc = map_reduce_documents([path], title or arxiv_id, ocr_if_needed=False)["documents"][0]
        squash = lambda value: re.sub(r"[\W_]+", "", str(value)).casefold()
        opening = squash(" ".join(page.get("text", "") for page in doc["pages"][:2]))
        if title and squash(title) not in opening:
            return {"status": "failed", "message": "The PDF's title does not match this paper, so it was not saved."}
        record = {"page_count": doc["page_count"], "characters_extracted": doc["characters_extracted"],
                  "pages": doc["pages"], "full_text": "\n\n".join(page.get("text", "") for page in doc["pages"]),
                  "ocr_pages": [], "ocr_errors": doc["extraction_warnings"]}
        store.save_document(project_id, f"arxiv_{arxiv_id.replace('/', '_')}.pdf", content, record, doc["evidence_chunks"])
    except Exception as exc:
        return {"status": "failed", "message": f"The PDF could not be saved ({type(exc).__name__})."}
    finally:
        os.unlink(path)
    return {"status": "saved", "message": "PDF saved to the project."}
