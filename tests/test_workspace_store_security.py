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


def _write_restore_recovery_journal(store, *, state, entries):
    import json
    import uuid

    marker = store.root / (".workspace-restore-" + uuid.uuid4().hex + ".txn")
    marker.write_text(
        json.dumps({
            "schema_version": 2,
            "created_at": "2026-12-01T00:00:00+00:00",
            "overwrite": True,
            "members": ["/".join(entry["path"]) for entry in entries],
            "state": state,
            "entries": entries,
        }),
        encoding="utf-8",
    )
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

    with pytest.raises(ValueError, match="unexpected destination"):
        WorkspaceStore(root)
    assert target.read_bytes() == b"unexpected concurrent replacement"
    assert backup.read_bytes() == b"original"
    assert temporary.read_bytes() == b"expected staged content"
    assert marker.exists()


def test_restore_preserves_recovery_journal_when_commit_state_update_fails(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    store = WorkspaceStore(root)
    existing = store.projects / "record.json"
    existing.write_bytes(b"original")
    archive = _restore_archive([("projects/record.json", b"replacement")])
    original_write = workspace_store._write_restore_journal

    def fail_commit_update(root_fd, marker, journal, *, create=False):
        if journal["state"] == "committed":
            raise OSError("simulated journal commit fsync failure")
        return original_write(root_fd, marker, journal, create=create)

    monkeypatch.setattr(workspace_store, "_write_restore_journal", fail_commit_update)
    with pytest.raises(RuntimeError, match="commit journal update failed"):
        store.restore_backup(archive, overwrite=True)

    marker = next(store.root.glob(".workspace-restore-*.txn"))
    assert existing.read_bytes() == b"replacement"
    assert any(path.name.startswith(".workspace-restore-backup-") for path in store.projects.iterdir())

    monkeypatch.setattr(workspace_store, "_write_restore_journal", original_write)
    reopened = WorkspaceStore(root)

    assert (reopened.projects / "record.json").read_bytes() == b"original"
    assert not marker.exists()
    assert not any(path.name.startswith(".workspace-restore-backup-") for path in reopened.projects.iterdir())
