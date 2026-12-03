"""PDF upload, extraction, evidence persistence, restart recovery and upload edge cases."""
from __future__ import annotations

import json
import re
import tempfile
import time
from pathlib import Path

import pytest

from e2e_support import (
    REPO_ROOT, alert, assert_no_app_exception, click, create_project, download, enter_text, expand, go, load_projects,
    open_app, open_project_and_export, sha256_file, timed, upload, wait_idle, workspace_files,
    write_large_pdf, write_pdf,
)

EXTRACTED = re.compile(r"^Extracted [\d,]+ characters from (\d+) pages in \d+(?:\.\d+)?s\.$")
SAVED = "PDF, page-level extraction and evidence chunks saved with a content hash."
# Expected when the server is stopped while a page is still connected.
DISCONNECT_NOISE = (r"WebSocket|websocket|ERR_CONNECTION|Failed to fetch|NetworkError|net::|Load failed|"
                    r"Client Error in reaching server endpoint|Streamlit server is not responding|"
                    r"Could not connect to 127\.0\.0\.1|Could not connect to the server")  # WebKit's generic refused-connection wording


def _upload_and_extract(page, pdf: Path, timeout_ms: int = 60_000) -> int:
    go(page, "New Research")
    expand(page, "Paper extraction & evidence workspace")
    upload(page, "Upload research paper PDF", pdf)
    click(page, "Extract paper text", timeout_ms=timeout_ms)
    message = page.get_by_text(EXTRACTED)
    message.wait_for(timeout=timeout_ms)
    return int(EXTRACTED.match(message.inner_text()).group(1))


def _save_document(page) -> None:
    expand(page, "Save source PDF and extraction to a project")
    click(page, "Save PDF, extracted text and evidence chunks")


def _source_documents(workspace: Path) -> list[dict]:
    return [a for p in load_projects(workspace) for a in p["artifacts"] if a["type"] == "source_document"]


def _assert_workspace_consistent(workspace: Path) -> dict:
    """Every JSON record parses and every referenced document matches its hash."""
    report = {"json_files": 0, "documents": 0, "orphan_temp_files": []}
    for path in workspace.rglob("*.json"):
        json.loads(path.read_text(encoding="utf-8"))
        report["json_files"] += 1
    for document in _source_documents(workspace):
        stored = workspace / document["payload"]["stored_path"]
        assert stored.is_file(), f"artifact references missing file {stored}"
        assert sha256_file(stored) == document["payload"]["sha256"]
        report["documents"] += 1
    report["orphan_temp_files"] = sorted(p.name for p in workspace.rglob(".*") if p.is_file() and p.suffix != ".lock")
    return report


def test_pdf_upload_extraction_evidence_persistence_and_graceful_restart(page, context, server, tmp_path, diagnostics):
    pdf = write_pdf(tmp_path / "persist-paper.pdf", pages=2)
    temp_before = set(Path(tempfile.gettempdir()).glob("tmp*.pdf"))
    open_app(page, server.base_url)
    create_project(page, "Persistence Project")
    with timed("upload+extract", diagnostics.steps):
        assert _upload_and_extract(page, pdf) == 2
    text = download(page, "Download extracted text", tmp_path / "extracted.txt").read_text(encoding="utf-8")
    assert "deterministic evidence passage" in text
    _save_document(page)
    alert(page, "success", SAVED)

    documents = _source_documents(server.workspace)
    assert len(documents) == 1
    payload = documents[0]["payload"]
    assert payload["sha256"] == sha256_file(pdf) and payload["page_count"] == 2
    assert payload["evidence_chunks"] and {c["page"] for c in payload["evidence_chunks"]} == {1, 2}
    assert all(c["paper_id"] == payload["sha256"] for c in payload["evidence_chunks"])
    assert sha256_file(server.workspace / payload["stored_path"]) == payload["sha256"]
    # Regression: the uploaded PDF is no longer left behind in the temp directory.
    assert set(Path(tempfile.gettempdir()).glob("tmp*.pdf")) - temp_before == set()
    # Regression: the extraction cache stays beside the workspace, not in the repository.
    assert (server.workdir / "data" / "extraction_cache").is_dir()

    before = workspace_files(server.workspace)
    page.close()
    with timed("graceful restart", diagnostics.steps):
        server.restart()
    assert workspace_files(server.workspace) == before
    fresh = context.new_page()
    open_app(fresh, server.base_url)
    exported = open_project_and_export(fresh, "Persistence Project", tmp_path / "after-restart.json")
    recovered = [a for a in exported["artifacts"] if a["type"] == "source_document"]
    assert [a["payload"]["sha256"] for a in recovered] == [payload["sha256"]]
    assert recovered[0]["payload"]["evidence_chunks"] == payload["evidence_chunks"]


def test_repeated_save_does_not_duplicate_the_document(page, server, tmp_path):
    pdf = write_pdf(tmp_path / "duplicate.pdf")
    open_app(page, server.base_url)
    create_project(page, "Duplicate Save Project")
    _upload_and_extract(page, pdf)
    _save_document(page)
    alert(page, "success", SAVED)
    click(page, "Save PDF, extracted text and evidence chunks")
    alert(page, "info", "This PDF is already saved to the selected project.")
    assert len(_source_documents(server.workspace)) == 1
    assert len(list((server.workspace / "documents").rglob("*.pdf"))) == 1


def test_sigkill_after_save_recovers_a_consistent_workspace(page, context, server, tmp_path, diagnostics):
    diagnostics.allow_console(DISCONNECT_NOISE)
    pdf = write_pdf(tmp_path / "crash-after.pdf")
    open_app(page, server.base_url)
    create_project(page, "Crash After Save")
    _upload_and_extract(page, pdf)
    _save_document(page)
    alert(page, "success", SAVED)
    server.kill()  # Simulated crash: no graceful shutdown.
    server.start()
    report = _assert_workspace_consistent(server.workspace)
    assert report["documents"] == 1 and report["orphan_temp_files"] == []
    fresh = context.new_page()
    open_app(fresh, server.base_url)
    exported = open_project_and_export(fresh, "Crash After Save", tmp_path / "recovered.json")
    assert [a["payload"]["sha256"] for a in exported["artifacts"] if a["type"] == "source_document"] == [sha256_file(pdf)]


def test_sigkill_during_save_never_leaves_corrupt_records(page, context, server, tmp_path, diagnostics):
    diagnostics.allow_console(DISCONNECT_NOISE)
    pdf = write_pdf(tmp_path / "crash-during.pdf", pages=3)
    open_app(page, server.base_url)
    create_project(page, "Crash During Save")
    _upload_and_extract(page, pdf)
    expand(page, "Save source PDF and extraction to a project")
    page.get_by_role("button", name="Save PDF, extracted text and evidence chunks", exact=True).click()
    server.kill()  # Kill without waiting for the save to finish.
    server.start()
    report = _assert_workspace_consistent(server.workspace)
    diagnostics.steps.append({"step": "kill-during-save outcome", **report})
    # Either the save completed atomically or it did not happen; never a partial record.
    assert report["documents"] in (0, 1)
    fresh = context.new_page()
    open_app(fresh, server.base_url)
    go(fresh, "Projects")
    fresh.get_by_text("Crash During Save", exact=True).first.wait_for()
    assert_no_app_exception(fresh)


def test_interrupted_extraction_does_not_persist_partial_state(page, server, tmp_path):
    pdf = write_pdf(tmp_path / "interrupt.pdf", pages=150)
    open_app(page, server.base_url)
    create_project(page, "Interrupt Project")
    go(page, "New Research")
    expand(page, "Paper extraction & evidence workspace")
    upload(page, "Upload research paper PDF", pdf)
    page.get_by_role("button", name="Extract paper text", exact=True).click()
    # Navigate away immediately; Streamlit interrupts the running script.
    go(page, "Projects")
    assert_no_app_exception(page)
    assert _source_documents(server.workspace) == []
    go(page, "New Research")
    assert_no_app_exception(page)
    # Leaving the section discards the unrendered uploader's file (Streamlit widget
    # lifecycle). The app remains usable: re-uploading and extracting completes.
    assert _upload_and_extract(page, pdf, timeout_ms=120_000) == 150
    assert _source_documents(server.workspace) == []


@pytest.mark.parametrize("payload, name", [
    (b"This is plain text pretending to be a PDF.", "not-really.pdf"),
    (b"%PDF-1.7\n1 0 obj << /Type /Catalog >> truncated", "truncated.pdf"),
])
def test_invalid_pdf_uploads_fail_clearly_and_persist_nothing(page, server, tmp_path, payload, name):
    bad = tmp_path / name
    bad.write_bytes(payload)
    open_app(page, server.base_url)
    create_project(page, "Invalid Upload Project")
    before = workspace_files(server.workspace)
    go(page, "New Research")
    expand(page, "Paper extraction & evidence workspace")
    upload(page, "Upload research paper PDF", bad)
    click(page, "Extract paper text")
    alert(page, "error", "Extraction failed:")
    assert page.get_by_text(EXTRACTED).count() == 0
    assert page.get_by_role("button", name="Save PDF, extracted text and evidence chunks").count() == 0
    assert workspace_files(server.workspace) == before


def test_disallowed_file_type_is_rejected_by_the_uploader(page, server, tmp_path):
    text_file = tmp_path / "notes.txt"
    text_file.write_text("not a pdf", encoding="utf-8")
    open_app(page, server.base_url)
    go(page, "New Research")
    expand(page, "Paper extraction & evidence workspace")
    uploader = page.get_by_test_id("stFileUploader").filter(has_text="Upload research paper PDF")
    uploader.locator('input[type="file"]').set_input_files(str(text_file))
    wait_idle(page)
    uploader.get_by_text(re.compile(r"not allowed|not supported", re.I)).first.wait_for()
    assert page.get_by_role("button", name="Extract paper text").count() == 0


def test_large_pdf_within_configured_limit_round_trips(page, server, tmp_path, diagnostics):
    pdf = write_large_pdf(tmp_path / "large.pdf", text_pages=300, noise_megabytes=12)
    size_mb = pdf.stat().st_size / 1_048_576
    diagnostics.steps.append({"step": "large fixture", "megabytes": round(size_mb, 2), "sha256": sha256_file(pdf)})
    assert 10 < size_mb < 200  # Streamlit's default server.maxUploadSize is 200 MB.
    open_app(page, server.base_url)
    create_project(page, "Large File Project")
    with timed("large upload+extract", diagnostics.steps):
        assert _upload_and_extract(page, pdf, timeout_ms=180_000) == 301
    _save_document(page)
    alert(page, "success", SAVED)
    stored = _source_documents(server.workspace)[0]["payload"]
    assert stored["sha256"] == sha256_file(pdf)
    assert sha256_file(server.workspace / stored["stored_path"]) == stored["sha256"]


def test_upload_above_configured_limit_is_refused(page, server, tmp_path):
    server.stop()
    server.extra_env["STREAMLIT_SERVER_MAX_UPLOAD_SIZE"] = "1"  # megabytes
    server.start()
    pdf = write_large_pdf(tmp_path / "too-large.pdf", text_pages=1, noise_megabytes=3)
    open_app(page, server.base_url)
    go(page, "New Research")
    expand(page, "Paper extraction & evidence workspace")
    uploader = page.get_by_test_id("stFileUploader").filter(has_text="Upload research paper PDF")
    uploader.get_by_text(re.compile(r"\b1\s?MB per file", re.I)).first.wait_for()
    uploader.locator('input[type="file"]').set_input_files(str(pdf))
    wait_idle(page)
    # Streamlit marks the rejected file in place (the reason is a hover tooltip);
    # the file never reaches the app, so no extraction control is offered.
    uploader.get_by_text("too-large.pdf", exact=True).wait_for()
    page.wait_for_timeout(2_000)
    assert page.get_by_role("button", name="Extract paper text").count() == 0
    assert not (server.workspace / "documents").exists() or not any((server.workspace / "documents").rglob("*.pdf"))


def test_missing_stored_document_does_not_break_projects_or_backup(page, context, server, tmp_path):
    pdf = write_pdf(tmp_path / "to-be-deleted.pdf")
    open_app(page, server.base_url)
    create_project(page, "Missing Document Project")
    _upload_and_extract(page, pdf)
    _save_document(page)
    alert(page, "success", SAVED)
    page.close()
    server.stop()
    stored = server.workspace / _source_documents(server.workspace)[0]["payload"]["stored_path"]
    stored.unlink()
    server.start()

    fresh = context.new_page()
    open_app(fresh, server.base_url)
    exported = open_project_and_export(fresh, "Missing Document Project", tmp_path / "missing.json")
    assert len([a for a in exported["artifacts"] if a["type"] == "source_document"]) == 1
    go(fresh, "Settings")
    assert_no_app_exception(fresh)
    backup = download(fresh, "Download complete workspace backup", tmp_path / "backup.zip")
    import zipfile
    with zipfile.ZipFile(backup) as archive:
        assert archive.testzip() is None
        assert not any(name.endswith(".pdf") for name in archive.namelist())
    go(fresh, "Research Map")
    assert_no_app_exception(fresh)


def test_evidence_bundle_ui_exports_validates_and_persists_imported_provenance(page, server, tmp_path):
    pdf = write_pdf(tmp_path / "bundle-source.pdf", title="Evidence Bundle Source", pages=2)
    open_app(page, server.base_url)
    create_project(page, "Evidence Bundle Project")
    assert _upload_and_extract(page, pdf) == 2
    _save_document(page)
    alert(page, "success", SAVED)

    go(page, "Projects")
    page.get_by_role("button", name="Open", exact=True).last.click()
    wait_idle(page)
    expand(page, "Evidence bundle — provenance-preserving export/import")
    exported_path = download(page, "Export evidence bundle JSON", tmp_path / "evidence-bundle.json")
    bundle = json.loads(exported_path.read_text(encoding="utf-8"))
    from sycophancy_search.evidence_bundle import import_evidence_bundle
    validated = import_evidence_bundle(bundle)
    assert bundle["record_count"] == 2
    assert len(validated["records"]) == 2
    assert validated["content_sha256"] == bundle["content_sha256"]
    assert all(row["document_sha256"] == sha256_file(pdf) for row in validated["records"])

    upload(page, "Import evidence bundle JSON", exported_path)
    click(page, "Validate and import evidence bundle")
    assert_no_app_exception(page)
    project = next(p for p in load_projects(server.workspace) if p["name"] == "Evidence Bundle Project")
    imported = [a for a in project["artifacts"] if a["type"] == "imported_evidence_bundle"]
    assert len(imported) == 1
    payload = imported[0]["payload"]
    assert payload["validation_status"] == "integrity_verified"
    assert payload["content_sha256"] == bundle["content_sha256"]
    assert payload["record_count"] == 2
    assert len(payload["records"]) == 2

    go(page, "Evidence Lab")
    expand(page, "Use an imported evidence bundle")
    click(page, "Load selected bundle passages")
    evidence_input = page.get_by_label("Evidence passages as JSON")
    assert '"evidence_id"' in evidence_input.input_value()
    enter_text(page, "Research claim", "The uploaded study reports a measurable research finding")
    click(page, "Assess claim")
    page.get_by_text("insufficient_evidence").first.wait_for()
    assert_no_app_exception(page)
