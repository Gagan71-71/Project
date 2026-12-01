"""Playwright smoke for the real Streamlit navigation and local workspace flow.

The test is enabled in CI by SYCO_BROWSER_E2E=1. Local runs skip unless the
operator explicitly opts in and has installed the managed Chromium browser.
No scholarly provider or model endpoint is called by this workflow.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest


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


def test_streamlit_browser_navigation_project_persistence_and_export(tmp_path):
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
        try:
            _wait_for_streamlit(process, health_url, log_path)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page()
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

                    page.get_by_role("button", name="Research Map", exact=True).click()
                    page.get_by_role("heading", name="Research Map", exact=True).wait_for(timeout=20_000)
                    page.get_by_text("Saved research", exact=True).wait_for(timeout=20_000)
                finally:
                    browser.close()
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
