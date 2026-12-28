"""Receipts, per-tab Review history, keeping history on unsave, the developer log and the new tabs."""
import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

from sycophancy_search import accuracy_log, full_paper_analysis as fpa, paper_records as records, workspace_layout as layout
from sycophancy_search.ui_panels import evidence_actions as ev, saved_paper_panel as spp
from sycophancy_search.workspace_store import WorkspaceStore

APP = str(Path(__file__).resolve().parents[1] / "app.py")
TEXT = "Adding noise lowered detection in tests. We analysed 90 of 100 samples in this randomised study."
EXTRACTION = {"pages": [{"page": 3, "text": TEXT}], "page_count": 1}


class Fake:
    model = "haiku"

    def __init__(self):
        self.requests = []

    def complete_json(self, system, payload):
        if "Extract only information" not in system:
            return {"causal_propositions": []}
        self.requests.append((system, payload))
        eid = payload["pages"][0]["evidence_id"]

        def field(value, quote):
            return {"value": value, "evidence": [{"evidence_id": eid, "quote": quote}]}
        return {"claims": [], "study": {
            "design": field("randomised study", "randomised study"),
            "sample_size_total": field("100", "100 samples"),
            "sample_size_analysed": field("90", "analysed 90"),
            "p_value": field("0.01", "not in the paper")}}


def test_question_guides_extraction_and_unquoted_values_stay_unreported():
    client = records.RecordingClient(Fake())
    result = fpa.analyse(client, EXTRACTION, "paper", question="Does noise matter?")
    system, payload = client._client.requests[0]
    assert payload["reader_question"] == "Does noise matter?" and "never evidence" in system
    report = records.health_report({}, result)
    values = {r["field"]: r for r in report["rows"]}
    assert values["sample_size_analysed"]["page"] == 3 and values["p_value"]["value"] is None
    assert report["flags"] == ["10 participants or samples were not analysed."]
    assert system in client.prompts.values()


def test_receipt_keeps_the_figure_instructions_too():
    class Pictures:
        def complete_json_with_images(self, system, payload, images):
            return {}
    client = records.RecordingClient(Pictures())
    client.complete_json_with_images("read this figure", {}, [b"png"])
    assert "read this figure" in client.prompts.values()


def test_review_of_articles_hides_participant_checks_and_guesses_no_counts():
    report = records.health_report({}, {"study": {"design": "scientometric review", "records_analysed": "654 articles"}})
    assert report["review_of_articles"] and "records_analysed" in [r["field"] for r in report["rows"]]
    assert "sample_size_total" not in [r["field"] for r in report["rows"]]
    assert records._count("120 and 130") is None and records._count("1,200 people") == 1200
    assert records.design_key("non-randomised trial") == "nonrandomized_intervention"


def test_receipt_is_captured_sealed_and_changes_with_the_inputs(tmp_path):
    source = {"file_name": "a.pdf", "sha256": "a" * 64, "origin": "uploaded by you"}
    one = records.receipt({"title": "A"}, EXTRACTION, source, model="haiku", prompts={"p": "x"}, why="Q")
    two = records.receipt({"title": "A"}, EXTRACTION, source, model="other", prompts={"p": "x"}, why="Q")
    assert one["research_question"] == "Q" and one["manifest_sha256"] != two["manifest_sha256"]
    store = WorkspaceStore(tmp_path)
    pid = store.create_project("p")["id"]
    item = store.save_item(pid, {"title": "A"})["saved_items"][0]
    row = store.record_history(pid, item["id"], {"kind": "Full paper analysis", "receipt": one, "result": {"claims": []}})
    spp.finalise(store, pid, item, row)
    kept = store.get_project(pid)["saved_items"][0]["history"][0]
    assert kept["status"] == "final" and kept["seal"]["approved_sha256"]
    assert records.receipt_file(kept)["receipt"]["manifest_sha256"] == one["manifest_sha256"]


def test_unsave_then_save_brings_history_back(tmp_path):
    store = WorkspaceStore(tmp_path)
    pid = store.create_project("p")["id"]
    item = store.save_item(pid, {"title": "A", "doi": "10.1/x"})["saved_items"][0]
    store.record_history(pid, item["id"], {"kind": "Study appraisal", "status": "final"})
    assert store.unsave_item(pid, item)["saved_items"] == []
    back = store.save_item(pid, {"title": "A", "doi": "10.1/x"})
    assert back["saved_items"][0]["id"] == item["id"] and back["saved_items"][0]["history"]
    assert back["unsaved_items"] == []


def test_developer_log_uses_third_judge_and_reports_missing_models(tmp_path):
    claims = [{"exact_quote": "noise causes loss", "relationship_type": "direct_causal"},
              {"exact_quote": "noise is linked to loss", "relationship_type": "direct_causal"}]
    panel = [lambda q: "link" if "linked" in q else "cause", lambda q: "cause", lambda q: "link"]
    accuracy_log.check(tmp_path, "p", {"title": "A", "doi": "10.1/x"}, claims, panel)
    rows = {r["name"]: r for r in accuracy_log.read(tmp_path, "p")}
    assert set(rows) == {"Set aside test papers", "AI second opinions", "Agreement score"}
    score = rows["Agreement score"]
    assert (score["compared"], score["matched"], score["cause_where_judges_said_link"]) == (2, 1, 1)

    def down(quote):
        raise ConnectionError("no server")
    accuracy_log.check(tmp_path, "q", {"title": "A"}, claims, [down, down, down])
    assert "skipped" in accuracy_log.read(tmp_path, "q")[-1]["summary"]


def test_quality_check_is_gone():
    assert "Scientific Assurance" not in layout.FLOW and "Scientific Assurance" not in layout.PAGE_BY_ID
    assert [label for _, label, _ in ev.STEPS] == ["Find & collect", "Add to systematic review"]


def saved_page(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    store = WorkspaceStore()
    pid = store.create_project("p")["id"]
    store.save_item(pid, {"title": "A Study", "abstract": "x"})
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["page"] = "Saved Papers"
    at.session_state["active_project"] = pid
    at.run()
    return at, store, pid


def test_saved_paper_has_new_tabs_appraisal_and_undoable_bookmark(monkeypatch, tmp_path):
    at, store, pid = saved_page(monkeypatch, tmp_path)
    assert not at.exception
    labels = [t.label for t in at.tabs]
    assert labels[-8:] == ["Evidence & claims", "My focus", "Causal analysis", "Dataset analysis", "Methodology", "Experiments",
                           "Study appraisal", "Review history"]
    assert "Dataset provenance" not in labels
    item_id = store.get_project(pid)["saved_items"][0]["id"]
    at.text_input(key="appraiser_" + item_id).input("R1")
    at.selectbox(key=f"risk_{item_id}_missing_data").select("Serious")
    at.button(key="save_appraisal_" + item_id).click().run()
    assert any("reason and a page" in e.value for e in at.error)
    at.text_input(key=f"reason_{item_id}_missing_data").input("Drop-outs")
    at.text_input(key=f"page_{item_id}_missing_data").input("4")
    at.button(key="save_appraisal_" + item_id).click().run()
    entry = store.get_project(pid)["saved_items"][0]["history"][-1]
    assert entry["tabs"] == ["Study appraisal"] and "page-4" in entry["summary"]
    at.button(key=f"bookmark_saved_{item_id}").click().run()
    assert store.get_project(pid)["saved_items"] == []
    at.button(key="undo_remove").click().run()
    assert store.get_project(pid)["saved_items"][0]["history"]
    assert not at.exception


def test_study_facts_sit_under_evidence_and_claims_and_a_correction_can_be_undone(monkeypatch, tmp_path):
    at, store, pid = saved_page(monkeypatch, tmp_path)
    item_id = store.get_project(pid)["saved_items"][0]["id"]
    result = fpa.analyse(Fake(), EXTRACTION, "paper")
    store.record_history(pid, item_id, {"kind": "Full paper analysis", "status": "draft", "result": result})
    at.run()

    def saved():
        return store.get_project(pid)["saved_items"][0]

    def evidence_tab():
        return next(t for t in at.tabs if t.label == "Evidence & claims")

    assert [w.value for w in evidence_tab().warning] == ["10 participants or samples were not analysed."]
    assert "100" in [t.value for t in evidence_tab().text]
    assert "p-value" not in " ".join(m.value for m in evidence_tab().markdown)
    at.toggle(key="missing_" + item_id).set_value(True).run()
    assert "p-value" in " ".join(m.value for m in evidence_tab().markdown)

    field = f"{item_id}_sample_size_analysed"
    at.text_input(key=f"correct_{field}_90").input("100")
    at.button(key="save_correct_" + field).click().run()
    assert saved()["integrity_corrections"] == {"sample_size_analysed": "100"}
    assert saved()["history"][-1]["tabs"] == ["Evidence & claims"]
    assert not evidence_tab().warning

    at.button(key="undo_correct_" + field).click().run()
    assert saved()["integrity_corrections"] == {}
    assert "undone" in saved()["history"][-1]["summary"]
    assert at.text_input(key=f"correct_{field}_90").value == "90"
    assert len(evidence_tab().warning) == 1
    assert not at.exception


def test_developer_options_show_the_log_in_settings(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    store = WorkspaceStore()
    pid = store.create_project("p")["id"]
    accuracy_log._write(store.root, pid, "Agreement score", "A: matched 1 of 1")
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["page"] = "Settings"
    at.run()
    assert not at.exception
    assert any(e.label == "Developer options" for e in at.expander)
    assert any("matched 1 of 1" in t.value for t in at.text)
