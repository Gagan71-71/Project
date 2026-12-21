from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

import pytest

playwright = pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright

from e2e_support import expand


pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_NATIVE_BROWSER_E2E") != "1",
    reason="Native browser E2E is enabled only in the dedicated browser CI job.",
)

ROOT = Path(__file__).resolve().parents[2]
BASE_URL = "http://127.0.0.1:8765"


@pytest.fixture(scope="module")
def running_workspace():
    env = os.environ.copy()
    env["DISABLE_EMBEDDINGS"] = "1"
    env["STREAMLIT_SERVER_HEADLESS"] = "true"
    env["STREAMLIT_BROWSER_GATHER_USAGE_STATS"] = "false"
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(ROOT / "app.py"),
            "--server.address=127.0.0.1",
            "--server.port=8765",
            "--server.headless=true",
            "--browser.gatherUsageStats=false",
        ],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(60):
            if process.poll() is not None:
                pytest.fail("Streamlit exited before the browser smoke test could connect.")
            try:
                with urlopen(BASE_URL, timeout=2) as response:
                    if response.status == 200:
                        break
            except Exception:
                time.sleep(1)
        else:
            pytest.fail("Research Workspace did not become ready within 60 seconds.")
        yield BASE_URL
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def test_new_research_exposes_causal_analysis_and_evidence_lab(running_workspace):
    with sync_playwright() as playwright_context:
        browser = playwright_context.chromium.launch()
        page = browser.new_page()
        try:
            page.goto(running_workspace, wait_until="domcontentloaded", timeout=30000)
            page.get_by_role("heading", name="New Research").wait_for(timeout=30000)
            # The causal toggle lives in the collapsed "Search controls" expander; a
            # visibility check without opening it can never pass (it was previously
            # masked because CI skipped this module without SYCO_BROWSER_E2E=1).
            expand(page, "Search controls")
            label = "Extract causal relationships from retrieved abstracts"
            causal_toggle = page.get_by_test_id("stCheckbox").filter(has_text=label)
            causal_toggle.get_by_text(label, exact=True).wait_for(state="visible", timeout=15000)
            assert causal_toggle.get_by_role("checkbox").count() == 1
            assert not causal_toggle.get_by_role("checkbox").is_checked(), "causal extraction must be opt-in"
            assert page.get_by_text("Maximum papers for causal extraction").first.is_visible()

            # The evidence tools left the sidebar: walk the workflow with the next-step buttons.
            page.get_by_role("button", name="Go to Find & Collect Sources").click()
            page.get_by_role("heading", name="Find & Collect Sources").wait_for(timeout=15000)
            page.get_by_role("button", name="Go to Extract & Examine Evidence").click()
            page.get_by_role("heading", name="Extract & Examine Evidence").wait_for(timeout=15000)
            # The heading renders before the uploader; is_visible() does not wait, so
            # waiting for the uploader itself removes a race seen once in CI.
            page.get_by_label("Study PDFs (upload two or more)").wait_for(state="visible", timeout=15000)
        finally:
            browser.close()
