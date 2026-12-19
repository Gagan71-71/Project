from __future__ import annotations

import streamlit as st

from sycophancy_search.research_studio import _paper_key, _question_tags, _save_editor
from sycophancy_search.workspace_store import WorkspaceStore


def test_question_tags_use_saved_question_metadata_or_search_context():
    project = {
        "searches": [
            {"query": "How does evidence-informed decision-making affect performance?",
             "result": {"papers": [{"doi": "10.1234/example", "title": "Example paper"}]}}
        ]
    }
    paper = {"doi": "10.1234/example", "title": "Example paper"}
    assert _question_tags(paper, project) == [
        "How does evidence-informed decision-making affect performance?"
    ]


def test_paper_question_tags_preserve_multiple_questions():
    paper = {"title": "Example", "tags": ["Causal inference", "Organisational performance"]}
    assert _question_tags(paper, {}) == ["Causal inference", "Organisational performance"]


def test_autosave_creates_and_updates_project_manuscript(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    project = store.create_project("Research studio test")
    st.session_state.clear()
    st.session_state["editor"] = "First draft"
    st.session_state["title"] = "Working paper"
    _save_editor(store, project["id"], "editor", "artifact", "title")

    saved = store.get_project(project["id"])
    manuscript = next(row for row in saved["artifacts"] if row["type"] == "manuscript")
    assert manuscript["title"] == "Working paper"
    assert manuscript["payload"]["content"] == "First draft"

    st.session_state["editor"] = "Revised draft"
    _save_editor(store, project["id"], "editor", "artifact", "title")
    saved = store.get_project(project["id"])
    manuscript = next(row for row in saved["artifacts"] if row["type"] == "manuscript")
    assert manuscript["payload"]["content"] == "Revised draft"
    assert manuscript["revisions"][-1]["payload"]["content"] == "First draft"


def test_paper_key_prefers_stable_saved_id():
    assert _paper_key({"id": "saved_123", "doi": "10.1/example"}) == "saved_123"
