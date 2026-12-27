"""Support code for the Research Workspace browser end-to-end suite.

* ``StreamlitServer`` runs the real ``app.py`` as a separate process in an
  isolated working directory, so all workspace data lives under that directory
  and a restart can only recover what was persisted to disk.
* PDF fixtures are generated with ReportLab's ``invariant`` mode, so the bytes
  (and therefore every SHA-256 the tests assert) are identical on every run.
* Helpers wrap Streamlit's DOM: navigation buttons, ``<details>`` expanders,
  file uploaders, downloads and alert messages.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_PATH = REPO_ROOT / "app.py"

# (page id, sidebar button label, page heading). The id is the stable key; the label
# and heading are the plain-language names shown to people. A label of None means the
# page is not in the sidebar and is reached through the work (see ``go``).
SECTION_PAGES = (
    ("Projects", "Projects", "Projects"),
    ("New Research", "New Research", "New Research"),
    ("Research Facets", None, "Source Tools"),
    ("Access & Evidence", None, "Find & Collect Sources"),
    ("Systematic Review", None, "Systematic Review"),
    ("Research Map", None, "Plan & Write"),
    ("Write", None, "Plan & Write"),
    ("Plan & Write", "Plan & Write", "Plan & Write"),
    ("Chats", "Recent", "Project Chat"),
    ("Settings", "Settings", "Settings"),
)
SECTIONS = tuple((page_id, heading) for page_id, _, heading in SECTION_PAGES)
LABELS = {page_id: label for page_id, label, _ in SECTION_PAGES}
HEADINGS = dict(SECTIONS)
# Evidence tools: opened from papers, or along the workflow with the next-step button.
EVIDENCE_FLOW = ("Access & Evidence", "Systematic Review")
FLOW_LABELS = {"Access & Evidence": "Find & Collect Sources",
               "Systematic Review": "Systematic Review"}
PLAN_WRITE_VIEWS = {"Research Map": "Research Map", "Write": "Write"}

DEFAULT_TIMEOUT_MS = int(os.environ.get("SYCO_E2E_TIMEOUT_MS", "30000"))


# --------------------------------------------------------------------------- fixtures

def write_pdf(path: Path, *, title: str = "E2E Synthetic Paper", pages: int = 1,
              passage: str = "This deterministic evidence passage validates browser PDF extraction, "
                             "page provenance and project persistence.") -> Path:
    """Write a deterministic text PDF; identical arguments give identical bytes."""
    document = canvas.Canvas(str(path), pagesize=letter, invariant=1)
    document.setTitle(title)
    for number in range(1, pages + 1):
        document.drawString(72, 720, f"{title} - page {number}")
        document.drawString(72, 700, passage)
        document.drawString(72, 680, f"Sycophancy measurement result {number}: models agreed with incorrect users.")
        document.showPage()
    document.save()
    return path


def write_large_pdf(path: Path, *, text_pages: int, noise_megabytes: int, seed: int = 7) -> Path:
    """Deterministic large PDF: many text pages plus one incompressible image page."""
    import random
    from reportlab.lib.utils import ImageReader
    from PIL import Image

    document = canvas.Canvas(str(path), pagesize=letter, invariant=1)
    for number in range(1, text_pages + 1):
        document.drawString(72, 720, f"Large fixture page {number}")
        document.drawString(72, 700, f"Sycophancy measurement result {number}: deterministic large-file passage.")
        document.showPage()
    side = int((noise_megabytes * 1024 * 1024 / 3) ** 0.5)
    noise = random.Random(seed).randbytes(side * side * 3)
    document.drawImage(ImageReader(Image.frombytes("RGB", (side, side), noise)), 36, 36, width=540, height=540)
    document.showPage()
    document.save()
    return path


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def workspace_files(workspace_root: Path) -> dict[str, str]:
    """Relative path -> SHA-256 for every regular file in a workspace tree."""
    root = Path(workspace_root)
    if not root.exists():
        return {}
    return {
        p.relative_to(root).as_posix(): sha256_file(p)
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.name != ".workspace.lock"
    }


def load_projects(workspace_root: Path) -> list[dict]:
    projects_dir = Path(workspace_root) / "projects"
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(projects_dir.glob("*.json"))]


# --------------------------------------------------------------------------- server

def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


class StreamlitServer:
    """The real Streamlit app in its own process, rooted in ``workdir``."""

    def __init__(self, workdir: Path, log_path: Path):
        self.workdir = Path(workdir)
        self.log_path = Path(log_path)
        self.process: subprocess.Popen | None = None
        self.base_url = ""
        self.starts = 0
        self.extra_env: dict[str, str] = {}

    @property
    def workspace(self) -> Path:
        return self.workdir / "data" / "workspace"

    def _command(self, port: int) -> list[str]:
        return [
            sys.executable, "-m", "streamlit", "run", str(APP_PATH),
            "--server.address=127.0.0.1", f"--server.port={port}",
            "--server.headless=true", "--server.fileWatcherType=none",
            "--browser.gatherUsageStats=false",
        ]

    def _environment(self) -> dict[str, str]:
        env = os.environ.copy()
        # Offline by default: no model credentials and no embedding downloads.
        # Empty values (not removal) stop app.py's load_dotenv from filling them
        # in from a developer's local .env, which would enable real model calls.
        # The egress proxy and provider keys are blanked the same way, so provider
        # searches fail closed instead of reaching the network.
        for key in ("RESEARCH_LLM_ENDPOINT", "RESEARCH_LLM_API_KEY", "RESEARCH_LLM_MODEL",
                    "PUBLIC_EGRESS_PROXY", "PATENTSVIEW_API_KEY", "USPTO_ODP_API_KEY",
                    "COURTLISTENER_API_TOKEN"):
            env[key] = ""
        env.update({
            "DISABLE_EMBEDDINGS": "1",
            "DISABLE_RERANKER": "1",
            "STREAMLIT_BROWSER_GATHER_USAGE_STATS": "false",
            "STREAMLIT_SERVER_HEADLESS": "true",
            "PYTHONPATH": os.pathsep.join(filter(None, [str(REPO_ROOT / "src"), env.get("PYTHONPATH")])),
        })
        env.update(self.extra_env)
        return env

    def start(self, timeout_s: float = 90) -> str:
        if self.process is not None and self.process.poll() is None:
            raise RuntimeError("Server already running")
        self.workdir.mkdir(parents=True, exist_ok=True)
        port = free_port()
        self.starts += 1
        with self.log_path.open("a", encoding="utf-8") as log:
            log.write(f"\n===== start #{self.starts} on port {port} at {time.strftime('%H:%M:%S')} =====\n")
        log_handle = self.log_path.open("a", encoding="utf-8")
        self.process = subprocess.Popen(self._command(port), cwd=self.workdir, env=self._environment(),
                                        stdout=log_handle, stderr=subprocess.STDOUT)
        log_handle.close()
        self.base_url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(f"Streamlit exited during startup:\n{self.log_tail()}")
            try:
                with urllib.request.urlopen(self.base_url + "/_stcore/health", timeout=1) as response:
                    if response.status == 200:
                        return self.base_url
            except (OSError, urllib.error.URLError):
                time.sleep(0.2)
        raise RuntimeError(f"Streamlit not healthy within {timeout_s}s:\n{self.log_tail()}")

    def stop(self) -> None:
        """Graceful shutdown (SIGTERM), then reap."""
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=10)
        self.process = None

    def kill(self) -> None:
        """Abrupt termination (SIGKILL) to simulate a crash or power loss."""
        if self.process is None:
            return
        if self.process.poll() is None:
            os.kill(self.process.pid, signal.SIGKILL)
            self.process.wait(timeout=10)
        self.process = None

    def restart(self) -> str:
        self.stop()
        return self.start()

    def log_tail(self, lines: int = 80) -> str:
        if not self.log_path.exists():
            return ""
        return "\n".join(self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])


# --------------------------------------------------------------------------- Streamlit DOM helpers

def open_app(page, base_url: str) -> None:
    page.goto(base_url, wait_until="domcontentloaded", timeout=60_000)
    page.get_by_role("heading", name="New Research", exact=True).wait_for(timeout=60_000)
    wait_idle(page)


_IDLE_JS = """() => {
    const app = document.querySelector('[data-testid="stApp"]');
    return !!app
        && app.dataset.testScriptState !== 'running'
        && app.dataset.testConnectionState === 'CONNECTED'
        && document.querySelectorAll('[data-stale="true"]').length === 0;
}"""


def wait_idle(page, timeout_ms: int = DEFAULT_TIMEOUT_MS, settle_checks: int = 3) -> None:
    """Wait until Streamlit has finished its script run and replaced stale elements.

    Streamlit exposes the run state as ``data-test-script-state`` on ``stApp``
    (the status widget only shows a "Stop" control, so its text is not a
    reliable signal) and marks not-yet-replaced elements ``data-stale="true"``.
    The idle state must hold for several consecutive checks so that a rerun
    triggered by the preceding action, which starts asynchronously, is not missed.
    """
    deadline = time.monotonic() + timeout_ms / 1000
    stable = 0
    while stable < settle_checks:
        remaining = max(1, int((deadline - time.monotonic()) * 1000))
        page.wait_for_function(_IDLE_JS, timeout=remaining)
        stable += 1
        page.wait_for_timeout(100)
        if not page.evaluate(_IDLE_JS):
            stable = 0


def _sidebar(page, section: str) -> None:
    page.get_by_test_id("stSidebar").get_by_role("button", name=LABELS[section], exact=True).click()
    page.get_by_role("heading", name=HEADINGS[section], exact=True).wait_for(timeout=DEFAULT_TIMEOUT_MS)
    wait_idle(page)


def go(page, section: str) -> None:
    """Open a section by its page id, the way a person reaches it.

    Sidebar sections are clicked in the sidebar. Research Map and the Write
    view are the two views of Plan & Write. Source Tools opens from New
    Research. The evidence tools are walked to with each page's next-step button.
    """
    if section in PLAN_WRITE_VIEWS:
        _sidebar(page, "Plan & Write")
        # Research Map / Write are options of the view switch (a segmented control).
        page.get_by_test_id("stButtonGroup").get_by_text(PLAN_WRITE_VIEWS[section], exact=True).first.click()
        wait_idle(page)
        return
    if section == "Research Facets":
        _sidebar(page, "New Research")
        page.get_by_role("button", name=re.compile(r"^Source tools:")).click()
        page.get_by_role("heading", name=HEADINGS[section], exact=True).wait_for(timeout=DEFAULT_TIMEOUT_MS)
        wait_idle(page)
        return
    if section in EVIDENCE_FLOW:
        _sidebar(page, "New Research")
        for step in EVIDENCE_FLOW[:EVIDENCE_FLOW.index(section) + 1]:
            page.get_by_role("button", name=f"Go to {FLOW_LABELS[step]}", exact=True).click()
            page.get_by_role("heading", name=FLOW_LABELS[step], exact=True).wait_for(timeout=DEFAULT_TIMEOUT_MS)
            wait_idle(page)
        return
    _sidebar(page, section)


def switch_on(page, label: str) -> None:
    page.get_by_test_id("stCheckbox").filter(has_text=label).get_by_text(label, exact=True).click()
    wait_idle(page)


def open_pdf_tools(page) -> None:
    """The single-paper PDF tools, on Find & Collect Sources."""
    go(page, "Access & Evidence")
    switch_on(page, "Work with a PDF step by step")


def open_claim_check(page) -> None:
    """The claim check, beside the draft in Plan & Write."""
    go(page, "Write")
    switch_on(page, "Check a claim")


def active_section(page) -> str:
    """The navigation button Streamlit renders as primary is the active section."""
    sidebar = page.get_by_test_id("stSidebar")
    # Sidebar buttons carry a Material icon whose ligature text (e.g. "search") renders
    # on its own line before the label; the label is the last non-empty line.
    text = sidebar.get_by_test_id("stBaseButton-primary").first.inner_text()
    return [line.strip() for line in text.splitlines() if line.strip()][-1]


def assert_no_app_exception(page) -> None:
    exceptions = page.get_by_test_id("stException")
    if exceptions.count():
        raise AssertionError("Streamlit rendered an exception:\n" + exceptions.first.inner_text())


def expand(page, summary_text: str) -> None:
    """Open an st.expander by its summary text.

    Immediately after a rerun (e.g. one triggered by a download button) Streamlit
    can briefly keep the stale and the new element in the DOM together, so wait
    until exactly one summary remains before acting on it.
    """
    summary = page.locator("summary").filter(has_text=summary_text)
    summary.first.wait_for(state="visible", timeout=DEFAULT_TIMEOUT_MS)
    deadline = time.monotonic() + DEFAULT_TIMEOUT_MS / 1000
    while True:
        wait_idle(page)
        count = summary.count()
        if count == 1:
            try:
                if not summary.evaluate("(s) => s.parentElement.open"):
                    summary.click()
                wait_idle(page)
                return
            except Exception:  # Replaced by a rerun between count() and evaluate(); retry.
                pass
        if time.monotonic() > deadline:
            raise AssertionError(f"Expected one expander {summary_text!r}, found {count}")
        page.wait_for_timeout(200)


def single(page, locator, description: str):
    """Wait until a locator resolves to exactly one element (reruns can leave stale copies)."""
    locator.first.wait_for(state="visible", timeout=DEFAULT_TIMEOUT_MS)
    deadline = time.monotonic() + DEFAULT_TIMEOUT_MS / 1000
    while locator.count() != 1:
        if time.monotonic() > deadline:
            raise AssertionError(f"Expected one {description}, found {locator.count()}")
        page.wait_for_timeout(200)
    return locator


def upload(page, uploader_label: str, *paths: Path) -> None:
    uploader = single(page, page.get_by_test_id("stFileUploader").filter(has_text=uploader_label),
                      f"uploader {uploader_label!r}")
    uploader.locator('input[type="file"]').set_input_files([str(p) for p in paths])
    for path in paths:
        uploader.get_by_text(Path(path).name, exact=True).wait_for(timeout=DEFAULT_TIMEOUT_MS)
    wait_idle(page)


def click(page, name: str, timeout_ms: int = DEFAULT_TIMEOUT_MS) -> None:
    page.get_by_role("button", name=name, exact=True).click()
    wait_idle(page, timeout_ms=timeout_ms)


def download(page, button_name: str, destination: Path) -> Path:
    with page.expect_download(timeout=DEFAULT_TIMEOUT_MS) as event:
        page.get_by_role("button", name=button_name, exact=True).click()
    event.value.save_as(destination)
    wait_idle(page)
    return Path(destination)


def alert(page, kind: str, pattern: str | re.Pattern):
    """Locate a visible st.success/info/warning/error message matching pattern."""
    testid = {"success": "stAlertContentSuccess", "info": "stAlertContentInfo",
              "warning": "stAlertContentWarning", "error": "stAlertContentError"}[kind]
    regex = pattern if isinstance(pattern, re.Pattern) else re.compile(re.escape(pattern))
    locator = page.get_by_test_id(testid).filter(has_text=regex).first
    deadline = time.monotonic() + DEFAULT_TIMEOUT_MS / 1000
    while True:
        # A rerun can collapse the enclosing st.expander or replace the element,
        # so re-resolve and reopen until the message is visible or time runs out.
        try:
            if locator.count() and locator.is_visible():
                return locator
            if locator.count():
                locator.evaluate("e => { const d = e.closest('details');"
                                 " if (d && !d.open) d.querySelector('summary').click(); }")
        except Exception:  # Element detached by a rerun between calls; retry.
            pass
        if time.monotonic() > deadline:
            locator.wait_for(state="visible", timeout=1)  # Raises with Playwright's diagnostics.
        page.wait_for_timeout(250)


def create_project(page, name: str, description: str = "") -> None:
    go(page, "Projects")
    enter_text(page, "Project name", name)
    enter_text(page, "Description", description)
    click(page, "Create project")
    page.get_by_test_id("stHeading").filter(has_text=name).first.wait_for(timeout=DEFAULT_TIMEOUT_MS)


def open_project_and_export(page, name: str, destination: Path) -> dict:
    go(page, "Projects")
    # The project card's heading and its Open button share one horizontal block.
    card = page.get_by_test_id("stHorizontalBlock").filter(
        has=page.get_by_test_id("stHeading").filter(has_text=re.compile("^" + re.escape(name) + "$")))
    card.get_by_role("button", name="Open", exact=True).first.click()
    wait_idle(page)
    download(page, "Export project JSON", destination)
    return json.loads(Path(destination).read_text(encoding="utf-8"))


def enter_text(page, label: str, text: str) -> None:
    """Fill a text input/area and commit it (Streamlit commits on blur)."""
    field = page.get_by_label(label, exact=True)
    field.fill(text)
    field.blur()
    wait_idle(page)


def set_checkbox(page, label: str, checked: bool) -> None:
    """Streamlit styles checkboxes with an overlay label; click the visible label."""
    box = page.get_by_label(label, exact=True)
    if box.is_checked() != checked:
        page.get_by_test_id("stCheckbox").filter(has_text=label).get_by_text(label, exact=True).click()
        wait_idle(page)
    assert box.is_checked() == checked, f"checkbox {label!r} did not change"


def selected_value(page, label: str) -> str:
    """Current value of a Streamlit selectbox (rendered as a labelled input)."""
    return page.get_by_label(label, exact=True).input_value()


def chat_input(page):
    return page.get_by_placeholder("Ask about this project or add a research note")


def send_chat(page, text: str) -> None:
    box = chat_input(page)
    box.fill(text)
    box.press("Enter")
    page.get_by_text(text, exact=True).first.wait_for(timeout=DEFAULT_TIMEOUT_MS)
    wait_idle(page)


@contextmanager
def timed(label: str, sink: list):
    start = time.monotonic()
    try:
        yield
    finally:
        sink.append({"step": label, "seconds": round(time.monotonic() - start, 3)})
