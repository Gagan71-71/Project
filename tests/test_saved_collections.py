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


# ------------------------------------------------------------------ repairs and extensions (#213)

import multiprocessing  # noqa: E402
import threading  # noqa: E402

from sycophancy_search.saved_collections import (CollectionCorrupted, CollectionNotFound, describe_record,  # noqa: E402
                                                 project_collections, record_from_item, record_from_paper)
from sycophancy_search.unified_research_item import UnifiedResearchItem  # noqa: E402
from sycophancy_search.workspace_store import WorkspaceStore  # noqa: E402

PROJECT = "project_0123456789ab"


def _file(tmp_path, cid, suffix=""):
    return tmp_path / f"{cid}.json{suffix}"


def test_damaged_collections_are_reported_and_recoverable(tmp_path):
    store = SavedCollectionStore(tmp_path)
    cid = store.create("Kept")["id"]
    store.add_records(cid, [{"record_id": "a"}])
    store.add_records(cid, [{"record_id": "b"}])
    _file(tmp_path, cid).write_text("{broken", encoding="utf-8")
    assert store.list() == []
    (row,) = store.scan()["unreadable"]
    assert row["id"] == cid and row["recoverable"]
    with pytest.raises(CollectionCorrupted):
        store.add_records(cid, [{"record_id": "c"}])
    assert _file(tmp_path, cid).read_text(encoding="utf-8") == "{broken"
    assert [r["record_id"] for r in store.recover_previous(cid)["records"]] == ["a"]
    assert len(list(tmp_path.glob("*.damaged-*"))) == 1
    assert store.scan()["unreadable"] == []


def test_recover_does_nothing_to_a_readable_collection(tmp_path):
    store = SavedCollectionStore(tmp_path)
    cid = store.create("Fine")["id"]
    store.add_records(cid, [{"record_id": "a"}])
    assert len(store.recover_previous(cid)["records"]) == 1


@pytest.mark.parametrize("content", ['{"schema": NaN}', "[]", "\udce9", "[" * 100000])
def test_hostile_files_fail_closed(tmp_path, content):
    store = SavedCollectionStore(tmp_path)
    cid = store.create("x")["id"]
    _file(tmp_path, cid).write_bytes(content.encode("utf-8", "surrogateescape"))
    with pytest.raises(CollectionCorrupted):
        store.get(cid)


def test_unknown_collection_leaves_no_files(tmp_path):
    store = SavedCollectionStore(tmp_path)
    for call in (store.get, lambda c: store.add_records(c, []), lambda c: store.rename(c, "x"),
                 lambda c: store.remove_record(c, "a")):
        with pytest.raises(CollectionNotFound):
            call("collection_aaaaaaaaaaaa")
    assert store.delete("collection_aaaaaaaaaaaa") is False
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("suffix", [".lock", ".previous"])
def test_symlinked_side_files_are_rejected(tmp_path, suffix):
    store = SavedCollectionStore(tmp_path / "c")
    cid = store.create("x")["id"]
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    side = _file(tmp_path / "c", cid, suffix)
    side.unlink(missing_ok=True)
    side.symlink_to(victim)
    with pytest.raises(ValueError, match="symlink"):
        store.rename(cid, "y")
    assert victim.read_text() == "keep me"


def test_symlinked_directories_are_rejected(tmp_path):
    (tmp_path / "outside").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "outside")
    with pytest.raises(ValueError, match="symlink"):
        SavedCollectionStore(tmp_path / "link")
    (tmp_path / "research_maps").mkdir()
    (tmp_path / "research_maps" / PROJECT).symlink_to(tmp_path / "outside")
    with pytest.raises(ValueError, match="symlink"):
        project_collections(tmp_path, PROJECT)
    for bad in ("../x", "project_..", "", None):
        with pytest.raises(ValueError):
            project_collections(tmp_path, bad)


def test_failed_write_keeps_existing_data(tmp_path, monkeypatch):
    store = SavedCollectionStore(tmp_path)
    cid = store.create("Safe")["id"]
    store.add_records(cid, [{"record_id": "a"}])
    before = _file(tmp_path, cid).read_bytes()
    real = __import__("os").replace

    def fail(source, target):
        if str(target).endswith(".json"):
            raise OSError("disk full")
        return real(source, target)
    monkeypatch.setattr("sycophancy_search.saved_collections.os.replace", fail)
    with pytest.raises(OSError, match="disk full"):
        store.add_records(cid, [{"record_id": "b"}])
    assert _file(tmp_path, cid).read_bytes() == before
    assert not list(tmp_path.glob(".collection-*"))


def test_resubmitted_create_returns_the_same_collection(tmp_path):
    store = SavedCollectionStore(tmp_path)
    first = store.create("Once", request_id="form-1")
    store.add_records(first["id"], [{"record_id": "a"}])
    again = store.create("Once", request_id="form-1")
    assert again["id"] == first["id"] and len(again["records"]) == 1
    assert len(store.list()) == 1


def test_organise_with_tags_description_and_archive(tmp_path):
    store = SavedCollectionStore(tmp_path)
    cid = store.create("A", tags=["heart", "Heart", " trials "])["id"]
    assert store.get(cid)["tags"] == ["heart", "trials"]
    store.update(cid, description="Notes", archived=True)
    row = store.list()[0]
    assert (row["description"], row["archived"], row["name"]) == ("Notes", True, "A")
    with pytest.raises(ValueError):
        store.update(cid, tags="heart")


def _article(rid, provider, **extra):
    return {"record_id": rid, "facet": "articles", "provider": provider, "title": "T", **extra}


def test_same_work_from_two_providers_is_kept_once_with_both_sources(tmp_path):
    store = SavedCollectionStore(tmp_path)
    cid = store.create("Dedup")["id"]
    result = store.add_records(cid, [
        _article("r1", "OpenAlex", doi="10.1234/ABC", provenance={"provider": "OpenAlex"}),
        _article("r2", "Crossref", doi="https://doi.org/10.1234/abc", provenance={"provider": "Crossref"}, license_status="licence_unknown")])
    assert result["added"] == ["r1"] and result["same_work"] == [{"record_id": "r2", "saved_as": "r1"}]
    value = store.get(cid)
    assert value["records"][0]["provenance"] == {"provider": "OpenAlex"}
    assert value["alternate_sources"]["r1"][0]["provenance"] == {"provider": "Crossref"}
    store.add_records(cid, [_article("r2", "Crossref", doi="10.1234/abc")])
    assert len(store.get(cid)["alternate_sources"]["r1"]) == 1
    store.remove_record(cid, "r1")
    assert store.get(cid)["alternate_sources"] == {}


def test_preprints_datasets_and_untitled_matches_stay_separate(tmp_path):
    store = SavedCollectionStore(tmp_path)
    cid = store.create("Separate")["id"]
    result = store.add_records(cid, [
        _article("a", "Crossref", doi="10.1234/x"),
        {"record_id": "b", "facet": "datasets", "identifiers": {"doi": "10.1234/x"}},
        _article("c", "arXiv", doi="10.1234/x", publication_type="preprint"),
        _article("d", "Crossref"), _article("e", "PubMed")])
    assert result["added"] == ["a", "b", "c", "d", "e"]


def test_facet_results_keep_facet_identifiers_access_and_ranking(tmp_path):
    item = UnifiedResearchItem.from_native({
        "title": "Rainfall data", "dataset_doi": "10.5061/dryad.x", "source_url": "https://example.org/d",
        "access_status": "metadata_only", "license_status": "licence_unknown", "extension": {"version": "2"},
        "provenance": {"provider": "DataCite", "endpoint": "dois"}}, facet="datasets", provider="DataCite")
    record = record_from_item(item, ranked={"rank": 1, "relevance": {"relevance": 2.5}, "item": item}, query="rainfall")
    store = SavedCollectionStore(tmp_path)
    cid = store.create("Data")["id"]
    store.add_records(cid, [record])
    saved = SavedCollectionStore(tmp_path).get(cid)["records"][0]
    assert saved["facet"] == "datasets" and saved["identifiers"]["dataset_doi"] == "10.5061/dryad.x"
    assert (saved["access_status"], saved["license_status"]) == ("metadata_only", "licence_unknown")
    assert saved["extension"] == {"version": "2"} and saved["provenance"]["endpoint"] == "dois"
    assert saved["retrieval"] == {"rank": 1, "relevance": {"relevance": 2.5}, "query": "rainfall"}


def test_project_papers_get_a_stable_id():
    paper = {"title": "T", "doi": "10.1234/x", "sources": ["OpenAlex", "Crossref"], "saved_at": "now"}
    first = record_from_paper({**paper, "id": "saved_000000000001"})
    second = record_from_paper({**paper, "id": "saved_000000000002"})
    assert first["record_id"] == second["record_id"] and first["facet"] == "articles"
    assert first["provider"] == "OpenAlex, Crossref"


def test_missing_fields_are_named_not_invented():
    described = describe_record({"title": "T", "facet": "articles", "access_status": "unknown"})
    assert described["available"] == ["title", "facet"]
    assert {"study_design", "effect_estimates", "access_status"} <= set(described["unavailable"])


def test_concurrent_threads_lose_no_records(tmp_path):
    cid = SavedCollectionStore(tmp_path).create("Busy")["id"]

    def add(n):
        SavedCollectionStore(tmp_path).add_records(cid, [{"record_id": f"r{n}"}])
    threads = [threading.Thread(target=add, args=(n,)) for n in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(SavedCollectionStore(tmp_path).get(cid)["records"]) == 20


def _process_add(args):
    directory, cid, n = args
    SavedCollectionStore(directory).add_records(cid, [{"record_id": f"p{n}"}])


def test_concurrent_processes_lose_no_records(tmp_path):
    cid = SavedCollectionStore(tmp_path).create("Busy")["id"]
    with multiprocessing.get_context("spawn").Pool(3) as pool:
        pool.map(_process_add, [(str(tmp_path), cid, n) for n in range(9)])
    assert len(SavedCollectionStore(tmp_path).get(cid)["records"]) == 9


def test_collections_survive_workspace_backup_and_restore(tmp_path):
    workspace = WorkspaceStore(tmp_path / "one")
    pid = workspace.create_project("P")["id"]
    store = project_collections(workspace.root, pid)
    cid = store.create("Backed up")["id"]
    store.add_records(cid, [{"record_id": "a"}])
    other = WorkspaceStore(tmp_path / "two")
    other.restore_backup(workspace.create_backup())
    assert project_collections(other.root, pid).get(cid)["records"] == [{"record_id": "a"}]


def test_collections_are_isolated_per_project(tmp_path):
    a, b = project_collections(tmp_path, PROJECT), project_collections(tmp_path, "project_ba9876543210")
    cid = a.create("Mine")["id"]
    assert b.list() == []
    with pytest.raises(CollectionNotFound):
        b.get(cid)
