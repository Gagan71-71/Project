import json
import shutil
from pathlib import Path

import pytest

from sycophancy_search.facets.saved_map import import_items_to_map, result_row
from sycophancy_search.research_map.service import ResearchMapService
from sycophancy_search.research_map.store import ResearchMapStore
from sycophancy_search.unified_research_item import UnifiedResearchItem


def item(title, facet="datasets", **kw):
    native = {"title": title, "record_type": "dataset_search_result", "provider": "DataCite",
              "access_status": "lawful_open_full_text", "license_status": "licence_declared_by_source",
              "extension": {"kind": "dataset", "version": "2"}}
    native.update(kw)
    return UnifiedResearchItem.from_native(native, facet=facet, provider=native["provider"])


def test_import_creates_map_then_attaches_and_skips_duplicates(tmp_path):
    store = ResearchMapStore(tmp_path / "maps")
    service = ResearchMapService(store)
    a, b = item("Glucose data", doi="10.1000/a"), item("Patent X", facet="patents_ip", patent_number="US1")
    first = import_items_to_map(service, store, [a, b])
    assert first["added"] == 2 and first["skipped"] == 0
    m = store.get(first["map_id"])
    assert len(m.nodes) == 2 and len(m.edges) == 1
    payloads = [n.paper for n in m.nodes.values()]
    assert {p["facet"] for p in payloads} == {"datasets", "patents_ip"}
    ds = next(p for p in payloads if p["facet"] == "datasets")
    assert ds["access_status"] == "lawful_open_full_text" and ds["extension"]["version"] == "2"
    again = import_items_to_map(service, store, [b, item("New one", doi="10.1000/c")], map_id=first["map_id"])
    assert [x["status"] for x in again["items"]] == ["skipped_already_on_map", "added"]
    assert len(store.get(first["map_id"]).nodes) == 3


def test_import_requires_an_explicit_selection(tmp_path):
    store = ResearchMapStore(tmp_path / "maps")
    with pytest.raises(ValueError, match="Select at least one"):
        import_items_to_map(ResearchMapService(store), store, [])
    assert store.list_maps() == []


def test_result_row_shows_unknowns_not_inventions():
    row = result_row({"item": item("No ids"), "relevance": {"relevance": 0.0}, "rank": 1, "why_retrieved": "w"})
    assert row["identifiers"] == "none from source" and row["verification"] == "unverified"


def test_app_page_searches_reports_status_and_imports_only_ticked_results(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest
    from sycophancy_search.facets import search as facet_search
    from sycophancy_search.providers import MissingProviderCredential

    def blocked(q, n):
        raise MissingProviderCredential("PATENTSVIEW_API_KEY is not configured; this provider requires a key.")

    fake = {"datasets": {"FakeDataCite": lambda q, n: [item("Glucose sensor dataset", doi="10.1000/g1"),
                                                         item("Glucose archive", doi="10.1000/g2")]},
            "patents_ip": {"USPTO PatentsView": blocked}}
    monkeypatch.setattr(facet_search, "FACET_PROVIDERS", fake)
    root = Path(__file__).resolve().parents[2]
    shutil.copy2(root / "app.py", tmp_path / "app.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    from sycophancy_search.workspace_store import WorkspaceStore
    project = WorkspaceStore().create_project("Facet test")
    pid = project["id"] if isinstance(project, dict) else project

    app = AppTest.from_file(str(tmp_path / "app.py")).run(timeout=30)
    app.button(key="nav_Research Facets").click().run(timeout=30)
    assert not app.exception
    app.button(key="facet_search_submit").click().run(timeout=30)
    assert any("Enter a research question" in w.value for w in app.warning)

    app.text_input(key="facet_query").input("glucose sensor").run(timeout=30)
    app.multiselect(key="facet_choice").set_value(["datasets", "patents_ip"]).run(timeout=30)
    app.button(key="facet_search_submit").click().run(timeout=30)
    assert not app.exception
    statuses = app.session_state["facet_result"]["provider_diagnostics"]
    assert {d["provider"]: d["status"] for d in statuses} == {"FakeDataCite": "success",
                                                               "USPTO PatentsView": "blocked_missing_credential"}
    assert any("Patents / IP: no provider could be searched" in w.value for w in app.warning)
    assert app.button(key="facet_import_submit").disabled  # nothing ticked, nothing imported

    results = app.session_state["facet_result"]["results"]
    target = next(r["item"] for r in results if r["item"].title == "Glucose sensor dataset")
    app.checkbox(key="facet_pick_" + target.record_id).check().run(timeout=30)
    app.button(key="facet_import_submit").click().run(timeout=30)
    assert not app.exception
    assert any("Added 1 record(s) to the map" in s.value for s in app.success)
    maps_dir = tmp_path / "data" / "workspace" / "research_maps" / pid
    saved = [json.loads(p.read_text()) for p in maps_dir.glob("map_*.json")]
    assert len(saved) == 1
    titles = [n["title"] for n in saved[0]["nodes"].values()]
    assert titles == ["Glucose sensor dataset"]
