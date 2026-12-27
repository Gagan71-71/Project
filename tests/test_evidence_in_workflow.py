"""Evidence Lab features are reachable from the normal workflow."""
from sycophancy_search.workspace_store import WorkspaceStore
from streamlit.testing.v1 import AppTest

from test_paper_record_tabs import APP


def _app(tmp_path, monkeypatch, page):
    monkeypatch.chdir(tmp_path)
    store = WorkspaceStore()
    pid = store.create_project("p")["id"]
    store.save_item(pid, {"title": "A Study", "doi": "10.1/a"})
    store.save_item(pid, {"title": "B Study", "doi": "10.1/b"})
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["page"] = page
    at.session_state["active_project"] = pid
    return at.run(), store, pid


def test_compare_and_pdf_tools_open_from_saved_papers(tmp_path, monkeypatch):
    at, store, pid = _app(tmp_path, monkeypatch, "Saved Papers")
    assert at.button(key="bulk_saved_compare").disabled
    for box in [c for c in at.checkbox if str(c.key).startswith("sel_saved_")]:
        box.check()
    at.run()
    at.button(key="bulk_saved_compare").click().run()
    assert not at.exception
    assert any(b.label == "Extract study corpus" for b in at.button)
    assert any("No saved PDF for: " in w.value for w in at.warning)
    at.toggle(key="show_pdf_tools").set_value(True).run()
    assert not at.exception


def test_claim_check_opens_from_plan_and_write(tmp_path, monkeypatch):
    at, store, pid = _app(tmp_path, monkeypatch, "Write")
    at.toggle(key="show_claim_check").set_value(True).run()
    assert not at.exception
    assert {"Assess claim", "Run atomic claim check", "Read claim in context"} <= {b.label for b in at.button}
    at.button(key="claim_use_saved_quotes").click().run()
    assert any("No quotes yet" in i.value for i in at.info)


def test_causal_graph_opens_from_a_saved_paper(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    store = WorkspaceStore()
    pid = store.create_project("p")["id"]
    store.save_item(pid, {"title": "A Study", "doi": "10.1/a"})
    item = store.get_project(pid)["saved_items"][0]
    claim = {"cause": "Exercise", "effect": "Sleep", "relationship_type": "direct_causal", "exact_quote": "Exercise improved sleep.",
             "evidence_id": "e1", "page": 3, "gatekeeper_status": "model_adjudicated_not_expert_validated",
             "gatekeeper_assessment": {}}
    store.record_history(pid, item["id"], {"kind": "Full paper analysis", "status": "draft", "summary": "x",
                                           "result": {"claims": [], "causal": [claim]}, "provenance": {
                                               "sha256": "a" * 64, "file_name": "a.pdf", "added_at": "2026-01-01",
                                               "pages_read": 1, "pages_total": 1, "origin": "uploaded by you"}})
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["page"] = "Saved Papers"
    at.session_state["active_project"] = pid
    at.session_state["selected_saved_paper_id"] = item["id"]
    at.run()
    toggles = [t for t in at.toggle if t.label == "Show as graph"]
    assert toggles
    toggles[0].set_value(True).run()
    assert not at.exception
    assert any("Solid lines are causal claims" in c.value for c in at.caption)
