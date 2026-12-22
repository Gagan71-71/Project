"""Real-browser acceptance tests for draft autosave (runs in the shared E2E harness)."""
import time

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
from sycophancy_search.workspace_store import WorkspaceStore  # noqa: E402
from sycophancy_search.research_sessions import create_session  # noqa: E402

QUESTION = "How does targeted human review change automated valuation error?"


def store_of(server):
    return WorkspaceStore(server.workspace)


def open_page(context, server):
    page = context.new_page()
    page.goto(server.base_url)
    page.get_by_role("button", name="New Chat", exact=True).wait_for()
    return page


def question(page):
    return page.get_by_role("textbox", name="Research question")


def composer(page, placeholder="Ask about this project or add a research note"):
    return page.get_by_placeholder(placeholder)


def saved(page, text="Saved just now"):
    """The indicator lives in the component's frame; wait until one of them shows ``text``."""
    deadline = time.time() + 15
    while time.time() < deadline:
        for frame in page.frames:
            try:
                if "draft_autosave" in frame.url and text in frame.inner_text("#status"):
                    return
            except sync_api.Error:
                pass
        page.wait_for_timeout(100)
    raise AssertionError(f"indicator never showed {text!r}")


def expect_value(locator, value):
    sync_api.expect(locator).to_have_value(value, timeout=15000)


def nav(page, name):
    page.locator('[data-testid="stSidebar"]').get_by_role("button", name=name, exact=True).click()


def type_without_blur(page, locator, text):
    locator.click()
    locator.press_sequentially(text, delay=5)
    saved(page)


def test_question_survives_refresh_reopen_and_restart_without_blur(server, context, browser):
    server.start()
    page = open_page(context, server)
    type_without_blur(page, question(page), QUESTION)
    page.reload()
    expect_value(question(page), QUESTION)
    saved(page, "Saved at")

    # A brand-new browser context has no cookies or local storage, like a reopened browser.
    reopened = browser.new_context()
    try:
        expect_value(question(open_page(reopened, server)), QUESTION)
    finally:
        reopened.close()

    page.close()  # an open page would log reconnect errors while the server is down
    server.restart()  # a new Streamlit process on a new port
    expect_value(question(open_page(context, server)), QUESTION)


def test_navigation_and_newest_edit(server, context):
    server.start()
    page = open_page(context, server)
    type_without_blur(page, question(page), QUESTION)
    nav(page, "Settings")
    page.get_by_text("Workspace configuration").wait_for()
    nav(page, "New Research")
    expect_value(question(page), QUESTION)
    type_without_blur(page, question(page), " Newest.")
    page.reload()
    expect_value(question(page), QUESTION + " Newest.")


def test_projects_are_isolated_and_reload_returns_to_the_same_one(server, context):
    first = store_of(server).create_project("Alpha")["id"]
    second = store_of(server).create_project("Beta")["id"]
    server.start()
    page = open_page(context, server)

    def open_project(name):
        page.locator('[data-testid="stSidebar"]').get_by_role("button", name=name, exact=True).click()
        page.wait_for_timeout(2000)

    open_project("Alpha")
    type_without_blur(page, question(page), "alpha draft")
    open_project("Beta")
    expect_value(question(page), "")
    type_without_blur(page, question(page), "beta draft")
    page.reload()
    expect_value(question(page), "beta draft")
    open_project("Alpha")
    expect_value(question(page), "alpha draft")
    assert first != second


def test_chats_are_isolated_and_sending_does_not_duplicate_or_lose(server, context):
    one = store_of(server).create_chat("Same title")["id"]
    two = store_of(server).create_chat("Same title")["id"]
    server.start()
    page = open_page(context, server)

    def open_chat(chat_id):
        nonlocal page
        sessions = server.workspace / ".research_sessions" / "local"
        sessions.mkdir(parents=True, exist_ok=True)
        (sessions / "location.json").write_text(
            '{"schema_version":1,"active_chat":"%s"}' % chat_id)
        # Navigating away mid-load makes WebKit log aborted module imports as errors.
        page.close()
        page = open_page(context, server)
        question(page).wait_for()
        nav(page, "Recent")
        composer(page).wait_for()

    open_chat(one)
    type_without_blur(page, composer(page), "unsent in chat one")
    open_chat(two)
    expect_value(composer(page), "")
    type_without_blur(page, composer(page), "unsent in chat two")
    open_chat(one)
    expect_value(composer(page), "unsent in chat one")
    composer(page).press("Enter")
    page.get_by_text("This chat is not linked to a project").wait_for()
    page.wait_for_timeout(2500)
    open_chat(one)
    page.wait_for_timeout(2000)
    expect_value(composer(page), "")
    messages = [m["content"] for m in store_of(server).get_chat(one)["messages"] if m["role"] == "user"]
    assert messages == ["unsent in chat one"]
    open_chat(two)
    expect_value(composer(page), "unsent in chat two")


def test_writing_editor_survives_refresh(server, context):
    store_of(server).create_project("Paper")
    server.start()
    page = open_page(context, server)
    nav(page, "Plan & Write")
    page.get_by_role("radio", name="Manuscript").or_(page.get_by_role("button", name="Manuscript")).first.click()
    editor = page.locator("textarea[aria-label^='Draft:']")
    type_without_blur(page, editor, "First paragraph of the manuscript.")
    page.reload()
    page.locator('[data-testid="stSidebar"]').get_by_role("button", name="Writing: First paragraph").click()
    expect_value(editor, "First paragraph of the manuscript.")


def test_reopened_session_does_not_overwrite_the_unfinished_question(server, context):
    session = create_session(store_of(server), "local", None, "An earlier submitted question", {})
    server.start()
    page = open_page(context, server)
    type_without_blur(page, question(page), "my unfinished new question")
    page.get_by_role("button", name="An earlier submitted question").click()
    expect_value(question(page), "An earlier submitted question")
    type_without_blur(page, question(page), " edited")
    nav(page, "New Research")
    expect_value(question(page), "my unfinished new question")
    page.get_by_role("button", name="Research: An earlier submitted question edited").click()
    expect_value(question(page), "An earlier submitted question edited")
    assert session["id"]


def test_text_typed_before_autosave_loads_is_still_saved(server, context):
    server.start()
    held = []
    context.route("**/component/**", lambda route: held.append(route))  # delay the component
    page = open_page(context, server)
    question(page).click()
    question(page).press_sequentially("typed before the component loaded")
    deadline = time.time() + 30  # a slow runner may request the component after the box appears
    while not held and time.time() < deadline:
        page.wait_for_timeout(100)
    assert held, "the component request was not intercepted"
    for route in held:
        route.continue_()
    context.unroute("**/component/**")
    saved(page)
    page.reload()
    expect_value(question(page), "typed before the component loaded")


def test_failed_save_is_reported_and_recovers(server, context):
    server.start()
    page = open_page(context, server)
    question(page).wait_for()
    # A directory where the draft file belongs makes the real atomic write fail.
    blocker = server.workspace / ".research_sessions" / "local" / "draft-unassigned.json"
    blocker.mkdir(parents=True)
    question(page).press_sequentially("written while storage is broken")
    saved(page, "Unable to save")
    blocker.rmdir()
    saved(page)
    page.reload()
    expect_value(question(page), "written while storage is broken")


def test_facet_and_assistant_inputs_survive_refresh(server, context):
    store_of(server).create_project("Paper")
    server.start()
    page = open_page(context, server)
    page.get_by_role("button", name="source", exact=False).first.wait_for()
    nav(page, "Plan & Write")
    page.get_by_role("radio", name="Manuscript").or_(page.get_by_role("button", name="Manuscript")).first.click()
    box = composer(page, "Ask about your papers…")
    type_without_blur(page, box, "half a question for the assistant")
    page.reload()
    page.locator('[data-testid="stSidebar"]').get_by_role("button", name="Assistant: half a question").click()
    expect_value(box, "half a question for the assistant")
