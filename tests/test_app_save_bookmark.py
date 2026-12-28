"""The Save bookmark next to each paper, and what Plan & Write sees afterwards."""
from __future__ import annotations

from sycophancy_search.saved_collections import project_collections, record_from_paper
from sycophancy_search.ui_panels.evidence_actions import saved_identities, saved_item
from sycophancy_search.workspace_store import WorkspaceStore

from test_app_neurosync_search import _search, page  # noqa: F401  (fixture)


def _bookmarks(app, prefix):
    return [b for b in app.button if str(b.key).startswith("bookmark_" + prefix)]


def _projects(app, *names):
    store = WorkspaceStore()
    projects = [store.create_project(name, "") for name in names]
    app.run()  # the page rebuilds its draft once a project exists, so the question is typed after it
    app.text_area(key="research_question").input("Does warfarin reduce stroke?")
    return projects


def test_saving_a_search_result_makes_it_available_in_plan_and_write(page):  # noqa: F811
    app, _ = page
    _projects(app, "Anticoagulation")
    _search(app)
    first = _bookmarks(app, "results_")[0]
    assert first.label == "Save to Anticoagulation" and not first.disabled
    first.click().run()
    assert not app.exception
    after = _bookmarks(app, "results_")[0]
    assert after.label == "Remove from Anticoagulation" and not after.disabled
    store = WorkspaceStore()
    project = store.get_project(app.session_state["active_project"])
    assert len(project["saved_items"]) == 1
    title = project["saved_items"][0]["title"]

    app.session_state["page"] = "Write"
    app.run()
    assert not app.exception
    assert any(str(b.key).startswith("write_lib_") and b.label == title[:60] for b in app.button)
    app.session_state["page"] = "Research Map"
    app.run()
    assert not app.exception
    assert any(title in o for s in app.selectbox if s.label == "Start a map from a saved paper" for o in s.options)


def test_clicking_saved_again_removes_the_paper(page):  # noqa: F811
    app, _ = page
    _projects(app, "Anticoagulation")
    _search(app)
    _bookmarks(app, "results_")[0].click().run()
    _bookmarks(app, "results_")[0].click().run()
    assert not app.exception
    assert _bookmarks(app, "results_")[0].label == "Save to Anticoagulation"
    project = WorkspaceStore().get_project(app.session_state["active_project"])
    assert project["saved_items"] == []


def test_save_asks_which_project_and_opens_its_saved_papers(page):  # noqa: F811
    app, _ = page
    store = WorkspaceStore()
    first, second = _projects(app, "First", "Second")
    _search(app)
    next(b for b in _bookmarks(app, "results_") if b.label == "Save to Second").click().run()
    assert not app.exception
    assert store.get_project(first["id"])["saved_items"] == []
    assert len(store.get_project(second["id"])["saved_items"]) == 1
    next(b for b in app.button if b.label == "Open in Second").click().run()
    assert not app.exception
    assert app.session_state["page"] == "Saved Papers" and app.session_state["active_project"] == second["id"]


def test_plan_and_write_does_not_show_collection_records(page):  # noqa: F811
    app, _ = page
    store = WorkspaceStore()
    project = store.create_project("Collections", "")
    collections = project_collections(store.root, project["id"])
    created = collections.create("Reading list")
    collections.add_records(created["id"], [record_from_paper(
        {"title": "A collected paper", "doi": "10.5/collected", "authors": "Ada Lovelace", "year": 2024})])
    app.session_state["active_project"] = project["id"]
    app.session_state["page"] = "Research Map"
    app.run()
    assert not app.exception
    assert not _bookmarks(app, "collection_")
    assert not [e for e in app.expander if "A collected paper" in e.label]


def test_facet_record_fields_become_saved_paper_fields():
    item = saved_item({"title": "T", "identifiers": {"doi": "10.1/t"}, "source_url": "https://example.org/t",
                       "summary": "S", "people": [{"name": "Ada"}, {"name": "Grace"}],
                       "dates": {"published": "2023-04-01"}, "full_text": "not stored"})
    assert item == {"title": "T", "doi": "10.1/t", "url": "https://example.org/t", "abstract": "S",
                    "authors": "Ada; Grace", "year": "2023"}
    assert saved_identities({"saved_items": [item]}) == {"10.1/t"}
