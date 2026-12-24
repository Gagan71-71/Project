"""The Back button returns to the earlier page without dropping what was entered there."""
from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from sycophancy_search import back_navigation as nav

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def _app(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    monkeypatch.setenv("DISABLE_RERANKER", "1")
    return AppTest.from_file(APP, default_timeout=60).run()


def _go(at, page):
    at.session_state["page"] = page
    return at.run()


def _back(at):
    return at.button(key="nav_back")


def test_back_is_disabled_until_there_is_somewhere_to_return_to(tmp_path, monkeypatch):
    at = _app(tmp_path, monkeypatch)
    assert _back(at).disabled
    _go(at, "Access & Evidence")
    assert not _back(at).disabled


def test_back_retraces_pages_and_keeps_typed_text(tmp_path, monkeypatch):
    at = _app(tmp_path, monkeypatch)
    _go(at, "Access & Evidence")
    at.text_input(key="access_title").input("My paper").run()
    _go(at, "Evidence Lab")
    at.text_area(key="research_claim").input("A claim").run()
    _go(at, "Scientific Assurance")

    _back(at).click().run()
    assert at.session_state["page"] == "Evidence Lab"
    assert at.text_area(key="research_claim").value == "A claim"
    _back(at).click().run()
    assert at.session_state["page"] == "Access & Evidence"
    assert at.text_input(key="access_title").value == "My paper"
    _back(at).click().run()
    assert at.session_state["page"] == "New Research"
    assert _back(at).disabled
    assert not at.exception


def test_back_restores_the_papers_that_were_on_the_page():
    first = {"step": "Access & Evidence", "papers": [{"title": "One"}]}
    state = {"page": "Access & Evidence", "workflow_focus": first}
    nav.record(state)
    state.update(page="Evidence Lab", workflow_focus={"step": "Evidence Lab", "papers": [{"title": "One"}]})
    nav.record(state)

    nav.go_back(state, ["Access & Evidence", "Evidence Lab"])

    assert state["page"] == "Access & Evidence"
    assert state["workflow_focus"] == first
    nav.record(state)
    assert state["nav_history"] == []  # going back is not a new visit


def test_back_skips_a_page_the_user_may_no_longer_open():
    state = {"page": "New Research"}
    for page in ("New Research", "Access Admin", "Saved Papers"):
        state["page"] = page
        nav.record(state)

    nav.go_back(state, ["New Research", "Saved Papers"])

    assert state["page"] == "New Research"


def test_prefilled_fields_keep_edits_on_another_page(tmp_path, monkeypatch):
    at = _app(tmp_path, monkeypatch)
    _go(at, "Scientific Assurance")
    at.text_input(key="assurance_split_salt").input("my-salt").run()
    _go(at, "Access & Evidence")
    at.checkbox(key="hierarchical_ocr").uncheck().run()
    _go(at, "Evidence Lab")

    _back(at).click().run()
    assert at.checkbox(key="hierarchical_ocr").value is False
    _back(at).click().run()
    assert at.text_input(key="assurance_split_salt").value == "my-salt"
    assert not at.exception and not [w for w in at.warning if "default value" in w.value]


def test_unsubmitted_protocol_is_kept_and_can_then_be_saved(tmp_path, monkeypatch):
    at = _app(tmp_path, monkeypatch)
    _go(at, "Systematic Review")
    at.text_area(key="sr_protocol_question").input("Does X change Y?").run()
    at.text_area(key="sr_protocol_extraction").input("Two reviewers").run()
    _go(at, "Access & Evidence")

    _back(at).click().run()
    assert at.text_area(key="sr_protocol_question").value == "Does X change Y?"
    assert at.text_area(key="sr_protocol_extraction").value == "Two reviewers"
    at.button(key="sr_protocol_save").click().run()
    assert not at.exception
    assert "extraction_plan" not in " ".join(w.value for w in at.warning)


def test_prefilled_follows_a_new_starting_value_but_not_a_mere_revisit():
    state = {}
    nav.prefilled(state, "k", "first")
    state["k"] = "typed"
    nav.prefilled(state, "k", "first")
    assert state["k"] == "typed"
    nav.prefilled(state, "k", "second")
    assert state["k"] == "second"


def test_another_owner_in_the_same_tab_sees_nothing_kept():
    state = {}
    nav.claim(state, "alice")
    state.update(research_claim="private", nav_uploads={"a": 1}, page="New Research")
    nav.claim(state, "alice")
    assert state["research_claim"] == "private"
    nav.claim(state, "bob")
    assert "research_claim" not in state and "nav_uploads" not in state


def _upload_page():
    import streamlit as st

    from sycophancy_search import back_navigation as nav

    # AppTest cannot drive a file box, so the box reports what the test puts in "box".
    def box(label, *args, on_change=None, key=None, **kwargs):
        if st.session_state.pop("added", False):  # the user just put a file in the box
            st.session_state[key] = st.session_state["box"]
            on_change()
        return st.session_state.get("box")

    st.file_uploader = box
    held = nav.uploader(st, "PDF", key="pdf")
    st.write(held.name if held else "nothing")


def test_an_uploaded_file_is_still_there_after_the_box_empties(monkeypatch):
    import io

    import streamlit as st

    monkeypatch.setattr(st, "file_uploader", st.file_uploader)  # restored after the test
    paper = io.BytesIO(b"%PDF")
    paper.name = "paper.pdf"
    at = AppTest.from_function(_upload_page)
    at.session_state["box"] = paper
    at.session_state["added"] = True
    at.run()
    at.session_state["box"] = None  # the box is empty after another page
    at.run()
    assert at.markdown[0].value == "paper.pdf"
    at.button(key="nav_drop_pdf").click().run()
    assert at.markdown[0].value == "nothing"


def test_saved_paper_corrections_are_among_the_kept_values():
    state = {"fix_title_1": "New title", "note_1": "checked", "resolve_1": True}
    nav.keep_widget_values(state)
    assert nav._is_kept("fix_title_1", state) and nav._is_kept("note_1", state)
    assert not nav._is_kept("resolve_1", state)  # a button must never be re-assigned
