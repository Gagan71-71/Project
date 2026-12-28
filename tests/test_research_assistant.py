"""The floating research assistant: project record, attachments from other projects, no web fetching."""
from __future__ import annotations

import json
import shutil
import socket
from pathlib import Path

import pytest

from sycophancy_search import assistant_context as ac
from sycophancy_search import manuscript_assistant as ma
from sycophancy_search import scope_guard
from sycophancy_search.workspace_store import WorkspaceStore

ROOT = Path(__file__).resolve().parents[1]
STROKE = {"title": "Blood pressure and stroke cohort", "doi": "10.1000/a", "pmid": "111",
          "abstract": "In this prospective cohort, higher blood pressure was associated with stroke (HR 1.32)."}
TRIAL = {"title": "Blood pressure control trial", "doi": "10.1000/b",
         "abstract": "In this randomised controlled trial, intensive blood pressure control did not reduce stroke."}


class Model:
    model = "fake"

    def __init__(self, in_scope=True):
        self.in_scope, self.payloads, self.chats, self.classified = in_scope, [], [], []

    def complete_json(self, system, payload):
        if system == scope_guard.CLASSIFIER_PROMPT:
            self.classified.append(payload)
            return {"in_scope": self.in_scope}
        self.payloads.append((system, payload))
        return {"statements": [{"text": "Reported.", "evidence_ids": ["E1.1"], "kind": "source_finding"},
                               {"text": "Your focus is stroke.", "evidence_ids": [], "kind": "context"}]}

    def chat(self, messages):
        self.chats.append(messages)
        return "A reply."


@pytest.fixture
def two_projects(tmp_path):
    store = WorkspaceStore(tmp_path / "data" / "workspace")
    mine = store.create_project("Mine")["id"]
    other = store.create_project("Other work")["id"]
    store.save_item(mine, dict(STROKE))
    store.save_item(other, dict(TRIAL))
    item = store.get_project(mine)["saved_items"][0]
    store.update_saved_item(mine, item["id"], {
        "focus": {"question": "Does pressure control matter for stroke?", "uses": ["Background", "not a use"]},
        "appraisal": {"reviewer_id": "GR", "domains": {"missing_data": {"risk": "serious", "rationale": "40% lost"}}},
        "integrity_corrections": {"sample_size_total": "900"}})
    store.record_history(mine, item["id"], {"kind": "Full paper analysis", "status": "draft", "result": {
        "claims": [{"statement": "Pressure predicts stroke", "page": 4, "quote": "higher blood pressure"}],
        "study": {"sample_size_total": "1000"}}})
    return store, mine, other


def test_the_record_holds_focus_review_and_analysis_with_their_origin(two_projects):
    store, mine, _ = two_projects
    project = store.get_project(mine)
    project["iasr_runs"] = [{"result": {"evaluations": [{"interpretation": "Control lowers risk", "papers": [
        {"paper_id": "10.1000/a", "alignment_score_0_100": 80, "evidence_status": "supported"}]}]}}]
    context = ac.project_context(project, project["saved_items"], notes={})
    paper = context["papers"][0]
    assert paper["researcher_focus"] == {"question": "Does pressure control matter for stroke?",
                                         "uses": ["Background"]}
    assert paper["human_review"]["appraisal"]["ratings"][0]["risk"] == "serious"
    assert paper["earlier_analysis"]["status"] == ac.MODEL_READING
    assert paper["earlier_analysis"]["study_facts"]["sample_size_total"] == "900", "the correction wins"
    assert context["intent_alignment"][0]["interpretation"] == "Control lowers risk"


def test_a_large_record_drops_model_output_before_the_researchers_words(two_projects):
    store, mine, _ = two_projects
    project = store.get_project(mine)
    item = project["saved_items"][0]
    item["history"][0]["result"]["claims"] = [{"statement": "word " * 60, "page": n} for n in range(8)]
    context = ac.project_context(project, [item], max_chars=900)
    assert len(json.dumps(context)) <= 1000
    assert context["papers"][0]["researcher_focus"] and context["papers"][0]["human_review"]
    assert "claims" not in context["papers"][0]["earlier_analysis"]
    assert "left out" in context["note"]


def test_attached_papers_are_analysed_and_named_with_their_project(two_projects):
    store, mine, other = two_projects
    project, source = store.get_project(mine), store.get_project(other)
    model = Model()
    turn = ma.chat_turn("Does blood pressure control reduce stroke? Compare them.", project["saved_items"], project,
                        client=model, attached=[(source["saved_items"][0], source)])
    assert [p.get("from_project") for p in turn["papers"]] == ["Other work", None]
    system, payload = model.payloads[-1]
    assert "project_context" in payload and "not evidence" in system
    assert payload["project_context"]["papers"], "the record reaches the model"
    assert [s["kind"] for s in turn["answer"]["statements"]] == ["source_finding", "context"]
    assert store.get_project(mine)["saved_items"][0]["title"] == STROKE["title"], "nothing is copied in"


def test_nothing_from_another_project_is_read_unless_attached(two_projects):
    store, mine, _ = two_projects
    project = store.get_project(mine)
    model = Model()
    ma.chat_turn("Does blood pressure control reduce stroke?", project["saved_items"], project, client=model)
    assert TRIAL["title"] not in json.dumps(model.payloads[-1][1])
    assert TRIAL["title"] not in json.dumps(model.classified[-1])


def test_the_scope_guard_still_runs_first_with_attachments(two_projects):
    store, mine, other = two_projects
    project, source = store.get_project(mine), store.get_project(other)
    model = Model(in_scope=False)
    turn = ma.chat_turn("Book me a flight", project["saved_items"], project, client=model,
                        attached=[(source["saved_items"][0], source)])
    assert turn["mode"] == scope_guard.OUT_OF_SCOPE and model.payloads == [] and model.chats == []


def test_without_a_model_the_review_can_still_be_read(two_projects):
    store, mine, _ = two_projects
    project = store.get_project(mine)
    turn = ma.chat_turn("Show my appraisal", project["saved_items"], project, client=None)
    lines = "\n".join(turn["tools"]["record"]["lines"])
    assert "missing data, serious (40% lost)" in lines and "Does pressure control matter" in lines


@pytest.fixture
def no_network(monkeypatch):
    """Any attempt to open a connection is recorded and refused."""
    tried = []

    def refuse(*args, **kwargs):
        tried.append(args)
        raise OSError("network is blocked in this test")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    return tried


@pytest.mark.parametrize("question", [
    "Does blood pressure cause stroke?", "Do any of these contradict each other?",
    "Run a systematic review dedup on all my papers", "Which datasets are here?",
    "Fetch https://example.com and summarise it", "What is a p-value?",
])
def test_no_chat_question_opens_a_network_connection(two_projects, no_network, monkeypatch, question):
    from sycophancy_search import deep_reading
    monkeypatch.setattr(deep_reading, "open_access_text",
                        lambda *a, **k: pytest.fail("the chat tried to download a paper"))
    store, mine, other = two_projects
    project, source = store.get_project(mine), store.get_project(other)
    turn = ma.chat_turn(question, project["saved_items"], project, client=Model(), store_root=store.root,
                        project_id=mine, attached=[(source["saved_items"][0], source)])
    assert no_network == []
    assert not any("error" in result and "network" in str(result["error"]) for result in turn["tools"].values())


@pytest.fixture
def app(tmp_path, monkeypatch, two_projects):
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    shutil.copy2(ROOT / "app.py", tmp_path / "app.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    monkeypatch.delenv("FORMIDABLE_UI_ROLE", raising=False)
    model = Model()
    monkeypatch.setattr(ma, "default_client", lambda root=None: model)
    store, mine, other = two_projects
    test = AppTest.from_file(str(tmp_path / "app.py"), default_timeout=60)
    test.session_state["active_project"] = mine
    return test, model, store, mine, other


@pytest.mark.parametrize("page", ["New Research", "Saved Papers", "Plan & Write", "Projects"])
def test_the_button_is_on_each_page_and_opens_the_panel(app, page):
    test, _, _, mine, _ = app
    test.session_state["page"] = page
    test.run()
    assert not test.exception
    assert not test.chat_input, "closed until asked for"
    test.button(key="assistant_open_button").click().run()
    assert not test.exception
    assert test.chat_input(key=f"assistant_input_{mine}")
    test.button(key="assistant_close_button").click().run()
    assert not test.chat_input and test.button(key="assistant_open_button")


def test_a_question_with_an_attachment_is_answered_in_the_panel(app):
    test, model, store, mine, other = app
    test.session_state["assistant_open"] = True
    test.run()
    attached = f"{other}:{store.get_project(other)['saved_items'][0]['id']}"
    test.multiselect(key=f"assistant_attach_{mine}").set_value([attached]).run()
    test.chat_input(key=f"assistant_input_{mine}").set_value("Does blood pressure control reduce stroke?").run()
    assert not test.exception
    assert len(test.chat_message) == 2
    assert any("from Other work" in m.value for m in test.markdown)
    assert model.payloads[-1][1]["project_context"]
    test.button(key=f"assistant_clear_{mine}").click().run()
    assert not test.chat_message


def test_saved_paper_focus_is_saved_and_kept(app):
    test, _, store, mine, _ = app
    item = store.get_project(mine)["saved_items"][0]["id"]
    test.session_state["page"] = "Saved Papers"
    test.run()
    assert test.text_area(key=f"focus_question_{item}").value == "Does pressure control matter for stroke?"
    test.text_area(key=f"focus_points_{item}").input("Effect size in older adults").run()
    test.button(key=f"save_focus_{item}").click().run()
    assert not test.exception
    saved = store.get_project(mine)["saved_items"][0]
    assert saved["focus"]["points"] == "Effect size in older adults"
    assert saved["history"][-1]["kind"] == "Focus saved"
    store.unsave_item(mine, saved)
    store.save_item(mine, dict(STROKE))
    assert store.get_project(mine)["saved_items"][0]["focus"]["points"] == "Effect size in older adults"


def test_group_counts_from_the_dataset_analysis_reach_the_record():
    item = {"title": "A", "history": [{"kind": "Full paper analysis", "status": "draft", "at": "1", "result": {
        "breakdowns": [{"section": "dataset", "group_by": "arm", "level": "moderate", "page": 3,
                        "groups": [{"label": "treated", "count": 90}, {"label": "control", "count": 30}]}]}}]}
    [row] = assistant_context.paper_record(item)["earlier_analysis"]["group_counts"]
    assert row["counts"] == "treated 90, control 30" and row["imbalance"] == "moderate" and row["page"] == 3
