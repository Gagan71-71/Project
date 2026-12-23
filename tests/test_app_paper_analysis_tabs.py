"""Each search result offers its analyses; a saved project can be sent to systematic review."""
from __future__ import annotations

from sycophancy_search.workspace_store import WorkspaceStore

from test_app_neurosync_search import _search, page  # noqa: F401  (fixture)


def test_search_result_has_analysis_tabs_and_no_iasr_form(page):  # noqa: F811
    app, calls = page
    _search(app)
    assert [t.label for t in app.tabs][-5:] == ["NeuroSync", "Evidence", "Datasets", "Quality", "Systematic review"]
    assert not any(e.label.startswith("IASR") for e in app.expander)  # the chat handles interpretations
    next(b for b in app.button if b.label == "Run NeuroSync on this paper").click().run()
    assert not app.exception
    assert len(calls) == 1  # this paper only; the search itself does not call NeuroSync
    assert any("SUPPORTED" in str(m.value) for m in app.markdown)


def test_paper_can_be_sent_to_systematic_review(page):  # noqa: F811
    app, _ = page
    _search(app)
    next(b for b in app.button if str(b.key).startswith("pa_Systematic Review_")).click().run()
    assert not app.exception
    assert app.session_state["page"] == "Systematic Review"
    assert len(app.session_state["workflow_focus"]["papers"]) == 1


def test_whole_project_goes_to_systematic_review(page):  # noqa: F811
    app, _ = page
    store = WorkspaceStore()
    project = store.create_project("Review project", "")
    for n in (1, 2):
        store.save_item(project["id"], {"title": f"Paper number {n} about anticoagulation", "doi": f"10.1/{n}"})
    app.session_state["page"] = "Saved Papers"
    app.session_state["active_project"] = project["id"]
    app.run()
    app.button(key="saved_review_project").click().run()
    assert not app.exception
    assert app.session_state["page"] == "Systematic Review"
    assert len(app.session_state["workflow_focus"]["papers"]) == 2
    app.session_state["page"] = "Projects"
    app.run()
    app.button(key="review_" + project["id"]).click().run()
    assert not app.exception and app.session_state["page"] == "Systematic Review"
