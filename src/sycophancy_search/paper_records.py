"""Receipts, PDF tracking and the per-study health report kept with a saved paper.

A receipt records what went into one full-paper analysis. It is captured while the
analysis runs, because the model and instructions can change later, and sealed when
the reader saves the analysis as final.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from .dataset_provenance import build_dataset_provenance_manifest
from .evidence_integrity_profile import build_evidence_integrity_profile
from .scientific_assurance import build_reproducibility_manifest


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash(value: Any) -> str:
    raw = value if isinstance(value, bytes) else (
        value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True,
                                                        separators=(",", ":"), default=str)).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class RecordingClient:
    """Passes calls to the model client and keeps the instructions actually sent."""

    def __init__(self, client: Any):
        self._client, self.prompts = client, {}

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)

    def complete_json(self, system: str, payload: dict[str, Any]) -> Any:
        self.prompts["instructions_" + _hash(system)[:12]] = system
        return self._client.complete_json(system, payload)

    def complete_json_with_images(self, system: str, payload: dict[str, Any], images: list[bytes]) -> Any:
        self.prompts["instructions_" + _hash(system)[:12]] = system
        return self._client.complete_json_with_images(system, payload, images)


def provenance(extraction: Mapping[str, Any], source: Mapping[str, Any], unread: Sequence[Any] = ()) -> dict[str, Any]:
    """Which PDF was read, page by page. Where it first came from and reuse rights are not established here."""
    pages = [{"page": p.get("page"), "sha256": _hash(str(p.get("text") or ""))}
             for p in extraction.get("pages") or [] if str(p.get("text") or "").strip()]
    total = extraction.get("page_count") or len(extraction.get("pages") or [])
    return {"file_name": source.get("file_name") or "paper.pdf", "sha256": source.get("sha256"),
            "origin": source.get("origin") or "not recorded", "added_at": _now(), "pages_total": total,
            "pages_read": len([p for p in pages if p["page"] not in set(unread)]), "pages": pages}


def receipt(item: Mapping[str, Any], extraction: Mapping[str, Any], source: Mapping[str, Any], *,
            model: str, prompts: Mapping[str, str], why: str) -> dict[str, Any]:
    title = str(item.get("title") or "Untitled")
    rows = [{"evidence_id": f"page-{p.get('page')}", "paper_id": str(item.get("doi") or title),
             "text": str(p.get("text") or ""), "page": p.get("page"), "section": p.get("section")}
            for p in extraction.get("pages") or [] if str(p.get("text") or "").strip()]
    return build_reproducibility_manifest(
        research_question=why.strip() or f"Full paper analysis: {title}",
        papers=[{k: item.get(k) for k in ("title", "doi", "url", "year", "abstract") if item.get(k)}],
        evidence_rows=rows,
        source_documents=[{"file_name": source.get("file_name"), "file_sha256": source.get("sha256"),
                           "access_scope": source.get("origin")}],
        model={"model": model}, prompts=dict(prompts),
        parameters={"reader_question": why.strip(), "passage_count": len(rows)},
        software_versions={"python": sys.version.split()[0], "application": "Formidable Research Workspace"},
    )


def seal(entry: Mapping[str, Any]) -> dict[str, Any]:
    """Tie the receipt to the exact findings the reader approved."""
    result = entry.get("result") or {}
    approved = {k: result.get(k) for k in ("claims", "causal", "study", "figures")}
    for key in ("sections", "breakdowns", "section_context", "assessments", "not_applicable"):
        if key in result:
            approved[key] = result[key]
    approved["receipt"] = (entry.get("receipt") or {}).get("manifest_sha256")
    return {"sealed_at": _now(), "approved_sha256": _hash(approved)}


def receipt_file(entry: Mapping[str, Any]) -> dict[str, Any]:
    result = entry.get("result") or {}
    return {"receipt": entry.get("receipt"), "pdf": entry.get("provenance"), "seal": entry.get("seal"),
            "status": entry.get("status"), "analysed_at": entry.get("at"),
            "findings": {k: result.get(k) for k in ("claims", "causal", "study", "figures",
                                                    *[k for k in ("sections", "breakdowns", "section_context", "assessments",
                                                                  "not_applicable") if k in result])}}


# --------------------------------------------------------------------------- health report
FIELD_LABELS = {"design": "Study type", "sample_size_total": "People or samples at the start",
                "sample_size_analysed": "People or samples analysed", "records_analysed": "Records or articles analysed",
                "effect_estimate": "Size of the effect", "confidence_interval": "Precision (confidence interval)",
                "p_value": "p-value"}
_PARTICIPANT_FIELDS = ("sample_size_total", "sample_size_analysed", "effect_estimate", "confidence_interval", "p_value")
_DESIGNS = (("scientometric", "published_review"), ("bibliometric", "published_review"),
            ("systematic review", "systematic_review"), ("meta-analysis", "systematic_review"),
            ("meta analysis", "systematic_review"), ("scoping review", "published_review"),
            ("literature review", "published_review"), ("cluster random", "cluster_randomized_trial"),
            ("random", "randomized_trial"), ("diagnostic", "diagnostic_accuracy"),
            ("prediction model", "prediction_model"), ("qualitative", "qualitative"), ("case report", "case_report"),
            ("cohort", "cohort_study"), ("case-control", "case_control"), ("case control", "case_control"))


def design_key(text: Any) -> str:
    value = str(text or "").casefold()
    if re.search(r"\b(non|not)[- ]?random", value):
        return "nonrandomized_intervention"
    return next((key for word, key in _DESIGNS if word in value), "unknown")


def _count(value: Any) -> int | None:
    """A count only when the text holds exactly one whole number; anything else is left for the reader."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    found = re.findall(r"\d[\d,]*(?:\.\d+)?", str(value or ""))
    return int(found[0].replace(",", "")) if len(found) == 1 and "." not in found[0] else None


def health_report(item: Mapping[str, Any], result: Mapping[str, Any]) -> dict[str, Any]:
    study, evidence = result.get("study") or {}, result.get("study_evidence") or {}
    corrections = item.get("integrity_corrections") or {}
    values = {f: corrections.get(f, study.get(f)) for f in FIELD_LABELS}
    design = design_key(values["design"])
    review = design in {"published_review", "systematic_review"}
    rows = []
    for field, label in FIELD_LABELS.items():
        if review and field in _PARTICIPANT_FIELDS:
            continue
        if not review and field == "records_analysed" and values[field] is None:
            continue
        quote = (evidence.get(field) or [{}])[0]
        rows.append({"field": field, "label": label, "value": values[field], "corrected": field in corrections,
                     "quote": None if field in corrections else quote.get("quote"),
                     "page": None if field in corrections else quote.get("page")})
    total, analysed = _count(values["sample_size_total"]), _count(values["sample_size_analysed"])
    flags = []
    if not review and total is not None and analysed is not None and analysed != total:
        flags.append(f"{total - analysed} participants or samples were not analysed." if total > analysed
                     else "More were analysed than the study says it started with. Check the numbers.")
    record = {"study_design": design if design != "published_review" else "unknown", "doi": item.get("doi")}
    if total is not None:
        record["sample_size_total"] = total
    if analysed is not None:
        record["sample_size_analysed"] = analysed
    framework = build_evidence_integrity_profile(record).get("recommended_appraisal_framework")
    return {"rows": rows, "flags": flags, "review_of_articles": review, "framework": framework}


# --------------------------------------------------------------------------- multi-PDF collections
def collection_manifest(documents: Sequence[Mapping[str, Any]], contents: Sequence[bytes], *,
                        ocr: bool, question: str) -> dict[str, Any]:
    """PDF tracking for a multi-PDF collection, built as soon as it has been extracted."""
    ingested = _now()
    sources, records, total = [], [], 0
    for index, (doc, raw) in enumerate(zip(documents, contents)):
        digest = _hash(raw)
        source_id = "upload-" + digest
        sources.append({"source_id": source_id, "origin_type": "user_upload", "source_uri": None,
                        "retrieved_at": None, "source_time_status": "unknown", "ingested_at": ingested,
                        "retrieval_method": "streamlit_user_upload", "provider": "user_supplied",
                        "file_name": str(doc.get("file_name") or f"uploaded-{index + 1}.pdf"),
                        "media_type": "application/pdf", "sha256": digest, "byte_size": len(raw),
                        "license_status": "not_assessed", "access_scope": "user_uploaded_for_analysis"})
        pages = doc.get("pages", [])
        total += len(pages)
        for page in pages:
            text = str(page.get("text") or "")
            if text:
                page_hash = _hash(text)
                records.append({"record_id": f"{digest}:page:{page.get('page')}", "source_id": source_id,
                                "source_locator": f"pdf_page:{page.get('page')}",
                                "source_record_sha256": page_hash, "record_sha256": page_hash,
                                "transformation_event_ids": ["pdf-extraction"]})
    dataset_hash = _hash({"sources": [{"source_id": s["source_id"], "sha256": s["sha256"]} for s in sources],
                          "records": records})
    event = {"event_id": "pdf-extraction", "operation": "extract_pdf_pages_and_build_evidence_records",
             "executed_at": ingested, "code_revision": "not_recorded",
             "input_sha256": [s["sha256"] for s in sources], "output_sha256": dataset_hash,
             "parameters_sha256": _hash({"workflow": "hierarchical_multi_pdf_extraction", "ocr_requested": ocr,
                                         "page_record_policy": "nonempty_extracted_page_text"}),
             "records_in": total, "records_out": len(records), "records_excluded": max(total - len(records), 0)}
    return build_dataset_provenance_manifest(
        dataset_id="pdf-corpus-" + dataset_hash[:16], dataset_name="Uploaded multi-PDF research corpus",
        sources=sources, transformations=[event], records=records, final_dataset_sha256=dataset_hash,
        created_at=ingested,
        metadata={"research_question": question,
                  "extraction_warnings": [w for d in documents for w in (d.get("extraction_warnings") or [])]})
