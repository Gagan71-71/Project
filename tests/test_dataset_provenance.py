from copy import deepcopy
from hashlib import sha256
import pytest

from sycophancy_search.dataset_provenance import (
    build_dataset_provenance_manifest,
    verify_dataset_provenance_manifest,
)


def h(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def fixture_manifest():
    source_hash = h("source bytes")
    transformed_hash = h("normalized dataset")
    return build_dataset_provenance_manifest(
        dataset_id="dataset-001",
        dataset_name="Example corpus",
        sources=[{
            "source_id": "source-001",
            "origin_type": "remote_source",
            "source_uri": "https://example.org/dataset.csv",
            "provider": "example",
            "retrieved_at": "2026-12-12T12:00:00Z",
            "ingested_at": "2026-12-12T12:00:01Z",
            "retrieval_method": "direct_download",
            "file_name": "dataset.csv",
            "media_type": "text/csv",
            "sha256": source_hash,
            "byte_size": 123,
            "license_status": "unknown_pending_review",
            "access_scope": "public_metadata_only",
        }],
        transformations=[{
            "event_id": "transform-001",
            "operation": "normalize_columns",
            "executed_at": "2026-12-12T12:05:00+00:00",
            "code_revision": "abc123",
            "input_sha256": [source_hash],
            "output_sha256": transformed_hash,
            "parameters_sha256": h('{"lowercase":true}'),
            "records_in": 10,
            "records_out": 9,
            "records_excluded": 1,
        }],
        records=[{
            "record_id": "row-001",
            "source_id": "source-001",
            "source_locator": "row:1",
            "source_record_sha256": h("raw row"),
            "record_sha256": h("normalized row"),
            "transformation_event_ids": ["transform-001"],
        }],
        final_dataset_sha256=transformed_hash,
        metadata={"api_key": "must-not-appear", "purpose": "regression fixture"},
    )


def test_manifest_validates_and_secret_like_metadata_is_removed():
    manifest = fixture_manifest()
    assert verify_dataset_provenance_manifest(manifest)["valid"] is True
    assert "api_key" not in str(manifest)


def test_manifest_tampering_is_detected():
    manifest = fixture_manifest()
    manifest["records"][0]["source_locator"] = "row:999"
    result = verify_dataset_provenance_manifest(manifest)
    assert result["valid"] is False
    assert "manifest_hash_mismatch" in result["errors"]


def test_credential_bearing_source_uri_is_rejected():
    manifest = fixture_manifest()
    manifest["sources"][0]["source_uri"] = "https://user:password@example.org/data.csv"
    result = verify_dataset_provenance_manifest(manifest)
    assert "source[0]_source_uri_invalid_or_credential_bearing" in result["errors"]


def test_naive_retrieval_timestamp_is_rejected():
    manifest = fixture_manifest()
    manifest["sources"][0]["retrieved_at"] = "2026-12-12T12:00:00"
    result = verify_dataset_provenance_manifest(manifest)
    assert "source[0]_retrieved_at_invalid_or_timezone_missing" in result["errors"]


def test_unknown_record_source_is_rejected():
    manifest = fixture_manifest()
    manifest["records"][0]["source_id"] = "missing"
    result = verify_dataset_provenance_manifest(manifest)
    assert "record[0]_source_id_unlinked" in result["errors"]


def test_unknown_transformation_reference_is_rejected():
    manifest = fixture_manifest()
    manifest["records"][0]["transformation_event_ids"] = ["missing"]
    result = verify_dataset_provenance_manifest(manifest)
    assert "record[0]_transformation_lineage_unlinked" in result["errors"]


def test_disconnected_transformation_input_is_rejected():
    manifest = fixture_manifest()
    manifest["transformations"][0]["input_sha256"] = [h("unseen input")]
    result = verify_dataset_provenance_manifest(manifest)
    assert "transformation[0]_input_hash_unlinked" in result["errors"]


def test_record_counts_must_reconcile():
    manifest = fixture_manifest()
    manifest["transformations"][0]["records_out"] = 10
    manifest["transformations"][0]["records_excluded"] = 1
    result = verify_dataset_provenance_manifest(manifest)
    assert "transformation[0]_record_counts_do_not_reconcile" in result["errors"]


def test_final_dataset_hash_must_be_in_lineage():
    manifest = fixture_manifest()
    manifest["final_dataset_sha256"] = h("untracked final")
    result = verify_dataset_provenance_manifest(manifest)
    assert "final_dataset_hash_not_last_transformation_output" in result["errors"]


def test_duplicate_source_ids_are_rejected():
    manifest = fixture_manifest()
    manifest["sources"].append(deepcopy(manifest["sources"][0]))
    result = verify_dataset_provenance_manifest(manifest)
    assert "source[1]_id_duplicate" in result["errors"]


def test_duplicate_record_ids_are_rejected():
    manifest = fixture_manifest()
    manifest["records"].append(deepcopy(manifest["records"][0]))
    result = verify_dataset_provenance_manifest(manifest)
    assert "record[1]_id_duplicate" in result["errors"]


def test_non_finite_metadata_is_rejected():
    with pytest.raises(ValueError):
        build_dataset_provenance_manifest(
            dataset_id="d", dataset_name="D", sources=[], transformations=[], records=[],
            final_dataset_sha256=h("x"), metadata={"bad": float("nan")},
        )


def test_manifest_requires_timezone_aware_created_at():
    with pytest.raises(ValueError, match="invalid dataset provenance"):
        build_dataset_provenance_manifest(
            dataset_id="d", dataset_name="D",
            sources=[{
                "source_id": "s", "origin_type": "remote_source", "source_uri": "https://example.org/a",
                "retrieved_at": "2026-12-12T12:00:00Z", "ingested_at": "2026-12-12T12:00:01Z",
                "retrieval_method": "download",
                "file_name": "a.csv", "sha256": h("a"), "byte_size": 1,
                "license_status": "unknown", "access_scope": "public",
            }],
            transformations=[], records=[], final_dataset_sha256=h("a"),
            created_at="2026-12-12T12:00:00",
        )



def test_user_uploaded_source_can_preserve_unknown_origin_and_retrieval_time():
    source_hash = h("uploaded pdf")
    manifest = build_dataset_provenance_manifest(
        dataset_id="upload-corpus", dataset_name="User uploaded corpus",
        sources=[{
            "source_id": "upload-001", "origin_type": "user_upload", "source_uri": None,
            "retrieved_at": None, "source_time_status": "unknown",
            "ingested_at": "2026-12-12T12:00:00Z", "retrieval_method": "application_upload",
            "file_name": "paper.pdf", "media_type": "application/pdf",
            "sha256": source_hash, "byte_size": 100,
            "license_status": "not_assessed", "access_scope": "user_uploaded_for_analysis",
        }],
        transformations=[], records=[], final_dataset_sha256=source_hash,
    )
    assert verify_dataset_provenance_manifest(manifest)["valid"] is True
