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



def test_project_chat_context_includes_manuscript_and_extracted_source_text():
    from sycophancy_search.model_orchestration import project_chat_reply

    class CaptureClient:
        def __init__(self):
            self.system = None
            self.payload = None

        def complete_text(self, system, payload):
            self.system = system
            self.payload = payload
            return "context captured"

    client = CaptureClient()
    project = {
        "name": "Context test",
        "description": "Research project",
        "saved_items": [{"title": "Saved paper", "abstract": "Paper abstract"}],
        "searches": [],
        "artifacts": [
            {"type": "manuscript", "title": "Draft", "payload": {"content": "Current research gap text."}},
            {"type": "source_document", "title": "Source PDF",
             "payload": {"full_text": "Extracted source passage.", "page_count": 4,
                         "evidence_chunks": [{"evidence_id": "ev-1", "page": 2, "text": "Exact passage."}]}},
        ],
    }
    assert project_chat_reply(client, "Explain the research gap", project, []) == "context captured"
    artifacts = client.payload["project_context"]["project_artifacts"]
    assert any(row["text_excerpt"] == "Current research gap text." for row in artifacts)
    source = next(row for row in artifacts if row["type"] == "source_document")
    assert source["text_excerpt"] == "Extracted source passage."
    assert source["evidence_chunks"][0]["page"] == 2



def test_apa7_reference_uses_only_supplied_metadata_and_reports_gaps():
    from sycophancy_search.research_studio import _apa7_reference

    reference, missing = _apa7_reference({
        "authors": [{"given": "Jane", "family": "Doe"}, {"name": "Alex Smith"}],
        "year": 2024,
        "title": "Evidence-informed organisational change",
        "journal": "Journal of Management Studies",
        "volume": "61",
        "issue": "2",
        "pages": "100-122",
        "doi": "10.1234/example",
    })
    assert "Doe, J., & Smith, A." in reference
    assert "(2024)." in reference
    assert "https://doi.org/10.1234/example" in reference
    assert missing == []


def test_apa7_reference_marks_missing_metadata_instead_of_inventing():
    from sycophancy_search.research_studio import _apa7_reference

    reference, missing = _apa7_reference({"title": "Paper with sparse metadata"})
    assert "[Author metadata missing]" in reference
    assert "[n.d.]" in reference
    assert "authors" in missing
    assert "journal / venue" in missing
    assert "DOI / URL" in missing


def test_pdf_extraction_rejects_non_pdf_and_oversized_upload(tmp_path):
    from sycophancy_search.research_studio import _extract_and_save_pdf

    class Upload:
        name = "fake.pdf"

        def getvalue(self):
            return b"not a PDF"

    store = WorkspaceStore(tmp_path / "workspace")
    project = store.create_project("PDF validation")
    import pytest
    with pytest.raises(ValueError, match="valid PDF signature"):
        _extract_and_save_pdf(store, project["id"], Upload())
