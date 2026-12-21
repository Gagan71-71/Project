"""Saved collections through the real Streamlit app: save, reopen, organise, remove, recover, delete (issue #213)."""
import shutil
from pathlib import Path

import pytest


def _start(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest
    root = Path(__file__).resolve().parents[1]
    shutil.copy2(root / "app.py", tmp_path / "app.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    return lambda: AppTest.from_file(str(tmp_path / "app.py")).run(timeout=30)


def test_save_a_dataset_result_and_reopen_it(tmp_path, monkeypatch):
    start = _start(tmp_path, monkeypatch)
    from sycophancy_search.facets import search as facet_search
    from sycophancy_search.saved_collections import project_collections
    from sycophancy_search.unified_research_item import UnifiedResearchItem
    from sycophancy_search.workspace_store import WorkspaceStore

    def fake(query, per_page):
        return [UnifiedResearchItem.from_native({"title": "Glucose sensor dataset", "dataset_doi": "10.5061/g1",
                                                 "access_status": "metadata_only", "license_status": "licence_unknown",
                                                 "provenance": {"provider": "FakeData"}}, facet="datasets", provider="FakeData")]
    monkeypatch.setattr(facet_search, "FACET_PROVIDERS", {"datasets": {"FakeData": fake}})
    workspace = WorkspaceStore()
    pid = workspace.create_project("Collections test")["id"]

    app = start()
    app.button(key="open_source_tools").click().run(timeout=30)
    app.multiselect(key="facet_choice").set_value(["datasets"])
    app.text_input(key="facet_query").input("glucose sensor")
    app.button(key="facet_search_submit").click().run(timeout=30)
    item = app.session_state["facet_result"]["results"][0]["item"]
    app.checkbox(key="facet_pick_" + item.record_id).check().run(timeout=30)
    app.text_input(key="facet_collection_name").input("Sensors").run(timeout=30)
    app.button(key="facet_collection_submit").click().run(timeout=30)
    assert not app.exception
    assert any("Added 1 record(s)." in s.value for s in app.success)

    store = project_collections(workspace.root, pid)
    (row,) = store.list()
    assert (row["name"], row["record_count"], row["facets"]) == ("Sensors", 1, ["datasets"])

    fresh = start()  # a new session: everything below comes from disk
    fresh.session_state["page"] = "Research Map"; fresh.run(timeout=30)
    assert not fresh.exception
    assert any("Glucose sensor dataset" in e.label for e in fresh.expander)
    cid = row["id"]
    fresh.text_input(key="collection_name_" + cid).set_value("Sensors and pumps")
    fresh.button(key="collection_update_" + cid).click().run(timeout=30)
    assert store.get(cid)["name"] == "Sensors and pumps"
    fresh.button(key=f"collection_remove_{cid}_0").click().run(timeout=30)
    assert store.get(cid)["records"] == []
    assert any("This collection is empty" in i.value for i in fresh.info)
    assert fresh.button(key="collection_delete_" + cid).disabled
    fresh.checkbox(key="collection_delete_confirm_" + cid).check().run(timeout=30)
    fresh.button(key="collection_delete_" + cid).click().run(timeout=30)
    assert not fresh.exception and store.list() == []


def test_damaged_collection_is_shown_and_restored(tmp_path, monkeypatch):
    start = _start(tmp_path, monkeypatch)
    from sycophancy_search.saved_collections import project_collections
    from sycophancy_search.workspace_store import WorkspaceStore
    workspace = WorkspaceStore()
    pid = workspace.create_project("Damage test")["id"]
    store = project_collections(workspace.root, pid)
    cid = store.create("Fragile")["id"]
    store.add_records(cid, [{"record_id": "a", "title": "A"}])
    (store.directory / f"{cid}.json").write_text("{", encoding="utf-8")
    app = start()
    app.session_state["page"] = "Research Map"; app.run(timeout=30)
    assert not app.exception
    assert any("cannot be read" in e.value for e in app.error)
    app.button(key="collection_recover_" + cid).click().run(timeout=30)
    assert not app.exception and store.get(cid)["name"] == "Fragile"
