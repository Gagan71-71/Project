"""Versioned, integrity-checked export/import of passage evidence.

An evidence bundle carries every passage needed to re-run or audit a claim
assessment without losing identity or provenance:

* stable evidence IDs (and whether each was supplied or derived from content);
* document identity: document SHA-256, DOI (as supplied and canonical form) and
  source URL (as supplied and conservative canonical form);
* location: page range, character offsets and the offset unit;
* the exact passage text and its SHA-256;
* retrieval method, rank and score *availability* — an absent score is recorded
  as ``not_reported`` and is never replaced by a number;
* any further provenance fields, verbatim.

Export is deterministic: records are ordered by evidence ID and the bundle's
``content_sha256`` covers the canonical JSON of the schema, context and records
(``generated_at`` is excluded). Import fails closed on any integrity problem
rather than repairing or dropping data, and ``export(import(bundle))``
reproduces the same ``content_sha256``.

This module validates provenance and integrity only. It does not establish
that any passage is scientifically correct or that it supports a claim.
"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from hashlib import sha256
from numbers import Real
from pathlib import Path
from typing import Any, Iterable

from .benchmark import _canonical_doi, _canonical_url_identity
from .evidence_intelligence import EvidenceItem, passage_sha256

SCHEMA = "research-evidence-bundle"
SCHEMA_VERSION = 1
MAX_BUNDLE_BYTES = 256 * 1024 * 1024
_HEX64 = re.compile(r"[0-9a-f]{64}")
_SCORE_STATUSES = {"available", "not_reported"}


class EvidenceBundleError(ValueError):
    """Raised when a bundle cannot be exported or imported without losing integrity."""


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _content_digest(context: dict[str, Any], records: list[dict[str, Any]]) -> str:
    payload = {"schema": SCHEMA, "schema_version": SCHEMA_VERSION, "context": context, "records": records}
    return sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _canonical_url(value: str) -> str:
    identity = _canonical_url_identity(value)
    return identity[len("url:"):] if identity.startswith("url:") else ""


def _finite_score(value: Any, evidence_id: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise EvidenceBundleError(f"Retrieval score for {evidence_id!r} must be a finite number")
    score = float(value)
    if not math.isfinite(score):
        raise EvidenceBundleError(f"Retrieval score for {evidence_id!r} must be a finite number")
    return score


def _retrieval_block(row: dict[str, Any], evidence_id: str) -> dict[str, Any] | None:
    method = row.get("candidate_method") or row.get("retrieval_mode") or row.get("retrieval_method")
    has_score = any(row.get(k) is not None for k in ("candidate_score", "retrieval_score"))
    rank = row.get("rank")
    if method is None and not has_score and rank is None:
        return None
    if method is not None and (not isinstance(method, str) or not method.strip()):
        raise EvidenceBundleError(f"Retrieval method for {evidence_id!r} must be a non-empty string")
    if rank is not None and (isinstance(rank, bool) or not isinstance(rank, int) or rank < 1):
        raise EvidenceBundleError(f"Retrieval rank for {evidence_id!r} must be a positive integer")
    declared = row.get("score_status")
    if has_score:
        raw = row.get("candidate_score") if row.get("candidate_score") is not None else row.get("retrieval_score")
        score: float | None = _finite_score(raw, evidence_id)
        status = "available"
        if declared not in (None, "available"):
            raise EvidenceBundleError(f"Evidence {evidence_id!r} declares score_status {declared!r} but carries a score")
    else:
        score, status = None, "not_reported"
        if declared not in (None, "not_reported"):
            raise EvidenceBundleError(f"Evidence {evidence_id!r} declares an available score but none was supplied")
    return {"method": method, "score": score, "score_status": status, "rank": rank}


def _export_record(row: dict[str, Any]) -> dict[str, Any]:
    if isinstance(row, EvidenceItem):
        from dataclasses import asdict
        row = asdict(row)
    if not isinstance(row, dict):
        raise EvidenceBundleError("Evidence rows must be mappings or EvidenceItem instances")
    try:
        item = EvidenceItem.from_dict(row)
    except (TypeError, ValueError) as exc:
        raise EvidenceBundleError(str(exc)) from exc
    eid = item.evidence_id
    if not eid or eid != eid.strip():
        raise EvidenceBundleError("Evidence IDs must be non-empty trimmed strings")

    doi_canonical = _canonical_doi(item.doi) if item.doi else ""
    if item.doi and not doi_canonical:
        raise EvidenceBundleError(f"Evidence {eid!r} has a DOI that is not a valid DOI: {item.doi!r}")
    url_canonical = _canonical_url(item.url) if item.url else ""
    if item.url and not url_canonical:
        raise EvidenceBundleError(f"Evidence {eid!r} has a source URL that is not a valid HTTP(S) URL")
    if item.document_sha256 and not _HEX64.fullmatch(item.document_sha256):
        raise EvidenceBundleError(f"Evidence {eid!r} document_sha256 must be 64 lowercase hex characters")

    return {
        "evidence_id": eid,
        "evidence_id_origin": item.evidence_id_origin,
        "paper_id": item.paper_id,
        "title": item.title,
        "source": item.source,
        "entity": item.entity,
        "document": {
            "document_sha256": item.document_sha256 or None,
            "doi": item.doi or None,
            "doi_canonical": doi_canonical or None,
            "url": item.url or None,
            "url_canonical": url_canonical or None,
        },
        "location": {
            "page": item.page, "page_end": item.page_end,
            "char_start": item.char_start, "char_end": item.char_end,
            "offset_unit": item.offset_unit or None,
        },
        "text": item.text,
        "passage_sha256": item.passage_sha256,
        "extraction_method": item.extraction_method or None,
        "retrieval": _retrieval_block(row, eid),
        "provenance": item.provenance,
    }


def export_evidence_bundle(rows: Iterable[dict[str, Any] | EvidenceItem], *,
                           context: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a deterministic, integrity-checked bundle from evidence rows.

    Rows may be evidence chunks, ``EvidenceItem`` objects, retrieval candidates
    (with ``candidate_score``/``candidate_method``) or ``EvidenceRetriever`` hits
    (with ``retrieval_score``/``retrieval_mode``). Byte-identical duplicates
    collapse to one record and are counted; an evidence ID reused for different
    content is rejected.
    """
    context = dict(context or {})
    try:
        _canonical_json(context)
    except (TypeError, ValueError) as exc:
        raise EvidenceBundleError("Bundle context must be JSON-serializable without NaN/Infinity") from exc

    by_id: dict[str, dict[str, Any]] = {}
    duplicates = 0
    for row in rows:
        record = _export_record(row)
        existing = by_id.get(record["evidence_id"])
        if existing is None:
            by_id[record["evidence_id"]] = record
        elif _canonical_json(existing) == _canonical_json(record):
            duplicates += 1
        else:
            raise EvidenceBundleError(
                f"Conflicting evidence records share evidence_id {record['evidence_id']!r}")
    records = [by_id[k] for k in sorted(by_id)]
    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "context": context,
        "record_count": len(records),
        "duplicates_collapsed": duplicates,
        "content_sha256": _content_digest(context, records),
        "integrity_scope": "provenance and content integrity only; not scientific validity",
        "records": records,
    }


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise EvidenceBundleError(message)


def _check_record(record: Any, index: int) -> dict[str, Any]:
    _require(isinstance(record, dict), f"Record {index} must be an object")
    eid = record.get("evidence_id")
    _require(isinstance(eid, str) and bool(eid) and eid == eid.strip(), f"Record {index} has an invalid evidence_id")
    where = f"Evidence {eid!r}"
    required = {"evidence_id_origin", "paper_id", "title", "source", "entity", "document", "location",
                "text", "passage_sha256", "extraction_method", "retrieval", "provenance"}
    missing = required - record.keys()
    _require(not missing, f"{where} is missing fields: {sorted(missing)}")
    _require(not (record.keys() - required - {"evidence_id"}), f"{where} has unknown fields")
    text = record["text"]
    _require(isinstance(text, str), f"{where} text must be a string")
    _require(record["passage_sha256"] == passage_sha256(text), f"{where} passage text does not match passage_sha256")
    _require(isinstance(record["provenance"], dict), f"{where} provenance must be an object")

    document = record["document"]
    _require(isinstance(document, dict) and set(document) == {"document_sha256", "doi", "doi_canonical", "url", "url_canonical"},
             f"{where} document block is malformed")
    if document["document_sha256"] is not None:
        _require(isinstance(document["document_sha256"], str) and bool(_HEX64.fullmatch(document["document_sha256"])),
                 f"{where} document_sha256 is malformed")
    if document["doi"] is None:
        _require(document["doi_canonical"] is None, f"{where} has a canonical DOI without a DOI")
    else:
        _require(isinstance(document["doi"], str) and _canonical_doi(document["doi"]) == document["doi_canonical"]
                 and bool(document["doi_canonical"]), f"{where} DOI does not match its canonical form")
    if document["url"] is None:
        _require(document["url_canonical"] is None, f"{where} has a canonical URL without a URL")
    else:
        _require(isinstance(document["url"], str) and _canonical_url(document["url"]) == document["url_canonical"]
                 and bool(document["url_canonical"]), f"{where} URL does not match its canonical form")

    location = record["location"]
    _require(isinstance(location, dict) and set(location) == {"page", "page_end", "char_start", "char_end", "offset_unit"},
             f"{where} location block is malformed")
    for name in ("page", "page_end"):
        value = location[name]
        _require(value is None or (isinstance(value, int) and not isinstance(value, bool) and value >= 1),
                 f"{where} {name} must be a positive integer or null")
    for name in ("char_start", "char_end"):
        value = location[name]
        _require(value is None or (isinstance(value, int) and not isinstance(value, bool) and value >= 0),
                 f"{where} {name} must be a non-negative integer or null")
    if location["page"] is not None and location["page_end"] is not None:
        _require(location["page_end"] >= location["page"], f"{where} page_end precedes page")
    if location["char_start"] is not None and location["char_end"] is not None:
        _require(location["char_end"] >= location["char_start"], f"{where} char_end precedes char_start")

    retrieval = record["retrieval"]
    if retrieval is not None:
        _require(isinstance(retrieval, dict) and set(retrieval) == {"method", "score", "score_status", "rank"},
                 f"{where} retrieval block is malformed")
        _require(retrieval["score_status"] in _SCORE_STATUSES, f"{where} has an unknown score_status")
        if retrieval["score_status"] == "available":
            _finite_score(retrieval["score"], eid)
        else:
            _require(retrieval["score"] is None, f"{where} reports a score with status not_reported")
        rank = retrieval["rank"]
        _require(rank is None or (isinstance(rank, int) and not isinstance(rank, bool) and rank >= 1),
                 f"{where} retrieval rank must be a positive integer or null")
    return record


def _flatten(record: dict[str, Any]) -> dict[str, Any]:
    document, location, retrieval = record["document"], record["location"], record["retrieval"]
    row: dict[str, Any] = {
        "evidence_id": record["evidence_id"],
        "evidence_id_origin": record["evidence_id_origin"],
        "paper_id": record["paper_id"], "title": record["title"], "source": record["source"],
        "entity": record["entity"], "text": record["text"], "passage_sha256": record["passage_sha256"],
        "page": location["page"], "page_end": location["page_end"],
        "char_start": location["char_start"], "char_end": location["char_end"],
        "offset_unit": location["offset_unit"] or "",
        "doi": document["doi"] or "", "url": document["url"] or "",
        "document_sha256": document["document_sha256"] or "",
        "extraction_method": record["extraction_method"] or "",
        "provenance": dict(record["provenance"]),
    }
    if retrieval is not None:
        row["candidate_method"] = retrieval["method"]
        row["score_status"] = retrieval["score_status"]
        row["rank"] = retrieval["rank"]
        if retrieval["score_status"] == "available":
            row["candidate_score"] = retrieval["score"]
    return row


def import_evidence_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    """Validate a bundle and return evidence rows usable by ``EvidenceItem.from_dict``.

    Every check fails closed: a wrong schema, digest mismatch, passage-hash
    mismatch, duplicate ID, inconsistent DOI/URL canonical form, malformed
    location or an invented score raises ``EvidenceBundleError``.
    """
    _require(isinstance(bundle, dict), "Bundle must be a JSON object")
    _require(bundle.get("schema") == SCHEMA, "Not a research evidence bundle")
    _require(bundle.get("schema_version") == SCHEMA_VERSION,
             f"Unsupported evidence bundle schema_version {bundle.get('schema_version')!r}")
    context = bundle.get("context")
    _require(isinstance(context, dict), "Bundle context must be an object")
    records = bundle.get("records")
    _require(isinstance(records, list), "Bundle records must be a list")
    _require(bundle.get("record_count") == len(records), "Bundle record_count does not match its records")
    checked = [_check_record(r, i) for i, r in enumerate(records)]
    ids = [r["evidence_id"] for r in checked]
    _require(len(ids) == len(set(ids)), "Bundle contains duplicate evidence IDs")
    _require(ids == sorted(ids), "Bundle records are not in canonical evidence-ID order")
    try:
        digest = _content_digest(context, checked)
    except (TypeError, ValueError) as exc:
        raise EvidenceBundleError("Bundle contains non-JSON-safe values") from exc
    _require(bundle.get("content_sha256") == digest, "Bundle content_sha256 does not match its contents")
    return {"context": context, "content_sha256": digest, "records": [_flatten(r) for r in checked]}


def _reject_constant(name: str) -> Any:
    raise EvidenceBundleError(f"Bundle JSON contains non-finite number {name}")


def read_evidence_bundle(path: str | Path) -> dict[str, Any]:
    """Read and validate a bundle file (size-limited, NaN/Infinity rejected)."""
    file_path = Path(path)
    size = file_path.stat().st_size
    _require(size <= MAX_BUNDLE_BYTES, "Evidence bundle exceeds the size limit")
    try:
        bundle = json.loads(file_path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except UnicodeDecodeError as exc:
        raise EvidenceBundleError("Evidence bundle is not valid UTF-8") from exc
    except json.JSONDecodeError as exc:
        raise EvidenceBundleError(f"Evidence bundle is not valid JSON: {exc.msg}") from exc
    return import_evidence_bundle(bundle)


def write_evidence_bundle(path: str | Path, bundle: dict[str, Any]) -> str:
    """Validate then write a bundle as UTF-8 JSON; returns its content_sha256."""
    imported = import_evidence_bundle(bundle)
    Path(path).write_text(json.dumps(bundle, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return imported["content_sha256"]


def collect_project_evidence(project: dict[str, Any]) -> list[dict[str, Any]]:
    """Gather stored evidence chunks from a workspace project's source documents.

    The stored document digest is attached as ``document_sha256`` when a chunk
    lacks one; a chunk that names a different document digest is rejected.
    Project and artifact IDs are recorded as provenance. When the same passage
    was stored by several artifacts (the same PDF uploaded twice), it is merged
    into one row listing every source artifact; a reused evidence ID with
    different content is left for export to reject.
    """
    rows: list[dict[str, Any]] = []
    merged: dict[str, dict[str, Any]] = {}
    for artifact in project.get("artifacts", []) or []:
        if not isinstance(artifact, dict) or artifact.get("type") != "source_document":
            continue
        payload = artifact.get("payload") or {}
        stored_digest = str(payload.get("sha256") or "").lower()
        for chunk in payload.get("evidence_chunks", []) or []:
            if not isinstance(chunk, dict):
                raise EvidenceBundleError("Stored evidence chunks must be objects")
            row = dict(chunk)
            declared = str(row.get("document_sha256") or row.get("file_sha256") or "").lower()
            if stored_digest:
                if declared and declared != stored_digest:
                    raise EvidenceBundleError(
                        f"Evidence {row.get('evidence_id')!r} names a different document than its stored source")
                row.setdefault("document_sha256", stored_digest)
            provenance = dict(row.get("provenance") or {})
            provenance.setdefault("project_id", project.get("id"))
            artifact_ids = list(provenance.get("source_artifact_ids") or [])
            row["provenance"] = provenance
            content_key = _canonical_json({k: v for k, v in row.items() if k != "provenance"})
            eid = row.get("evidence_id")
            existing = merged.get(eid) if isinstance(eid, str) and eid else None
            if existing is not None and existing["key"] == content_key:
                ids = existing["row"]["provenance"]["source_artifact_ids"]
                if artifact.get("id") not in ids:
                    ids.append(artifact.get("id"))
                continue
            provenance["source_artifact_ids"] = artifact_ids + [artifact.get("id")]
            rows.append(row)
            if isinstance(eid, str) and eid and eid not in merged:
                merged[eid] = {"key": content_key, "row": row}
    return rows


def export_project_evidence(project: dict[str, Any]) -> dict[str, Any]:
    """Export all stored passage evidence for one workspace project."""
    return export_evidence_bundle(collect_project_evidence(project),
                                  context={"project_id": project.get("id"), "project_name": project.get("name")})
