"""Optional real browser runtime smoke; skips when Playwright/system Chromium is absent."""
from pathlib import Path
import pytest

def test_system_chromium_can_launch_and_render_dom():
    executable = Path('/usr/bin/chromium')
    if not executable.exists():
        pytest.skip('System Chromium binary is not installed')
    playwright = pytest.importorskip('playwright.sync_api')
    with playwright.sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True, executable_path=str(executable), args=['--no-sandbox','--disable-dev-shm-usage'])
        except Exception as exc:
            pytest.skip(f'Chromium cannot launch in this environment: {exc}')
        page = browser.new_page()
        page.set_content('<!doctype html><title>validation-smoke</title><main id="x">rendered</main>')
        assert page.title() == 'validation-smoke'
        assert page.locator('#x').inner_text() == 'rendered'
        browser.close()
