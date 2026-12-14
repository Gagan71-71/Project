"""Optional real browser runtime smoke; uses Playwright's managed browser cache."""
import pytest

def test_playwright_chromium_can_launch_and_render_dom():
    playwright = pytest.importorskip('playwright.sync_api')
    with playwright.sync_playwright() as p:
        executable = p.chromium.executable_path
        from pathlib import Path
        if not Path(executable).exists():
            pytest.skip('Playwright-managed Chromium is not installed')
        browser = p.chromium.launch(headless=True, executable_path=str(executable), args=['--disable-dev-shm-usage'])
        try:
            page = browser.new_page()
            page.set_content('<!doctype html><title>validation-smoke</title><main id="x">rendered</main>')
            assert page.title() == 'validation-smoke'
            assert page.locator('#x').inner_text() == 'rendered'
        finally:
            browser.close()
