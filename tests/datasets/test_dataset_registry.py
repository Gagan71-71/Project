"""DS-08: datasets are bound to one workspace project and cross-workspace access fails closed."""
import json
import os

import pytest

from sycophancy_search import dataset_upload as du
from sycophancy_search.dataset_registry import (ACCESS_DENIED, DatasetAccessError, DatasetRecordError,
                                                DatasetRegistry, dataset_id_for)
from sycophancy_search.dataset_terms import capture_terms
from sycophancy_search.workspace_store import WorkspaceStore

CSV = b"id,value\n1,secret-a\n2,secret-b\n"


@pytest.fixture
def setup(tmp_path):
    store = WorkspaceStore(tmp_path / "ws")
    a = store.create_project("Project A")["id"]
    b = store.create_project("Project B")["id"]

    def exists(pid):
        store.get_project(pid)
        return True

    registry = DatasetRegistry(store.root, project_exists=exists)
    profile = du.process_upload(CSV, "x.csv")
    provenance = du.build_upload_provenance(profile)
    return store, registry, a, b, profile, provenance


def test_record_is_bound_to_its_project_and_readable_there(setup):
    _, registry, a, _, profile, provenance = setup
    record = registry.register(a, profile, provenance, capture_terms(access_level="open"))
    assert record["workspace_binding"]["project_id"] == a
    assert registry.get(a, record["dataset_id"])["sha256"] == profile["sha256"]
    assert [r["dataset_id"] for r in registry.list(a)] == [record["dataset_id"]]


def test_other_project_cannot_read_list_or_update(setup):
    _, registry, a, b, profile, provenance = setup
    record = registry.register(a, profile, provenance, capture_terms(access_level="open"))
    for call in (lambda: registry.get(b, record["dataset_id"]),
                 lambda: registry.update(b, record["dataset_id"], links=[])):
        with pytest.raises(DatasetAccessError) as info:
            call()
        assert str(info.value) == ACCESS_DENIED
    assert registry.list(b) == []


def test_missing_and_foreign_datasets_give_the_same_refusal(setup):
    _, registry, a, b, profile, provenance = setup
    record = registry.register(a, profile, provenance, capture_terms())
    messages = set()
    for pid, did in ((b, record["dataset_id"]), (a, "dataset_" + "0" * 16)):
        with pytest.raises(DatasetAccessError) as info:
            registry.get(pid, did)
        messages.add(str(info.value))
    assert messages == {ACCESS_DENIED}


@pytest.mark.parametrize("pid,did", [("../project_x", "dataset_" + "0" * 16), ("project_0123456789ab/..", "x"),
                                     (None, None), ("project_0123456789ab", "../../projects/p"),
                                     ("project_0123456789ab", "dataset_" + "0" * 16 + ".json")])
def test_identifiers_are_never_used_as_paths(setup, pid, did):
    registry = setup[1]
    with pytest.raises(DatasetAccessError):
        registry.get(pid, did)


def test_unknown_project_is_refused_when_project_check_is_configured(setup):
    _, registry, _, _, profile, provenance = setup
    with pytest.raises(DatasetAccessError):
        registry.register("project_0123456789ab", profile, provenance, capture_terms())


def test_record_moved_or_edited_to_claim_another_project_is_refused(setup):
    _, registry, a, b, profile, provenance = setup
    record = registry.register(a, profile, provenance, capture_terms())
    src = registry.root / a / f"{record['dataset_id']}.json"
    dst_dir = registry.root / b
    dst_dir.mkdir(parents=True, exist_ok=True)
    (dst_dir / src.name).write_bytes(src.read_bytes())  # copied into B's folder
    with pytest.raises(DatasetAccessError):
        registry.get(b, record["dataset_id"])
    edited = json.loads(src.read_text())
    edited["workspace_binding"]["project_id"] = b
    (dst_dir / src.name).write_text(json.dumps(edited))  # binding rewritten without the hash
    with pytest.raises(DatasetAccessError):
        registry.get(b, record["dataset_id"])
    assert registry.list(b) == []


def test_symlinked_record_is_refused(setup):
    _, registry, a, b, profile, provenance = setup
    record = registry.register(a, profile, provenance, capture_terms())
    (registry.root / b).mkdir(parents=True, exist_ok=True)
    os.symlink(registry.root / a / f"{record['dataset_id']}.json", registry.root / b / f"{record['dataset_id']}.json")
    with pytest.raises(DatasetAccessError):
        registry.get(b, record["dataset_id"])


def test_restricted_datasets_store_no_values_and_are_not_listed_by_default(setup):
    _, registry, a, _, profile, provenance = setup
    record = registry.register(a, profile, provenance, capture_terms(access_level="restricted"))
    assert record["profile"]["preview"] == [] and "secret-a" not in json.dumps(record)
    assert registry.list(a) == []
    assert [r["dataset_id"] for r in registry.list(a, include_restricted=True)] == [record["dataset_id"]]


def test_unknown_access_saves_no_values_open_access_does(setup):
    _, registry, a, _, profile, provenance = setup
    assert "secret-a" not in json.dumps(registry.register(a, profile, provenance, capture_terms()))
    assert "secret-a" in json.dumps(registry.register(a, profile, provenance, capture_terms(access_level="open")))


def test_mismatched_inputs_refused(setup):
    _, registry, a, _, profile, provenance = setup
    other = du.build_upload_provenance(du.process_upload(b"q\n1\n", "y.csv"))
    with pytest.raises(DatasetRecordError):
        registry.register(a, profile, other, capture_terms())
    with pytest.raises(DatasetRecordError):
        dataset_id_for("not-a-hash")


def test_update_keeps_binding_and_reregistering_keeps_created_at(setup):
    _, registry, a, _, profile, provenance = setup
    first = registry.register(a, profile, provenance, capture_terms())
    again = registry.register(a, profile, provenance, capture_terms(access_level="open"))
    assert again["created_at"] == first["created_at"] and again["dataset_id"] == first["dataset_id"]
    updated = registry.update(a, first["dataset_id"], validation={"status": "valid", "dataset_sha256": profile["sha256"]})
    assert updated["validation"]["status"] == "valid" and registry.get(a, first["dataset_id"])["validation"]
    with pytest.raises(DatasetRecordError):
        registry.update(a, first["dataset_id"], validation={"dataset_sha256": "c" * 64})


def test_workspace_backup_and_restore_carry_dataset_records(setup, tmp_path):
    store, registry, a, _, profile, provenance = setup
    record = registry.register(a, profile, provenance, capture_terms(access_level="open"))
    backup = store.create_backup()
    target = WorkspaceStore(tmp_path / "restored")
    target.restore_backup(backup)
    restored = DatasetRegistry(target.root)
    assert restored.get(a, record["dataset_id"])["record_sha256"] == record["record_sha256"]
