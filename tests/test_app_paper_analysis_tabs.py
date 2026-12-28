"""The question check lives under a saved paper's Causal analysis tab; search results only list and save."""
from __future__ import annotations

from sycophancy_search.workspace_store import WorkspaceStore

from test_app_neurosync_search import _search, page  # noqa: F401  (fixture)


def _saved_papers(app, papers):
    store = WorkspaceStore()
    project = store.create_project("Review project", "")
    for paper in papers:
        store.save_item(project["id"], paper)
    app.session_state["page"] = "Saved Papers"
    app.session_state["active_project"] = project["id"]
    app.run()
    assert not app.exception
    return store, project["id"]


def test_search_results_have_no_analysis_tabs_menus_or_selection(page):  # noqa: F811
    app, _ = page
    _search(app)
    assert not {"NeuroSync", "Evidence", "Datasets"} & {t.label for t in app.tabs}
    assert not [b for b in app.button if str(b.key).startswith(("pa_", "ev_", "bulk_results"))]
    assert not [c for c in app.checkbox if str(c.key).startswith("sel_results_")]
    assert not any("Select papers to run a step" in m.value for m in app.markdown)
    assert not any(e.label.startswith("IASR") for e in app.expander)  # the chat handles interpretations


def test_saved_paper_answers_a_question_and_keeps_the_answer(page):  # noqa: F811
    app, calls = page
    store, pid = _saved_papers(app, [{"title": "Warfarin paper", "doi": "10.1/a", "abstract": "Warfarin reduced stroke."}])
    item = store.get_project(pid)["saved_items"][0]
    assert calls == []
    app.text_input(key=f"pa_question_{item['id']}").input("Does warfarin reduce stroke?").run()
    app.button(key=f"pa_run_{item['id']}").click().run()
    assert not app.exception
    assert calls == ["Does warfarin reduce stroke?"]
    assert any("SUPPORTED" in str(m.value) for m in app.markdown)
    assert any(c.value == "Read: the abstract only." for c in app.caption)
    saved = store.get_project(pid)["saved_items"][0]
    assert saved["question_check"]["summary"]["verdict"] == "SUPPORTED"
    assert saved["history"][-1]["kind"] == "NeuroSync"


def test_whole_project_goes_to_systematic_review(page):  # noqa: F811
    app, _ = page
    store, pid = _saved_papers(app, [{"title": f"Paper number {n} about anticoagulation", "doi": f"10.1/{n}"}
                                     for n in (1, 2)])
    app.button(key="saved_review_project").click().run()
    assert not app.exception
    assert app.session_state["page"] == "Systematic Review"
    assert len(app.session_state["workflow_focus"]["papers"]) == 2
    app.session_state["page"] = "Projects"
    app.run()
    app.button(key="review_" + pid).click().run()
    assert not app.exception and app.session_state["page"] == "Systematic Review"
