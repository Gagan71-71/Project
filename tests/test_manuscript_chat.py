"""The chat panel's routing: general questions, saved-paper questions, data skew and contradictions."""
from __future__ import annotations

import pandas as pd
import pytest

from sycophancy_search import manuscript_assistant as ma
from sycophancy_search import scope_guard
from sycophancy_search.data_skew import profile_skew

PAPERS = [
    {"id": "p1", "title": "Blood pressure and stroke cohort",
     "abstract": "In this prospective cohort, higher blood pressure was associated with stroke (HR 1.32)."},
    {"id": "p2", "title": "Blood pressure control trial",
     "abstract": "In this randomised controlled trial, intensive blood pressure control did not reduce stroke."},
]


class Model:
    model = "fake"

    def __init__(self):
        self.chats = []

    def chat(self, messages):
        self.chats.append(messages)
        return "A plain reply."

    def complete_json(self, system, payload):
        if system == scope_guard.CLASSIFIER_PROMPT:
            return {"in_scope": True}
        return {"statements": [{"text": "Reported.", "evidence_ids": ["E1.1"], "kind": "source_finding"}]}


def test_skew_and_imbalance_are_computed_and_match_pandas():
    income = [1, 2, 2, 3, 3, 3, 4, 5, 9, 40, 41]
    rows = [[n, v, "yes" if n == 0 else "no", ""] for n, v in enumerate(income)]
    by_name = {r["column"]: r for r in profile_skew(["row", "income", "churn", "blank"], rows)}
    assert by_name["income"]["skewness"] == round(pd.Series(income).skew(), 2) and by_name["income"]["level"] == "high"
    assert by_name["churn"]["imbalance_ratio"] == 10.0 and by_name["churn"]["level"] == "high"
    assert by_name["row"]["kind"] == "row identifier" and by_name["blank"]["missing_percent"] == 100.0


def test_general_question_gets_a_labelled_plain_reply():
    model = Model()
    turn = ma.chat_turn("What is a p-value?", PAPERS, None, client=model)
    assert turn["mode"] == "general" and turn["answer_text"] == "A plain reply." and turn["papers"] == []
    assert turn["status"] == "not_evidence_checked"


def test_saved_paper_question_stays_gatekept():
    model = Model()
    turn = ma.chat_turn("Is blood pressure linked to stroke?", PAPERS, None, client=model)
    assert turn["mode"] == "model_with_evidence_gatekeeper" and model.chats == []


def test_data_question_sends_computed_results_to_the_model():
    model = Model()
    table = {"file": "d.csv", "rows": 3, "truncated": False, "columns": [{"column": "x", "skewness": 1.7}]}
    turn = ma.chat_turn("Is this data skewed?", PAPERS, None, client=model, table=table)
    assert turn["tools"]["skew"] == table and '"skewness": 1.7' in model.chats[0][-1]["content"]
    missing = ma.chat_turn("Is my data skewed?", [], None, client=None)
    assert "Attach a data file" in missing["tools"]["skew"]["error"]


def test_contradiction_question_compares_saved_papers():
    turn = ma.chat_turn("Do any of these papers contradict each other?", PAPERS, None, client=None)
    found = turn["tools"]["contradiction"]
    assert found["compared"] == 2
    assert found["differing"][0]["reading"] == "differing_findings_scope_not_comparable"


def test_attached_file_in_the_app_is_checked_for_skew(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from sycophancy_search.ui_panels import manuscript_assistant_panel as panel

    class Upload:
        name = "sales.csv"

        def getvalue(self):
            return b"region,amount\nA,1\nA,2\nA,3\nB,90\n"

    result = panel._read_table(Upload())
    assert result["rows"] == 4 and {c["column"] for c in result["columns"]} == {"region", "amount"}


def test_both_chat_paths_ask_the_model_to_separate_interpretations():
    assert ma.INTERPRETATION_RULE in ma.SYSTEM_PROMPT and ma.INTERPRETATION_RULE in ma.CHAT_PROMPT
