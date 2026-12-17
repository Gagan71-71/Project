import json
import pytest

from sycophancy_search.saved_collections import SavedCollectionStore


def test_collection_lifecycle_persists_across_store_instances(tmp_path):
    store = SavedCollectionStore(tmp_path)
    created = store.create("Methods review", "Papers for the methods section")
    reopened = SavedCollectionStore(tmp_path).get(created["id"])
    assert reopened["name"] == "Methods review"
    assert reopened["records"] == []
    renamed = store.rename(created["id"], "Methods and measures")
    assert renamed["name"] == "Methods and measures"
    assert store.list()[0]["record_count"] == 0


def test_add_remove_and_deduplicate_preserve_full_source_record(tmp_path):
    store = SavedCollectionStore(tmp_path)
    collection = store.create("Evidence")
    record = {
        "record_id": "doi:10.1234/example",
        "facet": "articles",
        "identifiers": {"doi": "10.1234/example", "pmid": "12345"},
        "provenance": {"provider": "OpenAlex", "source_url": "https://example.org/work"},
        "access_status": "abstract_available",
        "license_status": "licence_unknown",
        "evidence": [{"quote": "Exact source text", "page": 4}],
    }
    result = store.add_records(collection["id"], [record, record])
    assert result["added"] == ["doi:10.1234/example"]
    assert result["skipped_existing"] == []
    duplicate = store.add_records(collection["id"], [record])
    assert duplicate["added"] == []
    assert duplicate["skipped_existing"] == ["doi:10.1234/example"]
    saved = SavedCollectionStore(tmp_path).get(collection["id"])["records"][0]
    assert saved == record
    removed = store.remove_record(collection["id"], record["record_id"])
    assert removed["removed"] is True
    assert removed["collection"]["records"] == []


def test_invalid_or_duplicate_persistent_record_ids_fail_closed(tmp_path):
    store = SavedCollectionStore(tmp_path)
    collection = store.create("Invalid")
    with pytest.raises(ValueError, match="stable"):
        store.add_records(collection["id"], [{"title": "No stable id"}])
    path = tmp_path / f'{collection["id"]}.json'
    payload = json.loads(path.read_text())
    payload["records"] = [{"record_id": "same"}, {"record_id": "same"}]
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="duplicate"):
        store.get(collection["id"])


def test_collection_ids_and_symlink_paths_are_rejected(tmp_path):
    store = SavedCollectionStore(tmp_path)
    for invalid in ("../outside", "/tmp/collection", "collection_../../x"):
        with pytest.raises(ValueError):
            store.get(invalid)
    collection = store.create("Symlink")
    target = tmp_path / f'{collection["id"]}.json'
    target.unlink()
    target.symlink_to(tmp_path / "outside.json")
    with pytest.raises(ValueError, match="symlinks"):
        store.get(collection["id"])


def test_invalid_records_do_not_partially_mutate_collection(tmp_path):
    store = SavedCollectionStore(tmp_path)
    collection = store.create("Atomic add")
    with pytest.raises(ValueError, match="finite JSON"):
        store.add_records(collection["id"], [
            {"record_id": "valid", "title": "Valid"},
            {"record_id": "invalid", "score": float("nan")},
        ])
    assert store.get(collection["id"])["records"] == []


def test_delete_is_idempotent(tmp_path):
    store = SavedCollectionStore(tmp_path)
    collection = store.create("Delete me")
    assert store.delete(collection["id"]) is True
    assert store.delete(collection["id"]) is False
