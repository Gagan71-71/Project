"""The Research graph: versions, delete, coverage, arranging, source labels and the screen itself."""
import shutil
from pathlib import Path

import pytest

from sycophancy_search.research_map import planner, source_search, versions
from sycophancy_search.research_map.service import ResearchMapService
from sycophancy_search.research_map.store import ResearchMapStore


@pytest.fixture
def made(tmp_path):
    store = ResearchMapStore(tmp_path)
    service = ResearchMapService(store)
    m = service.create_from_saved_paper({"title": "Seed", "doi": "10.1/seed"})
    return store, service, m


def test_delete_removes_the_branch_and_a_version_restores_it(made):
    store, service, m = made
    topic = versions.change(service, m.id, "add", service.add_direction, m.id, m.root_node_id, "Detection")
    service.add_direction(m.id, topic.id, "Compression")
    versions.save_version(service, m.id, "two boxes")
    assert versions.change(service, m.id, "delete", service.delete_branch, m.id, topic.id) == 2
    assert list(store.get(m.id).nodes) == [m.root_node_id]
    number = next(v["number"] for v in versions.list_versions(service, m.id) if v["label"] == "two boxes")
    versions.restore_version(service, m.id, number)
    assert len(store.get(m.id).nodes) == 3 and store.get(m.id).validate()
    assert [row["id"] for row in store.list_maps()] == [m.id]  # versions are not listed as maps
    with pytest.raises(ValueError):
        service.delete_branch(m.id, m.root_node_id)


def test_insert_above_puts_a_parent_between(made):
    store, service, m = made
    child = service.add_direction(m.id, m.root_node_id, "Compression")
    parent = service.insert_above(m.id, child.id, "Detection")
    loaded = store.get(m.id)
    assert [n.id for n in planner.children(loaded, m.root_node_id)] == [parent.id]
    assert [n.id for n in planner.children(loaded, parent.id)] == [child.id]


def test_coverage_is_the_stated_checklist(made):
    store, service, m = made
    topic = service.add_direction(m.id, m.root_node_id, "Detection")
    assert planner.coverage(store.get(m.id))[0]["percent"] == 0
    service.attach_saved_paper(m.id, topic.id, {"title": "A"})
    service.add_direction(m.id, topic.id, "Compression")
    service.update_node(m.id, topic.id, status="completed")
    row = planner.coverage(store.get(m.id))[0]
    assert row["percent"] == 75 and row["missing"] == ["a second source"]


def test_arranging_moves_only_chosen_topics_in_section_order(made):
    store, service, m = made
    results = service.add_direction(m.id, m.root_node_id, "Detection results")
    intro = service.add_direction(m.id, m.root_node_id, "Background")
    other = service.add_direction(m.id, m.root_node_id, "Unsorted")
    order = ["Introduction", "Results"]
    planner.apply_arrangement(service, m.id, "Journal article", order,
                              {results.id: "Results", intro.id: "Introduction", other.id: planner.LEAVE})
    loaded = store.get(m.id)
    assert [n.title for n in planner.children(loaded, m.root_node_id)] == ["Introduction", "Results", "Unsorted"]
    assert {t.id for t in planner.main_topics(loaded)} == {results.id, intro.id, other.id}
    planner.apply_arrangement(service, m.id, "Journal article", order, {results.id: "Introduction"})
    assert "Results" not in [n.title for n in store.get(m.id).nodes.values()]


def test_source_labels_never_treat_silence_as_permission(monkeypatch):
    monkeypatch.setattr(source_search.link_validation, "verify_doi",
                        lambda doi, title="": {"doi_status": "verified", "crossref_title": "Found"})
    monkeypatch.setattr(source_search.licence_lookup, "enrich", lambda papers, cache: papers)
    row = source_search.search("https://doi.org/10.1234/abc")["results"][0]
    assert (row["doi_check"], row["licence_label"], row["open_licence"]) == ("DOI confirmed", "Licence unknown", False)
    assert source_search.doi_in("https://arxiv.org/abs/2511.12052v2") == "10.48550/arXiv.2511.12052"
    assert source_search.search("https://example.org/page")["results"] == []


def test_the_screen_adds_a_topic_and_lists_two_maps_of_one_paper(tmp_path, monkeypatch):
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    from sycophancy_search.workspace_store import WorkspaceStore
    shutil.copy2(Path(__file__).resolve().parents[1] / "app.py", tmp_path / "app.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    project = WorkspaceStore().create_project("Graph")
    WorkspaceStore().save_item(project["id"], {"title": "Seed paper", "doi": "10.1/seed"})
    app = AppTest.from_file(str(tmp_path / "app.py"))
    app.session_state["page"] = "Research Map"
    app.session_state["active_project"] = project["id"]
    app.run(timeout=30)
    create = "create_research_map_" + project["id"]
    app.button(key=create).click().run(timeout=30)
    assert any("Research map created and saved." in s.value for s in app.success)
    app.button(key=create).click().run(timeout=30)
    assert any("already have a map" in w.value for w in app.warning)
    app.button(key="rg_create_another").click().run(timeout=30)
    assert not app.exception
    store = ResearchMapStore(tmp_path / "data" / "workspace" / "research_maps" / project["id"])
    maps = store.list_maps()
    chooser = app.selectbox(key="research_map_open_" + project["id"])
    assert len(maps) == 2 and len(chooser.options) == 2
    newest = max(maps, key=lambda row: store.get(row["id"]).created_at)["id"]
    assert chooser.value == newest
    app.radio(key="rg_what_0").set_value("A topic or question").run(timeout=30)
    app.text_input(key="rg_topic_name_0").input("How are they detected?").run(timeout=30)
    app.button(key="rg_add_topic").click().run(timeout=30)
    assert not app.exception
    titles = [n.title for n in store.get(newest).nodes.values()]
    assert titles == ["Seed paper", "How are they detected?"]
    app.button(key="rg_coverage").click().run(timeout=30)
    assert not app.exception


def test_the_screen_searches_edits_moves_deletes_suggests_and_arranges(tmp_path, monkeypatch):
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    from sycophancy_search.facets import search as facet_search
    from sycophancy_search.unified_research_item import UnifiedResearchItem
    from sycophancy_search.workspace_store import WorkspaceStore
    found = UnifiedResearchItem.from_native({"title": "Image dataset", "doi": "10.1000/data"}, facet="datasets")
    monkeypatch.setattr(facet_search, "FACET_PROVIDERS", {"datasets": {"Fake": lambda q, n: [found]}})
    monkeypatch.setattr(source_search.link_validation, "verify_doi", lambda doi, title="": {"doi_status": "verified"})
    monkeypatch.setattr(source_search.licence_lookup, "enrich", lambda papers, cache: papers)
    shutil.copy2(Path(__file__).resolve().parents[1] / "app.py", tmp_path / "app.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    workspace = WorkspaceStore()
    pid = workspace.create_project("Graph")["id"]
    workspace.add_search(pid, "q", {"papers": []}, pri={"recommendations": [{"title": "Unfamiliar tools"}]})
    store = ResearchMapStore(tmp_path / "data" / "workspace" / "research_maps" / pid)
    service = ResearchMapService(store)
    m = service.create_from_saved_paper({"title": "Seed"})
    hidden = service.add_direction(m.id, m.root_node_id, "Hiding")
    detect = service.add_direction(m.id, m.root_node_id, "Detection results")

    app = AppTest.from_file(str(tmp_path / "app.py"))
    app.session_state["page"] = "Research Map"
    app.session_state["active_project"] = pid
    app.run(timeout=30)

    def press(key):
        app.button(key=key).click().run(timeout=30)
        assert not app.exception

    def select(node_id):
        app.selectbox(key="rg_selected_" + m.id).set_value(node_id).run(timeout=30)

    select(detect.id)
    app.radio(key="rg_what_0").set_value("A paper or source").run(timeout=30)
    app.text_input(key="rg_query_0").input("images").run(timeout=30)
    press("rg_search")
    app.radio(key="rg_result_0").set_value(0).run(timeout=30)
    press("rg_add_found")
    loaded = store.get(m.id)
    assert [n.title for n in planner.children(loaded, detect.id)] == ["Image dataset"]
    assert planner.children(loaded, detect.id)[0].paper["doi_check"] == "DOI confirmed"

    select(hidden.id)
    app.text_input(key="rg_edit_name_" + hidden.id).input("Hiding methods").run(timeout=30)
    press("rg_save")
    app.selectbox(key="rg_move_to_" + hidden.id).set_value(detect.id).run(timeout=30)
    press("rg_move")
    assert store.get(m.id).nodes[hidden.id] in planner.children(store.get(m.id), detect.id)
    select(hidden.id)
    assert app.button(key="rg_delete").disabled
    app.checkbox(key="rg_sure_" + hidden.id).check().run(timeout=30)
    press("rg_delete")
    assert hidden.id not in store.get(m.id).nodes

    press("rg_suggest_0")
    assert "Unfamiliar tools" in [n.title for n in store.get(m.id).nodes.values()]
    press("rg_preview")
    press("rg_accept")
    assert "Results / evidence" in [n.title for n in store.get(m.id).nodes.values()]
    assert versions.list_versions(service, m.id)
