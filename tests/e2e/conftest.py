"""Browser E2E harness: browser selection, isolated servers and failure diagnostics.

Enable with ``SYCO_BROWSER_E2E=1``. Choose engines with ``--e2e-browser``
(repeatable) or ``SYCO_E2E_BROWSERS=chromium,webkit``; the default is chromium.
Each test runs once per selected engine; a Chromium pass is never reused as
WebKit evidence.

Per test and engine, ``test-results/e2e/<engine>/<test>/`` receives
``diagnostics.json`` (console messages, page errors, failed requests, HTTP
error responses, step timings). On failure it also receives full-page
screenshots of every open page, a Playwright trace (``trace.zip``) and the
Streamlit server log. ``SYCO_E2E_TRACE=always`` keeps traces for passing tests and
``SYCO_E2E_SCREENSHOTS=always`` keeps a final full-page screenshot of each open page.
``test-results/e2e/<engine>/environment.json`` records browser, Playwright,
Python, Streamlit and OS versions as observed at run time.

Uncaught page errors and console errors fail the test (at teardown) unless
the test explicitly allows a pattern. Aborted requests are recorded but do
not fail a test, because tests deliberately stop servers and reload pages.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import pytest

from e2e_support import REPO_ROOT, StreamlitServer

ARTIFACT_ROOT = Path(os.environ.get("SYCO_E2E_ARTIFACTS", REPO_ROOT / "test-results" / "e2e"))
SUPPORTED = ("chromium", "webkit", "firefox")


def pytest_addoption(parser):
    parser.addoption("--e2e-browser", action="append", default=[],
                     help="Browser engine for E2E tests (chromium, webkit, firefox); repeatable")


def _selected_browsers(config) -> list[str]:
    chosen = config.getoption("--e2e-browser") or [
        b.strip() for b in os.environ.get("SYCO_E2E_BROWSERS", "chromium").split(",") if b.strip()]
    unknown = sorted(set(chosen) - set(SUPPORTED))
    if unknown:
        raise pytest.UsageError(f"Unsupported E2E browser(s): {unknown}")
    return list(dict.fromkeys(chosen))


def pytest_generate_tests(metafunc):
    if "browser_name" in metafunc.fixturenames:
        metafunc.parametrize("browser_name", _selected_browsers(metafunc.config), scope="session")


def pytest_collection_modifyitems(config, items):
    if os.environ.get("SYCO_BROWSER_E2E") == "1":
        return
    skip = pytest.mark.skip(reason="Set SYCO_BROWSER_E2E=1 to run the browser end-to-end suite")
    for item in items:
        if "/e2e/" in item.nodeid.replace("\\", "/"):
            item.add_marker(skip)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    setattr(item, "rep_" + report.when, report)


# --------------------------------------------------------------------------- browser

def _package_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


@pytest.fixture(scope="session")
def playwright_instance():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        yield playwright


@pytest.fixture(scope="session")
def browser(playwright_instance, browser_name):
    engine = getattr(playwright_instance, browser_name)
    options = {"headless": True}
    executable = os.environ.get(f"SYCO_E2E_{browser_name.upper()}_EXECUTABLE")
    if executable:
        options["executable_path"] = executable
    if browser_name == "chromium" and hasattr(os, "geteuid") and os.geteuid() == 0:
        options["args"] = ["--no-sandbox"]  # Chrome refuses its sandbox as root (containers).
    try:
        instance = engine.launch(**options)
    except Exception as exc:  # Report the real reason instead of a generic skip.
        pytest.fail(f"Could not launch Playwright {browser_name}: {type(exc).__name__}: {exc}")
    environment = {
        "browser_engine": browser_name,
        "browser_version": instance.version,
        "browser_executable": executable or engine.executable_path,
        "playwright": _package_version("playwright"),
        "streamlit": _package_version("streamlit"),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "os_release": _os_release(),
        "ci": os.environ.get("GITHUB_ACTIONS") == "true",
        "runner_os": os.environ.get("RUNNER_OS"),
        "runner_image": os.environ.get("ImageOS"),
        "runner_image_version": os.environ.get("ImageVersion"),
    }
    out = ARTIFACT_ROOT / browser_name
    out.mkdir(parents=True, exist_ok=True)
    (out / "environment.json").write_text(json.dumps(environment, indent=2), encoding="utf-8")
    yield instance
    instance.close()


def _os_release() -> str | None:
    path = Path("/etc/os-release")
    if not path.exists():
        return None
    fields = dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)
    return fields.get("PRETTY_NAME", "").strip('"') or None


# --------------------------------------------------------------------------- per-test server and diagnostics

class Diagnostics:
    def __init__(self):
        self.console: list[dict] = []
        self.page_errors: list[str] = []
        self.request_failures: list[dict] = []
        self.http_errors: list[dict] = []
        self.steps: list[dict] = []
        self.allowed_console: list[re.Pattern] = []

    def attach(self, page) -> None:
        page.on("console", lambda m: self.console.append(
            {"type": m.type, "text": m.text, "location": m.location}))
        page.on("pageerror", lambda e: self.page_errors.append(str(e)))
        page.on("requestfailed", lambda r: self.request_failures.append(
            {"url": r.url, "method": r.method, "failure": r.failure}))
        page.on("response", lambda r: r.status >= 400 and self.http_errors.append(
            {"url": r.url, "status": r.status}))

    def allow_console(self, pattern: str) -> None:
        self.allowed_console.append(re.compile(pattern))

    def unexpected(self) -> list[str]:
        problems = [f"pageerror: {e}" for e in self.page_errors]
        for message in self.console:
            if message["type"] == "error" and not any(p.search(message["text"]) for p in self.allowed_console):
                problems.append(f"console.error: {message['text']}")
        problems += [f"HTTP {r['status']}: {r['url']}" for r in self.http_errors if r["status"] >= 500]
        return problems

    def as_dict(self) -> dict:
        return {"console": self.console, "page_errors": self.page_errors,
                "request_failures": self.request_failures, "http_errors": self.http_errors,
                "steps": self.steps, "unexpected": self.unexpected()}


def _artifact_dir(request, browser_name: str) -> Path:
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", request.node.name)[:120]
    path = ARTIFACT_ROOT / browser_name / name
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return path


@pytest.fixture
def server(tmp_path):
    instance = StreamlitServer(tmp_path / "app", tmp_path / "streamlit.log")
    yield instance
    instance.stop()


@pytest.fixture
def diagnostics():
    return Diagnostics()


@pytest.fixture
def context(request, browser, browser_name, diagnostics, server):
    out = _artifact_dir(request, browser_name)
    ctx = browser.new_context(accept_downloads=True, viewport={"width": 1440, "height": 1000})
    ctx.set_default_timeout(int(os.environ.get("SYCO_E2E_TIMEOUT_MS", "30000")))
    ctx.tracing.start(screenshots=True, snapshots=True, sources=False)
    ctx.on("page", diagnostics.attach)
    yield ctx

    failed = any(getattr(request.node, "rep_" + w, None) is not None and getattr(request.node, "rep_" + w).failed
                 for w in ("setup", "call"))
    capture = failed or os.environ.get("SYCO_E2E_SCREENSHOTS") == "always"
    if capture:
        prefix = "failure" if failed else "final"
        for index, open_page in enumerate(ctx.pages):
            try:
                open_page.screenshot(path=str(out / f"{prefix}-page-{index}.png"), full_page=True)
            except Exception as exc:  # A closed or crashed page must not hide the original failure.
                (out / f"failure-page-{index}.txt").write_text(f"screenshot failed: {exc}", encoding="utf-8")
    keep_trace = failed or os.environ.get("SYCO_E2E_TRACE") == "always"
    ctx.tracing.stop(path=str(out / "trace.zip") if keep_trace else None)
    ctx.close()
    (out / "diagnostics.json").write_text(json.dumps(diagnostics.as_dict(), indent=2), encoding="utf-8")
    if failed and server.log_path.exists():
        shutil.copy2(server.log_path, out / "streamlit.log")
    problems = diagnostics.unexpected()
    if problems and not failed:
        pytest.fail("Browser diagnostics recorded unexpected errors:\n" + "\n".join(problems[:20]))


@pytest.fixture
def page(context, server):
    server.start()
    browser_page = context.new_page()
    return browser_page
