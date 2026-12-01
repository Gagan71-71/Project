"""Playwright smoke for the real Streamlit navigation and local workspace flow.

The test is enabled in CI by SYCO_BROWSER_E2E=1. Local runs skip unless the
operator explicitly opts in and has installed the managed Chromium and WebKit browsers.
No scholarly provider or model endpoint is called by this workflow.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


def _write_synthetic_pdf(path: Path):
    document = canvas.Canvas(str(path), pagesize=letter)
    document.setTitle("CI Synthetic Paper")
    document.drawString(72, 720, "CI synthetic research paper")
    document.drawString(
        72, 700,
        "This deterministic evidence passage validates browser PDF extraction, page provenance and project persistence.",
    )
    document.save()


def _free_local_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def _wait_for_streamlit(process, health_url, log_path, timeout_seconds=90):
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            detail = log_path.read_text(encoding="utf-8", errors="replace")
            pytest.fail(f"Streamlit exited before becoming healthy. Log:\n{detail}")
        try:
            with urllib.request.urlopen(health_url, timeout=1) as response:
                if response.status == 200:
                    return
        except (OSError, urllib.error.URLError):
            time.sleep(0.25)
    detail = log_path.read_text(encoding="utf-8", errors="replace")
    pytest.fail(f"Streamlit did not become healthy within {timeout_seconds}s. Log:\n{detail}")


def _stop_streamlit(process):
    """Stop a Streamlit process and reap it before a recovery launch."""
    if process is None:
        return
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)


_URL_IN_TEXT = re.compile(r"https?://[^\\s\\\"'<>]+", re.IGNORECASE)
_SECRET_ASSIGNMENT = re.compile(
    r"""
    (?P<prefix>
        [\\\"']?
        (?:authorization|proxy-authorization|(?:x-)?api[_-]?key|
           access[_-]?token|refresh[_-]?token|id[_-]?token|
           client[_-]?secret|secret|password|passwd|token)
        [\\\"']?
        \\s*[:=]\\s*
    )
    (?:
        \\"(?:\\\\.|[^\\\"])*\\"
        |'(?:\\\\.|[^'])*'
        |(?:Bearer|Basic)\\s+[^\\s,;&}\\]]+
        |[^\\s,;&}\\]]+
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)
_AUTH_SCHEME = re.compile(r"\\b(Bearer|Basic)\\s+[A-Za-z0-9._~+/-]+=*", re.IGNORECASE)


def _safe_diagnostic_url(raw_url: str) -> str:
    """Remove URL user-info, query parameters and fragments before diagnostics."""
    try:
        parsed = urlsplit(str(raw_url))
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return "[redacted-url]"
    if not parsed.scheme or not hostname:
        return "[redacted-url]"
    host = f"[{hostname}]" if ":" in hostname and not hostname.startswith("[") else hostname
    if port is not None:
        host = f"{host}:{port}"
    return urlunsplit((parsed.scheme, host, parsed.path, "", ""))


def _safe_diagnostic_text(value: object) -> str:
    """Redact URLs and common credential forms before persisting browser diagnostics."""
    message = str(value)
    message = _URL_IN_TEXT.sub(lambda match: _safe_diagnostic_url(match.group(0)), message)
    message = _SECRET_ASSIGNMENT.sub(lambda match: match.group("prefix") + "[redacted]", message)
    message = _AUTH_SCHEME.sub(r"\\1 [redacted]", message)
    return message[:2000]


@pytest.mark.parametrize("browser_name", ("chromium", "webkit"))
def test_streamlit_browser_navigation_project_persistence_and_export(tmp_path, browser_name):
    if os.environ.get("SYCO_BROWSER_E2E") != "1":
        pytest.skip("Set SYCO_BROWSER_E2E=1 to run the full Streamlit browser workflow")

    from playwright.sync_api import sync_playwright

    root = Path(__file__).resolve().parents[1]
    port = _free_local_port()
    base_url = f"http://127.0.0.1:{port}"
    health_url = base_url + "/_stcore/health"
    log_path = tmp_path / "streamlit-browser.log"
    environment = os.environ.copy()
    environment["DISABLE_EMBEDDINGS"] = "1"
    environment["STREAMLIT_BROWSER_GATHER_USAGE_STATS"] = "false"
    environment["STREAMLIT_SERVER_HEADLESS"] = "true"
    python_path = [str(root / "src")]
    if environment.get("PYTHONPATH"):
        python_path.append(environment["PYTHONPATH"])
    environment["PYTHONPATH"] = os.pathsep.join(python_path)

    command = [
        sys.executable, "-m", "streamlit", "run", str(root / "app.py"),
        "--server.address=127.0.0.1",
        f"--server.port={port}",
        "--server.headless=true",
        "--server.fileWatcherType=none",
        "--browser.gatherUsageStats=false",
    ]

    with log_path.open("w", encoding="utf-8") as log_file:
        process = subprocess.Popen(
            command,
            cwd=tmp_path,
            env=environment,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )
        recovery_log = None
        restore_log = None
        try:
            _wait_for_streamlit(process, health_url, log_path)
            with sync_playwright() as playwright:
                browser = getattr(playwright, browser_name).launch(headless=True)
                context = browser.new_context(accept_downloads=True)
                artifact_dir = Path(
                    os.environ.get("SYCO_BROWSER_ARTIFACT_DIR", tmp_path / "browser-artifacts")
                )
                artifact_dir.mkdir(parents=True, exist_ok=True)
                trace_path = artifact_dir / f"{browser_name}-trace.zip"
                screenshot_path = artifact_dir / f"{browser_name}-failure.png"
                diagnostics_path = artifact_dir / f"{browser_name}-diagnostics.json"
                diagnostics = {
                    "browser": browser_name,
                    "console_errors": [],
                    "page_errors": [],
                    "failed_requests": [],
                    "http_errors": [],
                }

                def _safe_url(raw_url):
                    return _safe_diagnostic_url(raw_url)

                def _safe_text(value):
                    return _safe_diagnostic_text(value)

                def _observe(page):
                    page.on(
                        "console",
                        lambda message: diagnostics["console_errors"].append(_safe_text(message.text))
                        if message.type == "error" else None,
                    )
                    page.on("pageerror", lambda error: diagnostics["page_errors"].append(_safe_text(error)))
                    page.on(
                        "requestfailed",
                        lambda request: diagnostics["failed_requests"].append({
                            "url": _safe_url(request.url),
                            "failure": _safe_text(request.failure or "unknown"),
                        }),
                    )
                    page.on(
                        "response",
                        lambda response: diagnostics["http_errors"].append({
                            "url": _safe_url(response.url),
                            "status": response.status,
                        }) if response.status >= 400 else None,
                    )

                page = None
                try:
                    context.tracing.start(screenshots=True, snapshots=True, sources=True)
                    page = context.new_page()
                    _observe(page)
                    page.goto(base_url, wait_until="domcontentloaded", timeout=60_000)
                    page.get_by_role("heading", name="New research", exact=True).wait_for(timeout=60_000)

                    navigation = (
                        ("Access & Evidence", "Access & Evidence Coverage"),
                        ("Evidence Lab", "Evidence Intelligence Lab"),
                        ("Systematic Review", "Systematic Review Workspace"),
                        ("Projects", "Projects"),
                        ("Chats", "Chats"),
                        ("Research Map", "Research Map"),
                        ("Settings", "Settings"),
                        ("New Research", "New research"),
                    )
                    for label, heading in navigation:
                        page.get_by_role("button", name=label, exact=True).click()
                        page.get_by_role("heading", name=heading, exact=True).wait_for(timeout=20_000)

                    project_name = "CI Browser Persistence"
                    page.get_by_role("button", name="Projects", exact=True).click()
                    page.get_by_label("Project name", exact=True).fill(project_name)
                    page.get_by_label("Description", exact=True).fill("Temporary Playwright persistence fixture")
                    page.get_by_role("button", name="Create project", exact=True).click()
                    page.get_by_text(project_name, exact=True).wait_for(timeout=20_000)

                    page.reload(wait_until="domcontentloaded")
                    # Streamlit resets page selection on a full browser reload; the
                    # project record itself must remain persisted in the workspace.
                    page.get_by_role("heading", name="New research", exact=True).wait_for(timeout=30_000)
                    page.get_by_role("button", name="Projects", exact=True).click()
                    page.get_by_role("heading", name="Projects", exact=True).wait_for(timeout=20_000)
                    page.get_by_text(project_name, exact=True).wait_for(timeout=20_000)

                    page.get_by_role("button", name="New Research", exact=True).click()
                    page.get_by_role("heading", name="New research", exact=True).wait_for(timeout=20_000)
                    # Streamlit renders st.expander as a <details>/<summary> pair,
                    # not an ARIA button. Target the actual summary semantics.
                    extraction_summary = page.locator("summary").filter(
                        has_text="Paper extraction & evidence workspace"
                    )
                    extraction_summary.wait_for(state="visible", timeout=20_000)
                    assert extraction_summary.count() == 1
                    if not extraction_summary.evaluate("(summary) => summary.parentElement.open"):
                        extraction_summary.click()
                    uploader = page.get_by_test_id("stFileUploader").filter(
                        has_text="Upload research paper PDF"
                    )
                    assert uploader.count() == 1
                    uploader.wait_for(state="visible", timeout=20_000)
                    file_input = uploader.locator('input[type="file"]')
                    assert file_input.count() == 1

                    pdf_path = tmp_path / "ci-synthetic-paper.pdf"
                    _write_synthetic_pdf(pdf_path)
                    file_input.set_input_files(str(pdf_path))
                    page.get_by_role("button", name="Extract paper text", exact=True).click()
                    # Match only the extraction-result sentence. A broad "Extracted"
                    # substring also matches the download, preview and save controls,
                    # causing Playwright strict-mode failures.
                    extraction_result = page.get_by_text(
                        re.compile(r"^Extracted \d+ characters from \d+ pages in \d+(?:\.\d+)?s\.$")
                    )
                    extraction_result.wait_for(timeout=30_000)

                    save_document_summary = page.locator("summary").filter(
                        has_text="Save source PDF and extraction to a project"
                    )
                    save_document_summary.wait_for(state="visible", timeout=20_000)
                    assert save_document_summary.count() == 1
                    if not save_document_summary.evaluate("(summary) => summary.parentElement.open"):
                        save_document_summary.click()
                    save_document_button = page.get_by_role(
                        "button", name="Save PDF, extracted text and evidence chunks", exact=True
                    )
                    save_document_button.wait_for(state="visible", timeout=20_000)
                    save_document_button.click()
                    # Wait for the save result to be rendered before inspecting the
                    # expander. Streamlit may preserve or reset the details open state
                    # across reruns, so toggle only when the success message is hidden.
                    save_confirmation = page.get_by_text(
                        "PDF, page-level extraction and evidence chunks saved with a content hash.",
                        exact=True,
                    )
                    save_confirmation.wait_for(state="attached", timeout=20_000)
                    save_document_summary.wait_for(state="visible", timeout=20_000)
                    if not save_document_summary.evaluate("(summary) => summary.parentElement.open"):
                        save_document_summary.click()
                    save_confirmation.wait_for(state="visible", timeout=20_000)

                    # Download buttons trigger a Streamlit rerun. Finish all actions
                    # on this session first, then open a fresh session to verify the
                    # saved project/document state independently.
                    with page.expect_download(timeout=20_000) as text_download_event:
                        page.get_by_role("button", name="Download extracted text", exact=True).click()
                    text_download = text_download_event.value
                    extracted_text_path = tmp_path / "extracted-paper.txt"
                    text_download.save_as(extracted_text_path)
                    assert "deterministic evidence passage" in extracted_text_path.read_text(encoding="utf-8")

                    # A browser reload is not a process-recovery test. Stop the
                    # original Streamlit server, then launch a new process from the
                    # same isolated working directory so only on-disk workspace data
                    # can satisfy the checks below.
                    page.close()
                    _stop_streamlit(process)
                    process = None
                    log_file.flush()
                    log_file.close()

                    recovery_port = _free_local_port()
                    recovery_base_url = f"http://127.0.0.1:{recovery_port}"
                    recovery_health_url = recovery_base_url + "/_stcore/health"
                    recovery_command = [
                        f"--server.port={recovery_port}" if argument == f"--server.port={port}" else argument
                        for argument in command
                    ]
                    recovery_log = log_path.open("a", encoding="utf-8")
                    process = subprocess.Popen(
                        recovery_command,
                        cwd=tmp_path,
                        env=environment,
                        stdout=recovery_log,
                        stderr=subprocess.STDOUT,
                    )
                    _wait_for_streamlit(process, recovery_health_url, log_path)

                    page = context.new_page()
                    _observe(page)
                    page.goto(recovery_base_url, wait_until="domcontentloaded", timeout=60_000)
                    page.get_by_role("heading", name="New research", exact=True).wait_for(timeout=60_000)

                    page.get_by_role("button", name="Projects", exact=True).click()
                    page.get_by_role("heading", name="Projects", exact=True).wait_for(timeout=20_000)
                    page.get_by_text(project_name, exact=True).wait_for(timeout=20_000)

                    page.get_by_role("button", name="Research Map", exact=True).click()
                    page.get_by_role("heading", name="Research Map", exact=True).wait_for(timeout=20_000)
                    page.get_by_text("Saved research", exact=True).wait_for(timeout=20_000)

                    page.get_by_role("button", name="Projects", exact=True).click()
                    page.get_by_role("heading", name="Projects", exact=True).wait_for(timeout=20_000)
                    page.get_by_text(project_name, exact=True).wait_for(timeout=20_000)
                    # The project card action is distinct from the selectbox popup button also named "Open".
                    page.get_by_test_id("stBaseButton-secondary").filter(has_text="Open").click()
                    with page.expect_download(timeout=20_000) as download_event:
                        page.get_by_role("button", name="Export project JSON", exact=True).click()
                    download = download_event.value
                    assert download.suggested_filename.endswith(".json")
                    export_path = tmp_path / "project-export.json"
                    download.save_as(export_path)
                    exported_project = json.loads(export_path.read_text(encoding="utf-8"))
                    assert exported_project["name"] == project_name

                    source_documents = [
                        artifact for artifact in exported_project["artifacts"]
                        if artifact.get("type") == "source_document"
                    ]
                    assert len(source_documents) == 1
                    document_payload = source_documents[0]["payload"]
                    assert document_payload["file_name"] == pdf_path.name
                    assert document_payload["page_count"] == 1
                    assert document_payload["characters_extracted"] > 35
                    assert "deterministic evidence passage" in document_payload["full_text"]
                    assert document_payload["sha256"] == hashlib.sha256(pdf_path.read_bytes()).hexdigest()
                    assert document_payload["evidence_chunks"]
                    assert document_payload["evidence_chunks"][0]["page"] == 1

                    # Export a full workspace backup from the recovered process. The
                    # archive must contain both the project manifest and the original
                    # source PDF bytes, not just the browser-visible metadata.
                    page.get_by_role("button", name="Settings", exact=True).click()
                    page.get_by_role("heading", name="Settings", exact=True).wait_for(timeout=20_000)
                    with page.expect_download(timeout=20_000) as backup_download_event:
                        page.get_by_role("button", name="Download complete workspace backup", exact=True).click()
                    backup_download = backup_download_event.value
                    backup_path = tmp_path / "workspace-backup.zip"
                    backup_download.save_as(backup_path)
                    assert backup_path.stat().st_size > 0

                    stored_path = Path(document_payload["stored_path"]).as_posix()
                    with zipfile.ZipFile(backup_path, "r") as backup_archive:
                        backup_members = set(backup_archive.namelist())
                        assert f"projects/{exported_project['id']}.json" in backup_members
                        assert stored_path in backup_members
                        assert backup_archive.testzip() is None
                        assert backup_archive.read(stored_path) == pdf_path.read_bytes()

                    # Restore into a different, initially empty workspace. This
                    # exercises the actual Settings upload/restore flow rather than
                    # proving only that the original workspace directory survived.
                    page.close()
                    _stop_streamlit(process)
                    process = None
                    if recovery_log is not None:
                        recovery_log.flush()
                        recovery_log.close()
                        recovery_log = None

                    restore_root = tmp_path / "restored-workspace"
                    restore_root.mkdir()
                    restore_port = _free_local_port()
                    restore_base_url = f"http://127.0.0.1:{restore_port}"
                    restore_health_url = restore_base_url + "/_stcore/health"
                    restore_command = [
                        f"--server.port={restore_port}" if argument == f"--server.port={port}" else argument
                        for argument in command
                    ]
                    restore_log = log_path.open("a", encoding="utf-8")
                    process = subprocess.Popen(
                        restore_command,
                        cwd=restore_root,
                        env=environment,
                        stdout=restore_log,
                        stderr=subprocess.STDOUT,
                    )
                    _wait_for_streamlit(process, restore_health_url, log_path)

                    page = context.new_page()
                    _observe(page)
                    page.goto(restore_base_url, wait_until="domcontentloaded", timeout=60_000)
                    page.get_by_role("heading", name="New research", exact=True).wait_for(timeout=60_000)
                    page.get_by_role("button", name="Settings", exact=True).click()
                    page.get_by_role("heading", name="Settings", exact=True).wait_for(timeout=20_000)

                    restore_uploader = page.get_by_test_id("stFileUploader").filter(
                        has_text="Restore from a workspace backup ZIP"
                    )
                    restore_uploader.wait_for(state="visible", timeout=20_000)
                    restore_file_input = restore_uploader.locator('input[type="file"]')
                    assert restore_file_input.count() == 1
                    restore_file_input.set_input_files(str(backup_path))
                    restore_button = page.get_by_role("button", name="Restore workspace backup", exact=True)
                    restore_button.wait_for(state="visible", timeout=20_000)
                    restore_button.click()
                    restore_confirmation = page.get_by_text(
                        re.compile(r"^Restored \d+ files; skipped 0 existing files\.$")
                    )
                    restore_confirmation.wait_for(state="visible", timeout=30_000)

                    # Reload so the sidebar/project list is read from the restored
                    # workspace, then export the restored project and verify its
                    # on-disk source document against the original content hash.
                    page.reload(wait_until="domcontentloaded")
                    page.get_by_role("heading", name="New research", exact=True).wait_for(timeout=30_000)
                    page.get_by_role("button", name="Projects", exact=True).click()
                    page.get_by_role("heading", name="Projects", exact=True).wait_for(timeout=20_000)
                    page.get_by_text(project_name, exact=True).wait_for(timeout=20_000)
                    page.get_by_test_id("stBaseButton-secondary").filter(has_text="Open").click()
                    with page.expect_download(timeout=20_000) as restored_export_event:
                        page.get_by_role("button", name="Export project JSON", exact=True).click()
                    restored_export = restored_export_event.value
                    restored_export_path = tmp_path / "restored-project-export.json"
                    restored_export.save_as(restored_export_path)
                    restored_project = json.loads(restored_export_path.read_text(encoding="utf-8"))
                    assert restored_project["id"] == exported_project["id"]
                    assert restored_project["name"] == project_name

                    restored_documents = [
                        artifact for artifact in restored_project["artifacts"]
                        if artifact.get("type") == "source_document"
                    ]
                    assert len(restored_documents) == 1
                    restored_payload = restored_documents[0]["payload"]
                    assert restored_payload["sha256"] == document_payload["sha256"]
                    assert restored_payload["stored_path"] == document_payload["stored_path"]
                    restored_workspace = (restore_root / "data" / "workspace").resolve()
                    restored_document_path = (restored_workspace / restored_payload["stored_path"]).resolve()
                    assert restored_document_path.is_relative_to(restored_workspace)
                    restored_bytes = restored_document_path.read_bytes()
                    assert restored_bytes == pdf_path.read_bytes()
                    assert hashlib.sha256(restored_bytes).hexdigest() == restored_payload["sha256"]
                except Exception:
                    if page is not None and not page.is_closed():
                        try:
                            page.screenshot(path=str(screenshot_path), full_page=True)
                        except Exception as screenshot_error:
                            diagnostics["screenshot_error"] = _safe_text(screenshot_error)
                    raise
                finally:
                    try:
                        context.tracing.stop(path=str(trace_path))
                    except Exception as trace_error:
                        diagnostics["trace_error"] = _safe_text(trace_error)
                    diagnostics_path.write_text(
                        json.dumps(diagnostics, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    browser.close()
        finally:
            _stop_streamlit(process)
            if recovery_log is not None:
                recovery_log.close()
            if restore_log is not None:
                restore_log.close()



def test_browser_diagnostic_url_removes_userinfo_query_and_fragment():
    raw = "https://alice:password@example.test/api/search?access_token=top-secret#private"
    assert _safe_diagnostic_url(raw) == "https://example.test/api/search"


def test_browser_diagnostic_text_redacts_json_headers_and_assignment_credentials():
    message = (
        '{"api_key": "key-123", "refresh_token":"refresh-456", '
        '"client_secret":"client-789"} Authorization: Bearer header-abc '
        "x-api-key=extra-321"
    )
    safe = _safe_diagnostic_text(message)
    for secret in ("key-123", "refresh-456", "client-789", "header-abc", "extra-321"):
        assert secret not in safe
    assert safe.count("[redacted]") >= 5


def test_browser_diagnostic_text_removes_embedded_url_credentials():
    message = "Request failed: https://user:pass@example.test/path?token=secret#fragment"
    safe = _safe_diagnostic_text(message)
    for secret in ("user", "pass", "token=secret", "fragment"):
        assert secret not in safe
    assert "https://example.test/path" in safe
