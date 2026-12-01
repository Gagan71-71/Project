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
