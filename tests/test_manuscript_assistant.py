"""Manuscript evidence assistant: engine mechanisms, gatekeeper, and the chat in the app.

Synthetic papers only; the model is a fake that returns fixed JSON.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from sycophancy_search import manuscript_assistant as ma
from sycophancy_search import scope_guard

ROOT = Path(__file__).resolve().parents[1]
COHORT = {"id": "p1", "title": "Blood pressure and incident stroke: a prospective cohort", "doi": "10.1/bp",
          "year": 2021, "abstract": "<p>In a prospective cohort of 12,000 adults followed for 15 years, higher "
                                    "systolic blood pressure was associated with incident stroke (HR 1.32, 95% CI "
                                    "1.18&#8211;1.47).</p><p>Residual confounding cannot be excluded.</p>"}
TRIAL = {"id": "p2", "title": "Intensive blood pressure control: a randomised trial", "doi": "10.1/rct", "year": 2020,
         "abstract": "In this randomised controlled trial, 9,361 adults were randomly assigned to intensive or "
                     "standard blood pressure control. Intensive control did not reduce stroke (HR 0.89, 95% CI "
                     "0.63-1.25)."}
OTHER = {"id": "p3", "title": "Housing valuation models in Cook County", "doi": "10.1/avm", "year": 2024,
         "abstract": "Automated valuation models were compared against assessed values for 40,000 parcels."}
ITEMS = [COHORT, TRIAL, OTHER]


class FakeModel:
    model = "fake-model"

    def __init__(self, response):
        self.response, self.payloads = response, []

    def complete_json(self, system, payload):
        if system == scope_guard.CLASSIFIER_PROMPT:
            return {"in_scope": True}
        self.payloads.append(payload)
        return self.response(payload) if callable(self.response) else self.response


# --------------------------------------------------------------------------- resolution
def test_papers_are_resolved_by_pin_doi_title_this_paper_then_relevance():
    assert [w for _, w in ma.resolve_papers("anything", ITEMS, pinned=["p3"])] == ["pinned_by_user"]
    assert ma.resolve_papers("what does 10.1/rct report?", ITEMS)[0][0]["id"] == "p2"
    named = ma.resolve_papers("In Intensive blood pressure control randomised trial, what happened?", ITEMS)
    assert named[0] == (TRIAL, "title_named_in_question")
    assert ma.resolve_papers("what did this paper find", ITEMS, selected_id="p3") == [(OTHER, "selected_paper")]
    relevant = [x["id"] for x, why in ma.resolve_papers("stroke and blood pressure", ITEMS)]
    assert set(relevant) == {"p1", "p2"} and all(w == "retrieved_by_relevance"
                                                for _, w in ma.resolve_papers("stroke", ITEMS))
    assert ma.resolve_papers("quantum chromodynamics", ITEMS) == []


# --------------------------------------------------------------------------- per-paper mechanisms
def test_pack_runs_context_passages_readings_and_causal_tier_with_exact_quotes():
    pack = ma.analyze_paper(COHORT, "Is blood pressure associated with stroke?", None, 1, "x")
    assert pack["basis"] == "ABSTRACT_ONLY" and pack["study_design"] == "observational_study"
    assert pack["context_validation"] == "valid" and pack["context_packet_id"].startswith("ctx-")
    first = pack["passages"][0]
    assert first["evidence_id"] == "E1.1" and "HR 1.32, 95% CI 1.18–1.47" in first["quote"]  # markup normalized
    from sycophancy_search import causal_context as cc
    text = cc.normalize_source_text(COHORT["abstract"])["text"]
    assert text[first["char_start"]:first["char_end"]] == first["quote"]
    assert first["source_sha256"] == cc.sha256_text(text)
    assert first["claim_reading"]["classification"] == "observational_association"
    assert first["causal_strength"] == "association" and first["causal_eligible"] is False
    assert pack["effects"][0]["estimate"] == 1.32


def test_trial_null_finding_is_read_as_null_and_cross_paper_is_not_called_a_contradiction():
    turn = ma.answer("Does blood pressure affect stroke?", [COHORT, TRIAL], None)
    readings = {p["paper_id"]: [x["claim_reading"]["classification"] for x in p["passages"]] for p in turn["papers"]}
    assert "null_finding" in readings["p2"]
    row = turn["cross_paper"][0]
    assert row["finding_directions_differ"] is True and row["direct_contradiction_permitted"] is False
    assert row["reading"] == "differing_findings_scope_not_comparable"


def test_full_text_from_a_saved_pdf_is_used_with_page_numbers():
    project = {"artifacts": [{"type": "source_document", "title": "bp.pdf", "payload": {
        "file_name": "bp.pdf", "full_text": "",
        "pages": [{"page": 1, "text": "Blood pressure and incident stroke a prospective cohort. doi 10.1/bp"},
                  {"page": 2, "text": "Results. Each 10 mmHg higher systolic blood pressure raised stroke risk "
                                      "(HR 1.32). Methods were prespecified."}]}}]}
    pack = ma.analyze_paper(COHORT, "systolic blood pressure stroke risk", project, 1)
    assert pack["basis"] == "FULL_TEXT" and pack["document_matched_by"] == "doi"
    hit = next(x for x in pack["passages"] if "HR 1.32" in x["quote"])
    assert hit["page"] == 2


def test_gatekeeper_reviewed_claims_are_carried_with_their_tier():
    item = {**TRIAL, "causal_propositions": [{"cause": "intensive control", "effect": "stroke",
                                              "relationship_type": "null_no_effect", "exact_quote": "did not reduce",
                                              "gatekeeper_status": "model_adjudicated_not_expert_validated"},
                                             {"cause": "x", "effect": "y", "gatekeeper_status": "pending_or_failed"}]}
    pack = ma.analyze_paper(item, "stroke", None, 1)
    assert [c["cause"] for c in pack["gatekeeper_reviewed_claims"]] == ["intensive control"]


# --------------------------------------------------------------------------- model + gatekeeper
def test_model_answer_is_gatekept():
    model = FakeModel({"statements": [
        {"text": "Higher blood pressure causes stroke.", "evidence_ids": ["E1.1"], "kind": "source_finding"},
        {"text": "Invented finding.", "evidence_ids": ["E7.7"], "kind": "source_finding"},
        {"text": "Trials found no reduction.", "kind": "source_finding"},
        {"text": "Designs differ, so the results are not directly comparable.", "kind": "inference"}],
        "insufficient_evidence": False})
    turn = ma.answer("blood pressure and stroke", [COHORT, TRIAL], None, client=model)
    assert turn["mode"] == "model_with_evidence_gatekeeper" and turn["model"]["used"]
    kept = turn["answer"]["statements"]
    assert [s["text"] for s in kept] == ["Higher blood pressure causes stroke.", "Trials found no reduction.",
                                         "Designs differ, so the results are not directly comparable."]
    assert kept[0]["flags"] == ["causal_wording_not_supported_by_design"]
    assert kept[1]["flags"] == ["uncited_source_claim"] and kept[2]["flags"] == []
    assert turn["answer"]["dropped"][0]["reason"] == "cites_evidence_not_in_packs"
    sent = model.payloads[0]
    assert {p["paper_id"] for p in sent["evidence_packs"]} == {"p1", "p2"}
    assert all(x["evidence_id"].startswith("E") for p in sent["evidence_packs"] for x in p["passages"])
    assert "[E1.1]" in turn["answer_text"]


def test_invalid_or_failing_model_falls_back_to_the_evidence():
    bad = ma.answer("stroke", [COHORT], None, client=FakeModel("not json"))
    assert bad["mode"] == "model_with_evidence_gatekeeper"
    assert "model_answer_rejected_evidence_shown" in bad["answer"]["flags"] and bad["answer"]["statements"]

    class Broken:
        def complete_json(self, *a):
            raise TimeoutError("slow")
    failed = ma.answer("stroke", [COHORT], None, client=Broken())
    assert failed["mode"] == "evidence_only_model_failed" and "TimeoutError" in failed["model"]["error"]
    assert failed["answer"]["statements"][0]["evidence_ids"] == ["E1.1"]


def test_no_model_answers_from_evidence_and_no_paper_says_so():
    turn = ma.answer("stroke", [COHORT], None, client=None)
    assert turn["mode"] == "evidence_only" and "association" in turn["answer_text"]
    none = ma.answer("quantum chromodynamics", ITEMS, None)
    assert none["mode"] == "no_evidence" and none["answer"]["insufficient_evidence"]


# --------------------------------------------------------------------------- app
def test_chat_panel_runs_the_engine_and_shows_the_analysis(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    pytest.importorskip("filelock")
    from streamlit.testing.v1 import AppTest
    from sycophancy_search.workspace_store import WorkspaceStore
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    store = WorkspaceStore(tmp_path / "data" / "workspace")
    pid = store.create_project("BP")["id"]
    for item in (COHORT, TRIAL):
        store.save_item(pid, {k: v for k, v in item.items() if k != "id"})
    model = FakeModel(lambda payload: {"statements": [
        {"text": "The cohort reported an association.", "evidence_ids": [payload["evidence_packs"][0]["passages"][0]["evidence_id"]],
         "kind": "source_finding"}], "insufficient_evidence": False})
    monkeypatch.setattr(ma, "default_client", lambda root=None: model)

    def panel(root, project_id):  # the app no longer shows the panel, so drive it directly
        from sycophancy_search.ui_panels.manuscript_assistant_panel import render_assistant
        from sycophancy_search.workspace_store import WorkspaceStore
        store = WorkspaceStore(root)
        project = store.get_project(project_id)
        render_assistant(store, project, project["saved_items"], None)

    app = AppTest.from_function(panel, args=(str(store.root), pid)).run(timeout=30)
    assert not app.exception
    assert any(m.value == "#### Chat" for m in app.markdown)
    app.chat_input(key=f"assistant_input_{pid}").set_value("What did the cohort find about stroke?").run(timeout=30)
    assert not app.exception
    turn = app.session_state[f"assistant_history_{pid}"][0]
    assert turn["mode"] == "model_with_evidence_gatekeeper" and model.payloads
    assert any("The cohort reported an association." in m.value for m in app.markdown)
    assert any(e.label.startswith("Evidence analysis") for e in app.expander)


def test_evidence_only_answer_quotes_the_finding_not_the_design_sentence():
    turn = ma.answer("Does blood pressure control change stroke?", [TRIAL], None)
    assert "did not reduce stroke" in turn["answer_text"] and "null finding" in turn["answer_text"]
