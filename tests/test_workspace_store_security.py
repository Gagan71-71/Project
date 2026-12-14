import os

import pytest

from sycophancy_search import workspace_store
from sycophancy_search.workspace_store import WorkspaceStore


def test_backup_rejects_symlink_swap_between_stat_and_open(tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "workspace")
    source = store.projects / "raced.json"
    source.write_text('{"safe": true}', encoding="utf-8")
    outside = tmp_path / "outside-secret.json"
    outside.write_text('{"secret": "must not be archived"}', encoding="utf-8")

    original_open = workspace_store.os.open
    replaced = False

    def swap_before_open(path, flags, *args, **kwargs):
        nonlocal replaced
        if path == "raced.json" and kwargs.get("dir_fd") is not None and not replaced:
            parent_fd = kwargs["dir_fd"]
            workspace_store.os.unlink("raced.json", dir_fd=parent_fd)
            workspace_store.os.symlink(
                str(outside), "raced.json", dir_fd=parent_fd
            )
            replaced = True
        return original_open(path, flags, *args, **kwargs)

    supported = set(workspace_store.os.supports_dir_fd)
    supported.add(swap_before_open)
    monkeypatch.setattr(workspace_store.os, "open", swap_before_open)
    monkeypatch.setattr(workspace_store.os, "supports_dir_fd", supported)

    with pytest.raises(OSError):
        store.create_backup()

    assert replaced
    assert outside.read_text(encoding="utf-8") == '{"secret": "must not be archived"}'


def test_backup_rejects_file_mutation_during_descriptor_stream(tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "workspace")
    source = store.projects / "mutate.json"
    source.write_bytes(b"original workspace record")
    original_inode = source.stat().st_ino

    original_read = workspace_store.os.read
    mutated = False

    def mutate_after_read(fd, size):
        nonlocal mutated
        chunk = original_read(fd, size)
        if not mutated and workspace_store.os.fstat(fd).st_ino == original_inode:
            source.write_bytes(b"changed")
            mutated = True
        return chunk

    monkeypatch.setattr(workspace_store.os, "read", mutate_after_read)

    with pytest.raises(ValueError, match="changed during backup"):
        store.create_backup()

    assert mutated
    assert source.read_bytes() == b"changed"


def test_backup_rejects_hard_linked_workspace_files(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    outside = tmp_path / "outside.json"
    outside.write_text('{"outside": true}', encoding="utf-8")
    os.link(outside, store.projects / "linked.json")

    with pytest.raises(ValueError, match="hard-linked"):
        store.create_backup()

    assert outside.read_text(encoding="utf-8") == '{"outside": true}'


def test_backup_rejects_casefold_colliding_paths(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    upper = store.projects / "Record.json"
    lower = store.projects / "record.json"
    upper.write_text("upper", encoding="utf-8")
    lower.write_text("lower", encoding="utf-8")
    if upper.samefile(lower):
        pytest.skip("Filesystem is case-insensitive; collision cannot be represented")

    with pytest.raises(ValueError, match="filesystem-colliding"):
        store.create_backup()


def _restore_archive(entries):
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, payload in entries:
            archive.writestr(name, payload)
    return buffer.getvalue()


def test_restore_rejects_symlinked_parent_without_writing_outside(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel.txt"
    sentinel.write_text("preserve", encoding="utf-8")
    store.projects.rmdir()
    store.projects.symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError, match="symlink|non-directory"):
        store.restore_backup(_restore_archive([("projects/restored.json", b'{"safe":true}')]))

    assert not (outside / "restored.json").exists()
    assert sentinel.read_text(encoding="utf-8") == "preserve"


def test_restore_rejects_symlink_swap_between_parent_stat_and_open(tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "workspace")
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel.txt"
    sentinel.write_text("preserve", encoding="utf-8")
    original_open = workspace_store.os.open
    swapped = False

    def swap_before_open(path, flags, *args, **kwargs):
        nonlocal swapped
        if path == "projects" and kwargs.get("dir_fd") is not None and not swapped:
            store.projects.rename(store.root / "projects-held")
            store.projects.symlink_to(outside, target_is_directory=True)
            swapped = True
        return original_open(path, flags, *args, **kwargs)

    supported = set(workspace_store.os.supports_dir_fd)
    supported.add(swap_before_open)
    monkeypatch.setattr(workspace_store.os, "open", swap_before_open)
    monkeypatch.setattr(workspace_store.os, "supports_dir_fd", supported)

    with pytest.raises(ValueError, match="symlink|changed"):
        store.restore_backup(_restore_archive([("projects/restored.json", b"payload")]))

    assert swapped
    assert not (outside / "restored.json").exists()
    assert sentinel.read_text(encoding="utf-8") == "preserve"


def test_restore_rejects_parent_replacement_after_open(tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "workspace")
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel.txt"
    sentinel.write_text("preserve", encoding="utf-8")
    original_open = workspace_store.os.open
    swapped = False

    def swap_after_open(path, flags, *args, **kwargs):
        nonlocal swapped
        result = original_open(path, flags, *args, **kwargs)
        if path == "projects" and kwargs.get("dir_fd") is not None and not swapped:
            store.projects.rename(store.root / "projects-held")
            store.projects.symlink_to(outside, target_is_directory=True)
            swapped = True
        return result

    supported = set(workspace_store.os.supports_dir_fd)
    supported.add(swap_after_open)
    monkeypatch.setattr(workspace_store.os, "open", swap_after_open)
    monkeypatch.setattr(workspace_store.os, "supports_dir_fd", supported)

    with pytest.raises(ValueError, match="changed|replaced|symlink"):
        store.restore_backup(_restore_archive([("projects/restored.json", b"payload")]))

    assert swapped
    assert not (outside / "restored.json").exists()
    assert sentinel.read_text(encoding="utf-8") == "preserve"


def test_restore_rejects_existing_target_symlink_even_with_overwrite(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    outside = tmp_path / "outside-secret.txt"
    outside.write_text("preserve", encoding="utf-8")
    target = store.projects / "target.json"
    target.symlink_to(outside)

    with pytest.raises(ValueError, match="linked|regular file"):
        store.restore_backup(
            _restore_archive([("projects/target.json", b"replacement")]),
            overwrite=True,
        )

    assert outside.read_text(encoding="utf-8") == "preserve"


def test_restore_rejects_special_files_encoded_in_archive(tmp_path):
    import io
    import stat
    import zipfile

    store = WorkspaceStore(tmp_path / "workspace")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        member = zipfile.ZipInfo("projects/fifo")
        member.external_attr = (stat.S_IFIFO | 0o600) << 16
        archive.writestr(member, b"")

    with pytest.raises(ValueError, match="unsupported filesystem entry"):
        store.restore_backup(buffer.getvalue())


def test_restore_streams_nested_files_and_preserves_overwrite_policy(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    existing = store.projects / "existing.json"
    existing.write_bytes(b"keep")
    backup = _restore_archive([
        ("projects/nested/new.json", b"new-record"),
        ("projects/existing.json", b"replacement"),
        ("documents/source.bin", b"source-bytes"),
    ])

    first = store.restore_backup(backup)
    assert first["restored_files"] == 2
    assert first["skipped_existing"] == 1
    assert (store.projects / "nested" / "new.json").read_bytes() == b"new-record"
    assert existing.read_bytes() == b"keep"
    assert (store.documents / "source.bin").read_bytes() == b"source-bytes"

    second = store.restore_backup(backup, overwrite=True)
    assert second["restored_files"] == 3
    assert second["skipped_existing"] == 0
    assert existing.read_bytes() == b"replacement"
    assert not list(store.root.rglob(".restore-*.tmp"))

def test_restore_normalizes_crc_failure_before_writing_any_member(tmp_path):
    import io
    import zipfile

    store = WorkspaceStore(tmp_path / "workspace")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("projects/valid.json", b"valid payload")
        archive.writestr("projects/corrupt.json", b"UNIQUE_SECURITY_CRC_MARKER")

    damaged = bytearray(buffer.getvalue())
    offset = damaged.index(b"UNIQUE_SECURITY_CRC_MARKER")
    damaged[offset] ^= 1

    with pytest.raises(ValueError, match="CRC check"):
        store.restore_backup(bytes(damaged))

    assert not (store.projects / "valid.json").exists()
    assert not (store.projects / "corrupt.json").exists()


def test_restore_classifies_existing_non_directory_parent_before_writing(tmp_path):
    import io
    import zipfile

    store = WorkspaceStore(tmp_path / "workspace")
    (store.projects / "blocker").write_text("existing file", encoding="utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("projects/valid.json", b"valid")
        archive.writestr("projects/blocker/child.json", b"cannot be placed")

    with pytest.raises(ValueError, match="parent conflicts"):
        store.restore_backup(buffer.getvalue())

    assert not (store.projects / "valid.json").exists()
    assert (store.projects / "blocker").read_text(encoding="utf-8") == "existing file"



def test_restore_rolls_back_new_and_overwritten_files_after_mid_commit_io_failure(tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "workspace")
    existing = store.projects / "existing.json"
    existing.write_bytes(b"original-value")
    backup = _restore_archive([
        ("projects/existing.json", b"replacement-value"),
        ("projects/newdir/new.json", b"new-value"),
    ])

    original_link = workspace_store.os.link
    link_calls = 0

    def fail_second_link(source, destination, *args, **kwargs):
        nonlocal link_calls
        link_calls += 1
        if link_calls == 2:
            raise OSError(28, "simulated filesystem full")
        return original_link(source, destination, *args, **kwargs)

    dir_fd_support = set(workspace_store.os.supports_dir_fd)
    dir_fd_support.add(fail_second_link)
    follow_support = set(workspace_store.os.supports_follow_symlinks)
    follow_support.add(fail_second_link)
    monkeypatch.setattr(workspace_store.os, "link", fail_second_link)
    monkeypatch.setattr(workspace_store.os, "supports_dir_fd", dir_fd_support)
    monkeypatch.setattr(workspace_store.os, "supports_follow_symlinks", follow_support)

    with pytest.raises(OSError, match="simulated filesystem full"):
        store.restore_backup(backup, overwrite=True)

    assert link_calls == 3  # second placement fails; rollback restores the original via a third no-clobber link
    assert existing.read_bytes() == b"original-value"
    assert not (store.projects / "newdir" / "new.json").exists()
    assert not (store.projects / "newdir").exists()
    assert not any(path.name.startswith(".workspace-restore-") for path in store.root.iterdir())
    assert not any(path.name.startswith(".workspace-restore-") for path in store.projects.iterdir())


def test_backup_and_restore_fail_closed_when_interrupted_restore_marker_exists(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    marker = store.root / ".workspace-restore-interrupted.txn"
    marker.write_text('{"state":"in_progress"}', encoding="utf-8")
    backup = _restore_archive([("projects/new.json", b"new-value")])

    with pytest.raises(ValueError, match="incomplete restore transaction"):
        store.restore_backup(backup)
    with pytest.raises(ValueError, match="incomplete restore transaction"):
        store.create_backup()

    assert marker.read_text(encoding="utf-8") == '{"state":"in_progress"}'
    assert not (store.projects / "new.json").exists()


def test_store_rejects_case_insensitive_duplicate_project_names(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    store.create_project("Research Plan")
    with pytest.raises(ValueError, match="already exists"):
        store.create_project(" research plan ")
    assert [project["name"] for project in store.list_projects()] == ["Research Plan"]


def test_research_maps_are_backed_up_and_restored_inside_workspace(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    project = store.create_project("Map Project")
    map_directory = store.root / "research_maps" / project["id"]
    map_directory.mkdir(parents=True)
    map_file = map_directory / "map_0123456789ab.json"
    map_payload = b'{"id":"map_0123456789ab","title":"Research Map","nodes":{},"edges":[]}'
    map_file.write_bytes(map_payload)

    backup = store.create_backup()
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(backup)) as archive:
        assert "research_maps/" + project["id"] + "/" + map_file.name in archive.namelist()

    restored = WorkspaceStore(tmp_path / "restored")
    result = restored.restore_backup(backup)
    assert result["restored_files"] >= 2
    restored_map = restored.root / "research_maps" / project["id"] / map_file.name
    assert restored_map.read_bytes() == map_payload


def test_legacy_research_maps_migrate_into_workspace_backup_root(tmp_path):
    store = WorkspaceStore(tmp_path / "data" / "workspace")
    project = store.create_project("Legacy Map Project")
    legacy_root = store.root.parent / "research_maps"
    legacy_project = legacy_root / project["id"]
    legacy_project.mkdir(parents=True)
    legacy_map = legacy_project / "map_0123456789ab.json"
    payload = b'{"id":"map_0123456789ab","title":"Legacy map","nodes":{},"edges":[]}'
    legacy_map.write_bytes(payload)

    assert store.migrate_legacy_research_maps() == 1
    migrated = store.root / "research_maps" / project["id"] / legacy_map.name
    assert migrated.read_bytes() == payload
    assert not legacy_root.exists()

    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(store.create_backup())) as archive:
        assert f"research_maps/{project['id']}/{legacy_map.name}" in archive.namelist()


def test_default_research_map_store_path_is_inside_workspace(tmp_path, monkeypatch):
    from pathlib import Path
    from sycophancy_search.research_map.store import ResearchMapStore

    monkeypatch.chdir(tmp_path)
    store = ResearchMapStore()
    assert store.directory == Path("data/workspace/research_maps")
    assert store.directory.is_dir()


# --- PR #13: durable restore recovery journal (ported; adapted to the current
# store, which also restores research_maps and never fails construction) -------

def _write_restore_recovery_journal(store, *, state, entries, schema_version=2):
    import json
    import uuid

    # Append-only JSON-lines journal, exactly as restore_backup writes it.
    marker = store.root / (".workspace-restore-" + uuid.uuid4().hex + ".txn")
    lines = [json.dumps({
        "schema_version": schema_version,
        "created_at": "2026-12-01T00:00:00+00:00",
        "overwrite": True,
        "members": ["/".join(entry["path"]) for entry in entries],
    })]
    for index, entry in enumerate(entries):
        lines.append(json.dumps({"op": "entry", "entry": {**entry, "new_identity": None}}))
        if entry["new_identity"] is not None:
            lines.append(json.dumps({"op": "staged", "index": index, "new_identity": entry["new_identity"]}))
    if state == "committed":
        lines.append(json.dumps({"op": "commit"}))
    marker.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    os.chmod(marker, 0o600)
    return marker


def _restore_journal_entry(path, temporary, backup, new_identity, backup_identity):
    return {
        "path": path,
        "temporary": temporary,
        "backup": backup,
        "new_identity": list(new_identity) if new_identity is not None else None,
        "backup_identity": list(backup_identity) if backup_identity is not None else None,
    }


def _restore_leftovers(root):
    return sorted(
        str(path.relative_to(root)) for path in root.rglob(".workspace-*")
        if path.name != ".workspace.lock"
    )


def test_workspace_startup_recovers_interrupted_overwrite_and_removes_staging(tmp_path):
    root = tmp_path / "workspace"
    store = WorkspaceStore(root)
    target = store.projects / "record.json"
    target.write_bytes(b"original")
    backup_name = ".workspace-restore-backup-" + "a" * 32
    backup = store.projects / backup_name
    original_identity = workspace_store._restore_identity(target.stat())
    os.rename(target, backup)

    temporary_name = ".workspace-restore-stage-" + "b" * 32
    temporary = store.projects / temporary_name
    temporary.write_bytes(b"uncommitted replacement")
    new_identity = workspace_store._restore_identity(temporary.stat())
    os.link(temporary, target)
    marker = _write_restore_recovery_journal(
        store, state="in_progress",
        entries=[_restore_journal_entry(
            ["projects", "record.json"], temporary_name, backup_name,
            new_identity, original_identity,
        )],
    )

    reopened = WorkspaceStore(root)
    assert reopened.restore_recovery_error is None
    assert (reopened.projects / "record.json").read_bytes() == b"original"
    assert not backup.exists()
    assert not temporary.exists()
    assert not marker.exists()


def test_workspace_startup_rolls_back_new_file_after_interrupted_placement(tmp_path):
    root = tmp_path / "workspace"
    store = WorkspaceStore(root)
    target = store.projects / "new-record.json"
    temporary_name = ".workspace-restore-stage-" + "c" * 32
    temporary = store.projects / temporary_name
    temporary.write_bytes(b"not committed")
    new_identity = workspace_store._restore_identity(temporary.stat())
    os.link(temporary, target)
    marker = _write_restore_recovery_journal(
        store, state="in_progress",
        entries=[_restore_journal_entry(
            ["projects", "new-record.json"], temporary_name, None, new_identity, None,
        )],
    )

    WorkspaceStore(root)
    assert not target.exists()
    assert not temporary.exists()
    assert not marker.exists()


def test_workspace_startup_finishes_committed_restore_cleanup_without_rollback(tmp_path):
    root = tmp_path / "workspace"
    store = WorkspaceStore(root)
    target = store.projects / "record.json"
    target.write_bytes(b"old")
    backup_name = ".workspace-restore-backup-" + "d" * 32
    backup = store.projects / backup_name
    backup_identity = workspace_store._restore_identity(target.stat())
    os.rename(target, backup)

    temporary_name = ".workspace-restore-stage-" + "e" * 32
    temporary = store.projects / temporary_name
    temporary.write_bytes(b"committed replacement")
    new_identity = workspace_store._restore_identity(temporary.stat())
    os.link(temporary, target)
    marker = _write_restore_recovery_journal(
        store, state="committed",
        entries=[_restore_journal_entry(
            ["projects", "record.json"], temporary_name, backup_name,
            new_identity, backup_identity,
        )],
    )

    WorkspaceStore(root)
    assert target.read_bytes() == b"committed replacement"
    assert not backup.exists()
    assert not temporary.exists()
    assert not marker.exists()


def test_workspace_recovery_is_idempotent_after_original_was_relinked(tmp_path):
    root = tmp_path / "workspace"
    store = WorkspaceStore(root)
    target = store.projects / "record.json"
    target.write_bytes(b"original")
    backup_name = ".workspace-restore-backup-" + "f" * 32
    backup = store.projects / backup_name
    os.link(target, backup)
    original_identity = workspace_store._restore_identity(target.stat())
    temporary_name = ".workspace-restore-stage-" + "1" * 32
    marker = _write_restore_recovery_journal(
        store, state="in_progress",
        entries=[_restore_journal_entry(
            ["projects", "record.json"], temporary_name, backup_name,
            (original_identity[0], original_identity[1] + 100000, original_identity[2]),
            original_identity,
        )],
    )

    WorkspaceStore(root)
    assert target.read_bytes() == b"original"
    assert target.stat().st_nlink == 1
    assert not backup.exists()
    assert not marker.exists()


def test_workspace_recovery_preserves_unexpected_replacement_and_marker(tmp_path):
    root = tmp_path / "workspace"
    store = WorkspaceStore(root)
    target = store.projects / "record.json"
    target.write_bytes(b"original")
    backup_name = ".workspace-restore-backup-" + "2" * 32
    backup = store.projects / backup_name
    backup_identity = workspace_store._restore_identity(target.stat())
    os.rename(target, backup)

    temporary_name = ".workspace-restore-stage-" + "3" * 32
    temporary = store.projects / temporary_name
    temporary.write_bytes(b"expected staged content")
    new_identity = workspace_store._restore_identity(temporary.stat())
    target.write_bytes(b"unexpected concurrent replacement")
    marker = _write_restore_recovery_journal(
        store, state="in_progress",
        entries=[_restore_journal_entry(
            ["projects", "record.json"], temporary_name, backup_name,
            new_identity, backup_identity,
        )],
    )

    # Unlike PR #13, opening the store never raises (app/API servers build the
    # store at import time); the refusal is recorded and backup/restore stay
    # fail-closed until a person resolves the preserved journal.
    reopened = WorkspaceStore(root)
    assert "unexpected destination" in reopened.restore_recovery_error
    with pytest.raises(ValueError, match="unexpected destination"):
        reopened.create_backup()
    with pytest.raises(ValueError, match="unexpected destination"):
        reopened.restore_backup(_restore_archive([("projects/x.json", b"x")]))
    assert target.read_bytes() == b"unexpected concurrent replacement"
    assert backup.read_bytes() == b"original"
    assert temporary.read_bytes() == b"expected staged content"
    assert marker.exists()
    assert not (reopened.projects / "x.json").exists()


def test_restore_preserves_recovery_journal_when_commit_state_update_fails(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    store = WorkspaceStore(root)
    existing = store.projects / "record.json"
    existing.write_bytes(b"original")
    archive = _restore_archive([("projects/record.json", b"replacement")])
    original_append = workspace_store._append_restore_journal

    def fail_commit_update(root_fd, marker, record):
        if record == {"op": "commit"}:
            raise OSError("simulated journal commit fsync failure")
        return original_append(root_fd, marker, record)

    monkeypatch.setattr(workspace_store, "_append_restore_journal", fail_commit_update)
    with pytest.raises(RuntimeError, match="commit journal update failed"):
        store.restore_backup(archive, overwrite=True)

    marker = next(store.root.glob(".workspace-restore-*.txn"))
    assert existing.read_bytes() == b"replacement"
    assert any(path.name.startswith(".workspace-restore-backup-") for path in store.projects.iterdir())

    monkeypatch.setattr(workspace_store, "_append_restore_journal", original_append)
    reopened = WorkspaceStore(root)

    assert (reopened.projects / "record.json").read_bytes() == b"original"
    assert not marker.exists()
    assert not any(path.name.startswith(".workspace-restore-backup-") for path in reopened.projects.iterdir())


def test_recovery_journal_covers_research_maps_root(tmp_path):
    root = tmp_path / "workspace"
    store = WorkspaceStore(root)
    maps = store.root / "research_maps"
    maps.mkdir()
    target = maps / "map.json"
    temporary_name = ".workspace-restore-stage-" + "4" * 32
    temporary = maps / temporary_name
    temporary.write_bytes(b"uncommitted map")
    new_identity = workspace_store._restore_identity(temporary.stat())
    os.link(temporary, target)
    marker = _write_restore_recovery_journal(
        store, state="in_progress",
        entries=[_restore_journal_entry(
            ["research_maps", "map.json"], temporary_name, None, new_identity, None,
        )],
    )
    WorkspaceStore(root)
    assert not target.exists() and not temporary.exists() and not marker.exists()


@pytest.mark.parametrize("mutate", [
    "legacy_schema", "duplicate_keys", "unsafe_path", "outside_root", "group_readable", "symlink",
    "legacy_single_document", "record_after_commit", "staged_twice", "no_header",
])
def test_invalid_or_legacy_journal_fails_closed_without_touching_files(tmp_path, mutate):
    root = tmp_path / "workspace"
    store = WorkspaceStore(root)
    target = store.projects / "record.json"
    target.write_bytes(b"keep")
    temporary_name = ".workspace-restore-stage-" + "5" * 32
    path = ["projects", "record.json"]
    if mutate == "unsafe_path":
        path = ["projects", "..", "record.json"]
    if mutate == "outside_root":
        path = ["etc", "record.json"]
    marker = _write_restore_recovery_journal(
        store, state="in_progress",
        schema_version=1 if mutate == "legacy_schema" else 2,
        entries=[_restore_journal_entry(path, temporary_name, None, None, None)],
    )
    if mutate == "duplicate_keys":
        marker.write_text(marker.read_text(encoding="utf-8").replace(
            '"overwrite": true', '"overwrite": false, "overwrite": true', 1), encoding="utf-8")
    if mutate == "legacy_single_document":
        # The pre-journal (schema 1) marker written by earlier releases.
        marker.write_text('{"schema_version":1,"state":"in_progress","members":[]}', encoding="utf-8")
    if mutate == "record_after_commit":
        with marker.open("a", encoding="utf-8") as handle:
            handle.write('{"op":"commit"}\n{"op":"commit"}\n')
    if mutate == "staged_twice":
        with marker.open("a", encoding="utf-8") as handle:
            handle.write('{"op":"staged","index":0,"new_identity":[1,2,32768]}\n' * 2)
    if mutate == "no_header":
        marker.write_text('{"schema_version":2', encoding="utf-8")
    if mutate == "group_readable":
        os.chmod(marker, 0o640)
    if mutate == "symlink":
        real = tmp_path / "elsewhere.txn"
        real.write_bytes(marker.read_bytes())
        os.chmod(real, 0o600)
        marker.unlink()
        marker.symlink_to(real)

    reopened = WorkspaceStore(root)
    assert reopened.restore_recovery_error
    with pytest.raises((ValueError, OSError)):
        reopened.create_backup()
    assert os.path.lexists(marker)
    assert target.read_bytes() == b"keep"


def test_store_open_does_not_recover_while_another_holder_has_the_workspace_lock(tmp_path):
    # A restore in another process holds the lock; its live journal must not be
    # "recovered" underneath it, and opening the store must not block or fail.
    from filelock import FileLock

    root = tmp_path / "workspace"
    store = WorkspaceStore(root)
    target = store.projects / "new-record.json"
    temporary_name = ".workspace-restore-stage-" + "6" * 32
    temporary = store.projects / temporary_name
    temporary.write_bytes(b"in flight")
    new_identity = workspace_store._restore_identity(temporary.stat())
    os.link(temporary, target)
    marker = _write_restore_recovery_journal(
        store, state="in_progress",
        entries=[_restore_journal_entry(
            ["projects", "new-record.json"], temporary_name, None, new_identity, None,
        )],
    )
    with FileLock(str(root / ".workspace.lock")):
        opened = WorkspaceStore(root)
        assert opened.restore_recovery_error is None
        assert marker.exists() and target.exists() and temporary.exists()
    # Once the holder is gone, the next backup recovers before packaging.
    opened.create_backup()
    assert not marker.exists() and not target.exists() and not temporary.exists()


class _SimulatedCrash(BaseException):
    """Abrupt process death: bypasses the in-process ``except Exception`` rollback."""


def _crash_restore_at(store, archive, monkeypatch, crash_at, *, after, action=None):
    """Run a restore (or ``action``) that 'dies' at the crash_at-th mutating step; True if it crashed."""
    calls = {"n": 0}
    originals = {name: getattr(workspace_store.os, name) for name in ("rename", "link", "unlink")}
    original_journal = {
        name: getattr(workspace_store, name)
        for name in ("_create_restore_journal", "_append_restore_journal")
    }

    def step():
        calls["n"] += 1
        return calls["n"] == crash_at

    def wrap(function):
        def wrapper(*args, **kwargs):
            crash = step()
            if crash and not after:
                raise _SimulatedCrash()
            try:
                result = function(*args, **kwargs)
            except Exception:
                if crash:  # the process dies right after a failing call too
                    raise _SimulatedCrash() from None
                raise
            if crash:
                raise _SimulatedCrash()
            return result
        return wrapper

    wrappers = {name: wrap(function) for name, function in originals.items()}
    dir_fd = set(workspace_store.os.supports_dir_fd) | set(wrappers.values())
    follow = set(workspace_store.os.supports_follow_symlinks) | set(wrappers.values())
    with monkeypatch.context() as patch:
        for name, wrapper in wrappers.items():
            patch.setattr(workspace_store.os, name, wrapper)
        patch.setattr(workspace_store.os, "supports_dir_fd", dir_fd)
        patch.setattr(workspace_store.os, "supports_follow_symlinks", follow)
        for name, function in original_journal.items():
            patch.setattr(workspace_store, name, wrap(function))
        try:
            if action is None:
                store.restore_backup(archive, overwrite=True)
            else:
                action()
        except _SimulatedCrash:
            return True
    return False


@pytest.mark.parametrize("after", [False, True], ids=["before-step", "after-step"])
def test_restore_crash_at_every_mutation_step_recovers_to_a_complete_state(tmp_path, monkeypatch, after):
    archive = _restore_archive([
        ("projects/existing.json", b"replacement"),
        ("projects/newdir/new.json", b"new-value"),
        ("chats/chat.json", b"chat-new"),
    ])
    crash_at, completed_without_crash = 1, False
    outcomes = set()
    while not completed_without_crash:
        root = tmp_path / f"ws-{crash_at}"
        store = WorkspaceStore(root)
        (store.projects / "existing.json").write_bytes(b"original")
        (store.chats / "chat.json").write_bytes(b"chat-old")
        crashed = _crash_restore_at(store, archive, monkeypatch, crash_at, after=after)
        if not crashed:
            completed_without_crash = True
        reopened = WorkspaceStore(root)
        assert reopened.restore_recovery_error is None, (crash_at, reopened.restore_recovery_error)
        state = (
            (reopened.projects / "existing.json").read_bytes(),
            (reopened.projects / "newdir" / "new.json").read_bytes()
            if (reopened.projects / "newdir" / "new.json").exists() else None,
            (reopened.chats / "chat.json").read_bytes(),
        )
        assert state in {
            (b"original", None, b"chat-old"),
            (b"replacement", b"new-value", b"chat-new"),
        }, (crash_at, state)
        outcomes.add(state[0])
        assert _restore_leftovers(root) == [], (crash_at, _restore_leftovers(root))
        # The recovered workspace is fully usable again.
        reopened.create_backup()
        crash_at += 1
        assert crash_at < 100
    assert outcomes == {b"original", b"replacement"}


@pytest.mark.parametrize("restore_crash_fraction", [0.25, 0.5, 0.95])
def test_crash_during_recovery_itself_is_recovered_on_the_next_open(tmp_path, monkeypatch, restore_crash_fraction):
    archive = _restore_archive([
        ("projects/existing.json", b"replacement"),
        ("projects/newdir/new.json", b"new-value"),
    ])
    # Count the restore's mutating steps once, then crash at a fraction of them
    # (0.95 lands after the journal is committed, during backup cleanup).
    def fresh(path):
        store = WorkspaceStore(path)
        (store.projects / "existing.json").write_bytes(b"original")
        return store

    total = 1
    while _crash_restore_at(fresh(tmp_path / f"count-{total}"), archive, monkeypatch, total, after=True):
        total += 1
    restore_crash_at = max(1, int((total - 1) * restore_crash_fraction))
    recovery_crash_at, finished = 1, False
    while not finished:
        root = tmp_path / f"ws-{recovery_crash_at}"
        store = fresh(root)
        assert _crash_restore_at(store, archive, monkeypatch, restore_crash_at, after=True)
        assert list(root.glob(".workspace-restore-*.txn"))
        crashed = _crash_restore_at(
            store, archive, monkeypatch, recovery_crash_at, after=True,
            action=lambda: WorkspaceStore(root),
        )
        finished = not crashed
        reopened = WorkspaceStore(root)
        assert reopened.restore_recovery_error is None, (recovery_crash_at, reopened.restore_recovery_error)
        new_path = reopened.projects / "newdir" / "new.json"
        state = ((reopened.projects / "existing.json").read_bytes(),
                 new_path.read_bytes() if new_path.exists() else None)
        assert state in {(b"original", None), (b"replacement", b"new-value")}, (recovery_crash_at, state)
        if restore_crash_fraction > 0.9:
            # Crashed after commit: recovery must finish the restore, never undo it.
            assert state == (b"replacement", b"new-value")
        else:
            assert state == (b"original", None)
        assert _restore_leftovers(root) == []
        recovery_crash_at += 1
        assert recovery_crash_at < 50


def test_torn_final_journal_record_is_ignored_because_its_mutation_never_started(tmp_path):
    root = tmp_path / "workspace"
    store = WorkspaceStore(root)
    target = store.projects / "new-record.json"
    temporary_name = ".workspace-restore-stage-" + "7" * 32
    temporary = store.projects / temporary_name
    temporary.write_bytes(b"staged")
    new_identity = workspace_store._restore_identity(temporary.stat())
    os.link(temporary, target)
    marker = _write_restore_recovery_journal(
        store, state="in_progress",
        entries=[_restore_journal_entry(
            ["projects", "new-record.json"], temporary_name, None, new_identity, None,
        )],
    )
    with marker.open("a", encoding="utf-8") as handle:
        handle.write('{"op":"comm')  # process died mid-append of the commit record
    reopened = WorkspaceStore(root)
    assert reopened.restore_recovery_error is None
    assert not target.exists() and not temporary.exists() and not marker.exists()


def test_failed_append_truncates_its_torn_tail(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    store = WorkspaceStore(root)
    root_fd = workspace_store._open_directory_chain_nofollow(store.root)
    try:
        marker = ".workspace-restore-" + "8" * 32 + ".txn"
        workspace_store._create_restore_journal(root_fd, marker, {
            "schema_version": 2, "created_at": "x", "overwrite": False, "members": []})
        size = (store.root / marker).stat().st_size
        real_write = workspace_store.os.write
        calls = {"n": 0}

        def short_then_fail(fd, data):
            calls["n"] += 1
            if calls["n"] == 1:
                return real_write(fd, bytes(data[:3]))
            raise OSError(28, "simulated disk full")

        monkeypatch.setattr(workspace_store.os, "write", short_then_fail)
        with pytest.raises(OSError, match="disk full"):
            workspace_store._append_restore_journal(root_fd, marker, {"op": "commit"})
        monkeypatch.undo()
        assert (store.root / marker).stat().st_size == size
    finally:
        os.close(root_fd)


def test_restore_journal_io_is_linear_in_member_count(tmp_path, monkeypatch):
    # Guards against reintroducing whole-document journal rewrites (quadratic).
    store = WorkspaceStore(tmp_path / "workspace")
    sizes = []
    original_append = workspace_store._append_restore_journal

    def measure(root_fd, marker, record):
        sizes.append(len(workspace_store._restore_journal_line(record)))
        return original_append(root_fd, marker, record)

    monkeypatch.setattr(workspace_store, "_append_restore_journal", measure)
    store.restore_backup(_restore_archive([(f"projects/p{i:03d}.json", b"x") for i in range(200)]))
    assert len(sizes) == 2 * 200 + 1
    assert max(sizes) < 400
