from concurrent.futures import ProcessPoolExecutor
import multiprocessing
from pathlib import Path
from sycophancy_search.workspace_store import WorkspaceStore


def _append_message(args):
    directory, chat_id, worker, count = args
    store = WorkspaceStore(directory)
    for i in range(count):
        store.add_message(chat_id, "user", f"worker={worker}; message={i}")
    return count


def test_cross_process_chat_updates_are_not_lost(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    chat = store.create_chat("Concurrency test")
    workers, per_worker = 6, 12
    args = [(str(store.root), chat["id"], worker, per_worker) for worker in range(workers)]
    with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        assert sum(pool.map(_append_message, args)) == workers * per_worker
    persisted = store.get_chat(chat["id"])
    assert len(persisted["messages"]) == workers * per_worker
    assert len({m["content"] for m in persisted["messages"]}) == workers * per_worker


def test_workspace_backup_excludes_internal_lock_file(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    store.create_project("backup test")
    backup = store.create_backup()
    import io, zipfile
    with zipfile.ZipFile(io.BytesIO(backup)) as archive:
        assert ".workspace.lock" not in archive.namelist()
