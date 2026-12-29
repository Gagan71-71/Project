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


def test_include_and_exclude_are_saved_and_counted(page):  # noqa: F811
    app, _ = page
    store, pid = _saved_papers(app, [{"title": f"Paper number {n} about anticoagulation", "doi": f"10.1/{n}"}
                                     for n in (1, 2, 3)])
    ids = [item["id"] for item in store.get_project(pid)["saved_items"]]
    assert any(c.value.startswith("Your decisions: 0 included · 0 excluded · 3 not decided") for c in app.caption)
    app.radio(key=f"focus_decision_{ids[0]}").set_value("Include in my study").run()
    app.button(key=f"save_focus_{ids[0]}").click().run()
    app.radio(key=f"focus_decision_{ids[1]}").set_value("Exclude from my study").run()
    app.text_input(key=f"focus_reason_{ids[1]}").input("No test results").run()
    app.button(key=f"save_focus_{ids[1]}").click().run()
    assert not app.exception
    saved = {item["id"]: item.get("focus") or {} for item in store.get_project(pid)["saved_items"]}
    assert saved[ids[0]] == {"decision": "Include in my study"}
    assert saved[ids[1]] == {"decision": "Exclude from my study", "reason": "No test results"}
    assert any(c.value.startswith("Your decisions: 1 included · 1 excluded · 1 not decided") for c in app.caption)
    # A reason belongs to a decision: undoing the decision drops both.
    app.radio(key=f"focus_decision_{ids[1]}").set_value("Not decided").run()
    app.button(key=f"save_focus_{ids[1]}").click().run()
    assert not {item["id"]: item.get("focus") for item in store.get_project(pid)["saved_items"]}[ids[1]]
    assert not [b for b in app.button if str(b.key).startswith(("saved_review_project", "review_"))]
