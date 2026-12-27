"""Real-browser checks that nothing of the previous view shows under the next one."""
import pytest

pytest.importorskip("playwright.sync_api")
from e2e_support import chat_input, go, open_app, wait_idle  # noqa: E402
from sycophancy_search.workspace_store import WorkspaceStore  # noqa: E402

# On every DOM change: once something only the new view has is drawn, count the main-area
# elements still stale from the previous run that are on screen with it.
WATCH = """(marker) => {
  window.__watch?.disconnect();
  window.__leftovers = [];
  window.__watch = new MutationObserver(() => {
    const main = document.querySelector('[data-testid="stMain"]');
    if (!main) return;
    const shown = e => e.offsetParent && e.getBoundingClientRect().height > 0 && e.innerText.trim();
    const fresh = [...main.querySelectorAll('h1, [data-testid="stElementContainer"], [data-testid="stChatMessage"]')]
      .some(e => shown(e) && !e.closest('[data-stale="true"]') && e.innerText.includes(marker));
    if (!fresh) return;
    const stale = [...main.querySelectorAll('[data-testid="stElementContainer"][data-stale="true"]')]
      .filter(e => shown(e) && !e.closest('.st-key-nav_back'));  // Back stays put
    if (stale.length) window.__leftovers.push(stale[0].innerText.slice(0, 80));
  });
  window.__watch.observe(document.body, {subtree: true, childList: true, attributes: true});
}"""


def leftovers(page, action, marker):
    page.evaluate(WATCH, marker)
    action()
    wait_idle(page)
    return page.evaluate("window.__leftovers")


# Tag what the view shows now. A view drawn over the old one reuses these elements, so any
# tag left afterwards is a piece of the old view that stayed up while the new one loaded.
TAG = """() => document.querySelectorAll('[data-testid="stMain"] [data-testid="stElementContainer"]').forEach(e => {
  if (e.innerText.trim() && !e.closest('.st-key-nav_back')) e.dataset.oldView = '1';
})"""


def reused(page, action):
    page.evaluate(TAG)
    assert page.locator("[data-old-view]").count()
    action()
    wait_idle(page)
    return page.locator("[data-old-view]").all_inner_texts()


def test_no_previous_page_under_the_next(server, page):
    open_app(page, server.base_url)
    for section, heading in (("Settings", "Settings"), ("Plan & Write", "Plan & Write"), ("Projects", "Projects"),
                             ("New Research", "New Research")):
        button = page.locator(f'.st-key-nav_{section.replace(" ", "-").replace("&", "-")} button').first
        assert leftovers(page, button.click, heading) == [], section
    back = page.locator(".st-key-nav_back button")
    assert leftovers(page, back.click, "Projects") == []


def test_no_previous_chat_under_the_next_and_composer_stays_at_the_bottom(server, page):
    store = WorkspaceStore(server.workspace)
    ids = {}
    for name in ("First", "Second"):
        ids[name] = store.create_chat(f"{name} chat")["id"]
        store.add_message(ids[name], "user", f"{name} message")
    open_app(page, server.base_url)
    for name in ("First", "Second", "First"):
        button = page.locator(f".st-key-recent_chat_{ids[name]} button")
        assert leftovers(page, button.click, f"{name} message") == [], name
    assert page.get_by_test_id("stBottom").get_by_placeholder(
        "Ask about this project or add a research note").count() == 1
    assert chat_input(page).count() == 1


def test_switching_write_views_leaves_nothing_behind(server, page):
    WorkspaceStore(server.workspace).create_project("Alpha")
    open_app(page, server.base_url)
    go(page, "Research Map")
    switch = page.get_by_test_id("stButtonGroup")
    for view, marker in (("Write", "Plan and write with your saved evidence"),
                         ("Research Map", "Topics, questions and linked papers")):
        assert leftovers(page, switch.get_by_text(view, exact=True).first.click, marker) == [], view


def test_switching_project_on_the_same_page_leaves_nothing_behind(server, page):
    store = WorkspaceStore(server.workspace)
    ids = {}
    for name in ("Alpha", "Beta"):
        ids[name] = store.create_project(name)["id"]
        store.save_item(ids[name], {"title": f"{name} paper", "url": f"https://example.org/{name}"})
    open_app(page, server.base_url)
    toggle = {name: page.locator(f".st-key-project_toggle_{ids[name]} button") for name in ids}
    toggle["Alpha"].click()
    wait_idle(page)
    page.locator(f".st-key-project_saved_open_{ids['Alpha']} button").click()
    wait_idle(page)
    # On Saved Papers, picking another project in the sidebar is what changes the view.
    for name in ("Beta", "Alpha"):
        assert reused(page, toggle[name].click) == [], name
        page.get_by_text(f"{name} paper").first.wait_for()
    go(page, "Plan & Write")
    dropdown = page.get_by_test_id("stSelectbox").filter(has_text="Choose project")
    for name in ("Beta", "Alpha"):
        dropdown.click()
        option = page.get_by_role("option", name=name, exact=True)
        assert reused(page, option.click) == [], name
