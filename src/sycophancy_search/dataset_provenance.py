"""Dataset-level provenance manifests and transformation lineage for Formidable.

This module records where datasets came from and how they changed. It verifies
integrity and traceability; it does not establish that a source is truthful,
licensed, representative, or scientifically valid.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import re
from typing import Any
from urllib.parse import urlsplit

SCHEMA_VERSION = "formidable-dataset-provenance-v1"
_HASH = re.compile(r"^[0-9a-f]{64}$")
_SECRET_KEY = re.compile(r"(?:api.?key|token|password|secret|authorization|credential)", re.I)


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: Any) -> str:
    return sha256(_canonical(value).encode("utf-8")).hexdigest()


def _timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def _safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _safe(v) for k, v in value.items() if not _SECRET_KEY.search(str(k))}
    if isinstance(value, (list, tuple)):
        return [_safe(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("provenance metadata cannot contain non-finite numbers")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"unsupported provenance metadata type: {type(value).__name__}")


def _valid_source_uri(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    parsed = urlsplit(value)
    return parsed.scheme == "https" and bool(parsed.netloc) and not parsed.username and not parsed.password


def build_dataset_provenance_manifest(
    *,
    dataset_id: str,
    dataset_name: str,
    sources: list[dict[str, Any]],
    transformations: list[dict[str, Any]],
    records: list[dict[str, Any]],
    final_dataset_sha256: str,
    created_at: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a deterministic, content-addressed dataset lineage manifest."""
    if not isinstance(dataset_id, str) or not dataset_id.strip():
        raise ValueError("dataset_id is required")
    if not isinstance(dataset_name, str) or not dataset_name.strip():
        raise ValueError("dataset_name is required")
    if not isinstance(final_dataset_sha256, str) or not _HASH.fullmatch(final_dataset_sha256):
        raise ValueError("final_dataset_sha256 must be a lowercase SHA-256 digest")
    if not isinstance(sources, list) or not isinstance(transformations, list) or not isinstance(records, list):
        raise TypeError("sources, transformations and records must be lists")

    safe_sources = [_safe(row) for row in sources]
    safe_transformations = [_safe(row) for row in transformations]
    safe_records = [_safe(row) for row in records]
    payload = {
        "schema_version": SCHEMA_VERSION,
        "dataset_id": dataset_id.strip(),
        "dataset_name": dataset_name.strip(),
        "sources": safe_sources,
        "transformations": safe_transformations,
        "records": safe_records,
        "final_dataset_sha256": final_dataset_sha256,
        "metadata": _safe(metadata or {}),
    }
    manifest = {
        **payload,
        "manifest_sha256": _digest(payload),
        "created_at": created_at or datetime.now(timezone.utc).isoformat(),
        "integrity_scope": "source file hashes, transformation event chain, record lineage and final dataset hash",
        "limitations": [
            "A matching hash proves byte identity, not source authenticity or scientific validity.",
            "A recorded license or access statement is metadata, not a legal determination.",
            "A complete manifest cannot prove that unrecorded transformations or exclusions did not occur.",
            "Record-level lineage is only as complete as the supplied source locators and transformation records.",
        ],
    }
    result = verify_dataset_provenance_manifest(manifest)
    if not result["valid"]:
        raise ValueError("invalid dataset provenance: " + ";".join(result["errors"]))
    return manifest


def verify_dataset_provenance_manifest(manifest: Any) -> dict[str, Any]:
    """Fail closed on malformed, incomplete, disconnected or tampered lineage."""
    errors: list[str] = []
    if not isinstance(manifest, dict):
        return {"valid": False, "errors": ["manifest_not_object"]}
    required = {
        "schema_version", "dataset_id", "dataset_name", "sources", "transformations",
        "records", "final_dataset_sha256", "metadata", "manifest_sha256",
    }
    missing = sorted(required - set(manifest))
    if missing:
        return {"valid": False, "errors": ["manifest_fields_missing:" + ",".join(missing)]}
    if manifest.get("schema_version") != SCHEMA_VERSION:
        errors.append("schema_version_unsupported")
    for field in ("dataset_id", "dataset_name"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            errors.append(field + "_missing")
    for field in ("sources", "transformations", "records"):
        if not isinstance(manifest.get(field), list):
            errors.append(field + "_not_list")
    if errors:
        return {"valid": False, "errors": errors}

    sources = manifest["sources"]
    transformations = manifest["transformations"]
    records = manifest["records"]
    source_ids: set[str] = set()
    source_hashes: set[str] = set()
    for index, source in enumerate(sources):
        prefix = f"source[{index}]"
        if not isinstance(source, dict):
            errors.append(prefix + "_not_object")
            continue
        sid = source.get("source_id")
        if not isinstance(sid, str) or not sid.strip():
            errors.append(prefix + "_id_missing")
        elif sid in source_ids:
            errors.append(prefix + "_id_duplicate")
        else:
            source_ids.add(sid)
        origin_type = source.get("origin_type")
        if origin_type not in {"remote_source", "user_upload", "local_file"}:
            errors.append(prefix + "_origin_type_invalid")
        source_uri = source.get("source_uri")
        if origin_type == "remote_source":
            if not _valid_source_uri(source_uri):
                errors.append(prefix + "_source_uri_invalid_or_credential_bearing")
            if not _timestamp(source.get("retrieved_at")):
                errors.append(prefix + "_retrieved_at_invalid_or_timezone_missing")
        else:
            if source_uri is not None and not _valid_source_uri(source_uri):
                errors.append(prefix + "_source_uri_invalid_or_credential_bearing")
            if source.get("retrieved_at") is not None and not _timestamp(source.get("retrieved_at")):
                errors.append(prefix + "_retrieved_at_invalid")
            if source.get("retrieved_at") is None and source.get("source_time_status") != "unknown":
                errors.append(prefix + "_source_time_status_must_be_unknown")
        if not _timestamp(source.get("ingested_at")):
            errors.append(prefix + "_ingested_at_invalid_or_timezone_missing")
        if not isinstance(source.get("retrieval_method"), str) or not source["retrieval_method"].strip():
            errors.append(prefix + "_retrieval_method_missing")
        if not isinstance(source.get("file_name"), str) or not source["file_name"].strip():
            errors.append(prefix + "_file_name_missing")
        digest = source.get("sha256")
        if not isinstance(digest, str) or not _HASH.fullmatch(digest):
            errors.append(prefix + "_sha256_invalid")
        else:
            source_hashes.add(digest)
        size = source.get("byte_size")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            errors.append(prefix + "_byte_size_invalid")
        if not isinstance(source.get("license_status"), str) or not source["license_status"].strip():
            errors.append(prefix + "_license_status_missing")
        if not isinstance(source.get("access_scope"), str) or not source["access_scope"].strip():
            errors.append(prefix + "_access_scope_missing")

    event_ids: set[str] = set()
    known_hashes = set(source_hashes)
    for index, event in enumerate(transformations):
        prefix = f"transformation[{index}]"
        if not isinstance(event, dict):
            errors.append(prefix + "_not_object")
            continue
        eid = event.get("event_id")
        if not isinstance(eid, str) or not eid.strip():
            errors.append(prefix + "_id_missing")
        elif eid in event_ids:
            errors.append(prefix + "_id_duplicate")
        else:
            event_ids.add(eid)
        if not isinstance(event.get("operation"), str) or not event["operation"].strip():
            errors.append(prefix + "_operation_missing")
        if not _timestamp(event.get("executed_at")):
            errors.append(prefix + "_executed_at_invalid_or_timezone_missing")
        if not isinstance(event.get("code_revision"), str) or not event["code_revision"].strip():
            errors.append(prefix + "_code_revision_missing")
        inputs = event.get("input_sha256")
        if not isinstance(inputs, list) or not inputs:
            errors.append(prefix + "_input_hashes_missing")
        elif any(not isinstance(item, str) or not _HASH.fullmatch(item) for item in inputs):
            errors.append(prefix + "_input_hash_invalid")
        elif any(item not in known_hashes for item in inputs):
            errors.append(prefix + "_input_hash_unlinked")
        output_hash = event.get("output_sha256")
        if not isinstance(output_hash, str) or not _HASH.fullmatch(output_hash):
            errors.append(prefix + "_output_hash_invalid")
        else:
            known_hashes.add(output_hash)
        params_hash = event.get("parameters_sha256")
        if not isinstance(params_hash, str) or not _HASH.fullmatch(params_hash):
            errors.append(prefix + "_parameters_hash_invalid")
        for key in ("records_in", "records_out", "records_excluded"):
            count = event.get(key)
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                errors.append(prefix + "_" + key + "_invalid")
        if all(isinstance(event.get(k), int) and not isinstance(event.get(k), bool) and event[k] >= 0
               for k in ("records_in", "records_out", "records_excluded")):
            if event["records_out"] + event["records_excluded"] > event["records_in"]:
                errors.append(prefix + "_record_counts_do_not_reconcile")

    record_ids: set[str] = set()
    for index, record in enumerate(records):
        prefix = f"record[{index}]"
        if not isinstance(record, dict):
            errors.append(prefix + "_not_object")
            continue
        rid = record.get("record_id")
        if not isinstance(rid, str) or not rid.strip():
            errors.append(prefix + "_id_missing")
        elif rid in record_ids:
            errors.append(prefix + "_id_duplicate")
        else:
            record_ids.add(rid)
        if record.get("source_id") not in source_ids:
            errors.append(prefix + "_source_id_unlinked")
        if not isinstance(record.get("source_locator"), str) or not record["source_locator"].strip():
            errors.append(prefix + "_source_locator_missing")
        for key in ("source_record_sha256", "record_sha256"):
            if not isinstance(record.get(key), str) or not _HASH.fullmatch(record[key]):
                errors.append(prefix + "_" + key + "_invalid")
        lineage = record.get("transformation_event_ids")
        if not isinstance(lineage, list) or any(event_id not in event_ids for event_id in lineage):
            errors.append(prefix + "_transformation_lineage_unlinked")

    final_hash = manifest.get("final_dataset_sha256")
    if not isinstance(final_hash, str) or not _HASH.fullmatch(final_hash):
        errors.append("final_dataset_sha256_invalid")
    elif transformations and (
        not isinstance(transformations[-1], dict)
        or final_hash != transformations[-1].get("output_sha256")
    ):
        errors.append("final_dataset_hash_not_last_transformation_output")
    elif not transformations and final_hash not in source_hashes:
        errors.append("final_dataset_hash_not_in_source_snapshots")

    payload_keys = (
        "schema_version", "dataset_id", "dataset_name", "sources", "transformations",
        "records", "final_dataset_sha256", "metadata",
    )
    try:
        payload = {key: manifest[key] for key in payload_keys}
        actual = _digest(payload)
    except (TypeError, ValueError, KeyError):
        actual = None
        errors.append("manifest_payload_not_canonicalizable")
    if actual != manifest.get("manifest_sha256"):
        errors.append("manifest_hash_mismatch")
    if not _timestamp(manifest.get("created_at")):
        errors.append("created_at_invalid_or_timezone_missing")
    return {"valid": not errors, "errors": errors, "source_count": len(sources),
            "transformation_count": len(transformations), "record_count": len(records),
            "manifest_sha256": actual}
