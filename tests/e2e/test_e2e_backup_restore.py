"""Workspace backup, restore into a separate workspace, SHA-256 integrity and corruption handling."""
from __future__ import annotations

import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

import pytest

from e2e_support import (
    open_pdf_tools,
    StreamlitServer, alert, assert_no_app_exception, click, create_project, download, expand, go,
    load_projects, open_app, open_project_and_export, sha256_file, upload, workspace_files, write_pdf,
)
from e2e_support import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT / "src"))
from sycophancy_search.workspace_store import WorkspaceStore  # noqa: E402

RESTORED = re.compile(r"^Restored (\d+) files; skipped (\d+) existing files\.$")


def _populate(page, server, tmp_path) -> Path:
    """Project + saved PDF with evidence through the UI, plus a chat saved by an earlier version."""
    pdf = write_pdf(tmp_path / "backup-paper.pdf", pages=2)
    open_app(page, server.base_url)
    create_project(page, "Backup Project", "Round-trip fixture")
    open_pdf_tools(page)
    upload(page, "Upload research paper PDF", pdf)
    click(page, "Extract paper text")
    page.get_by_text(re.compile(r"^Extracted [\d,]+ characters")).wait_for()
    expand(page, "Save source PDF and extraction to a project")
    click(page, "Save PDF, extracted text and evidence chunks")
    alert(page, "success", "PDF, page-level extraction and evidence chunks saved")
    chats = WorkspaceStore(server.workspace)
    chat = chats.create_chat("Earlier chat", load_projects(server.workspace)[0]["id"])
    chats.add_message(chat["id"], "user", "Note to survive backup")
    return pdf


def _restore(page, backup: Path, *, overwrite: bool = False) -> None:
    go(page, "Settings")
    upload(page, "Restore from a workspace backup ZIP", backup)
    if overwrite:
        page.get_by_test_id("stCheckbox").filter(has_text="Overwrite files with matching paths").get_by_text(
            "Overwrite files with matching paths").click()
    click(page, "Restore workspace backup")


def _zip_member_hashes(backup: Path) -> dict[str, str]:
    with zipfile.ZipFile(backup) as archive:
        return {i.filename: hashlib.sha256(archive.read(i)).hexdigest() for i in archive.infolist() if not i.is_dir()}


@pytest.fixture
def second_server(tmp_path, context):
    instance = StreamlitServer(tmp_path / "restore-target", tmp_path / "restore-target.log")
    yield instance
    # Close this server's pages first so they do not log connection errors
    # while polling a server that the fixture is about to stop.
    for open_page in list(context.pages):
        if instance.base_url and open_page.url.startswith(instance.base_url):
            open_page.close()
    instance.stop()


def test_backup_restores_into_a_separate_workspace_with_identical_hashes(page, context, server, second_server, tmp_path):
    pdf = _populate(page, server, tmp_path)
    go(page, "Settings")
    backup = download(page, "Download complete workspace backup", tmp_path / "workspace-backup.zip")
    source_files = workspace_files(server.workspace)

    # The archive is byte-identical to the live workspace, file by file.
    members = _zip_member_hashes(backup)
    assert members == source_files
    assert any(name.startswith("documents/") and digest == sha256_file(pdf) for name, digest in members.items())

    second_server.start()
    target = context.new_page()
    open_app(target, second_server.base_url)
    assert load_projects(second_server.workspace) == []
    _restore(target, backup)
    restored = alert(target, "success", RESTORED)
    assert int(RESTORED.match(restored.inner_text()).group(1)) == len(source_files)
    assert workspace_files(second_server.workspace) == source_files

    target.reload(wait_until="domcontentloaded")
    target.get_by_role("heading", name="New Research", exact=True).wait_for()
    exported = open_project_and_export(target, "Backup Project", tmp_path / "restored-project.json")
    document = next(a for a in exported["artifacts"] if a["type"] == "source_document")["payload"]
    assert document["sha256"] == sha256_file(pdf)
    assert sha256_file(second_server.workspace / document["stored_path"]) == sha256_file(pdf)
    restored_chats = WorkspaceStore(second_server.workspace)
    chat = restored_chats.list_chats()[0]
    assert restored_chats.get_chat(chat["id"])["messages"][0]["content"] == "Note to survive backup"

    # The restored workspace survives a restart of the target process.
    target.close()
    second_server.restart()
    assert workspace_files(second_server.workspace) == source_files


def test_restore_skips_existing_files_unless_overwrite_is_selected(page, server, tmp_path):
    _populate(page, server, tmp_path)
    go(page, "Settings")
    backup = download(page, "Download complete workspace backup", tmp_path / "backup.zip")
    project_file = next((server.workspace / "projects").glob("*.json"))
    original = project_file.read_bytes()

    _restore(page, backup)
    first = RESTORED.match(alert(page, "success", RESTORED).inner_text())
    assert first.group(1) == "0" and int(first.group(2)) == len(_zip_member_hashes(backup))

    # Local edit after the backup; restore without overwrite keeps it, overwrite reverts it.
    edited = json.loads(original); edited["description"] = "edited after backup"
    project_file.write_text(json.dumps(edited), encoding="utf-8")
    page.reload(wait_until="domcontentloaded")
    page.get_by_role("heading", name="New Research", exact=True).wait_for()
    _restore(page, backup, overwrite=True)
    second = RESTORED.match(alert(page, "success", RESTORED).inner_text())
    assert int(second.group(1)) == len(_zip_member_hashes(backup))
    assert project_file.read_bytes() == original


def _corrupt_variants(backup: Path, tmp_path: Path) -> dict[str, Path]:
    data = backup.read_bytes()
    variants: dict[str, bytes] = {}
    flipped = bytearray(data)
    with zipfile.ZipFile(backup) as archive:
        info = max((i for i in archive.infolist() if not i.is_dir()), key=lambda i: i.compress_size)
    offset = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra) + info.compress_size // 2
    flipped[offset] ^= 0xFF
    variants["crc-corrupted"] = bytes(flipped)
    variants["truncated"] = data[: len(data) // 2]
    variants["not-a-zip"] = b"definitely not a zip archive"
    traversal = io.BytesIO()
    with zipfile.ZipFile(traversal, "w") as archive:
        archive.writestr("projects/ok.json", "{}")
        archive.writestr("../escape.json", "{}")
    variants["path-traversal"] = traversal.getvalue()
    unsupported = io.BytesIO()
    with zipfile.ZipFile(unsupported, "w") as archive:
        archive.writestr("projects/ok.json", "{}")
        archive.writestr("secrets/.env", "TOKEN=x")
    variants["unsupported-root"] = unsupported.getvalue()
    paths = {}
    for name, payload in variants.items():
        paths[name] = tmp_path / f"{name}.zip"
        paths[name].write_bytes(payload)
    return paths


def test_corrupted_or_malicious_backups_are_rejected_without_any_write(page, context, server, second_server, tmp_path):
    _populate(page, server, tmp_path)
    go(page, "Settings")
    backup = download(page, "Download complete workspace backup", tmp_path / "good.zip")
    second_server.start()
    target = context.new_page()
    open_app(target, second_server.base_url)
    create_project(target, "Pre-existing Target Project")
    baseline = workspace_files(second_server.workspace)

    for name, variant in _corrupt_variants(backup, tmp_path).items():
        target.reload(wait_until="domcontentloaded")
        target.get_by_role("heading", name="New Research", exact=True).wait_for()
        _restore(target, variant)
        alert(target, "error", "Backup restore failed:")
        assert_no_app_exception(target)
        assert workspace_files(second_server.workspace) == baseline, f"{name} modified the workspace"
    assert not (second_server.workdir / "data" / "escape.json").exists()
    assert not (second_server.workspace / "secrets").exists()


def test_workspace_backup_includes_research_maps(context, server, tmp_path):
    import sys
    from e2e_support import REPO_ROOT
    sys.path.insert(0, str(REPO_ROOT / "src"))
    from sycophancy_search.workspace_store import WorkspaceStore
    store = WorkspaceStore(server.workspace)
    project = store.create_project("Map Backup Project")
    store.save_item(project["id"], {"title": "Seed", "doi": "10.1234/seed"})
    server.start()
    page = context.new_page()
    open_app(page, server.base_url)
    go(page, "Research Map")
    page.get_by_role("heading", name="Research graph").wait_for()
    click(page, "Create research map")
    alert(page, "success", "Research map created and saved.")
    go(page, "Settings")
    backup = download(page, "Download complete workspace backup", tmp_path / "maps.zip")
    with zipfile.ZipFile(backup) as archive:
        assert any("research_map" in name for name in archive.namelist())
