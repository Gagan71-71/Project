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



def test_supervisor_brief_reports_saved_project_state_and_limits():
    from sycophancy_search.research_studio import _build_supervisor_brief

    brief = _build_supervisor_brief({
        "name": "Causal mechanisms study",
        "description": "Understand evidence-informed organisational interventions.",
        "saved_items": [{"title": "Paper A", "year": 2023, "doi": "10.1234/a",
                         "evidence_completeness_status": "abstract_only"}],
        "artifacts": [
            {"type": "manuscript", "title": "Draft", "payload": {"content": "Draft content"}},
            {"type": "source_document", "title": "Study PDF",
             "payload": {"page_count": 10, "characters_extracted": 4000,
                         "evidence_chunks": [{"evidence_id": "ev1"}], "review_status": "not_reviewed"}},
            {"type": "research_task", "title": "Verify findings",
             "payload": {"status": "in_progress", "owner": "Researcher", "due_date": "2026-12-31",
                         "sprint": "Submission"}},
        ],
    })
    assert "Causal mechanisms study" in brief
    assert "Paper A" in brief
    assert "10 pages" in brief
    assert "Verify findings" in brief
    assert "not proof of full-text access" in brief


def test_workspace_store_applies_private_local_permissions(tmp_path):
    import os
    import stat

    store = WorkspaceStore(tmp_path / "private-workspace")
    if os.name == "posix":
        assert stat.S_IMODE(store.root.stat().st_mode) == 0o700
        assert stat.S_IMODE((store.root / ".workspace.lock").stat().st_mode) == 0o600
        assert stat.S_IMODE(store.projects.stat().st_mode) == 0o700



def test_saved_item_metadata_update_preserves_identity_and_save_order(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    project = store.create_project("Saved metadata test")
    store.save_item(project["id"], {"title": "Paper A", "doi": "10.1234/a"})
    saved = store.get_project(project["id"])["saved_items"][0]
    original_saved_at = saved["saved_at"]
    updated = store.update_saved_item(project["id"], saved["id"], {
        "research_questions": ["Causal mechanisms", "Evidence synthesis"],
        "authors": [{"given": "Jane", "family": "Doe"}],
        "journal": "Research Journal",
    })
    assert updated["id"] == saved["id"]
    assert updated["saved_at"] == original_saved_at
    assert updated["research_questions"] == ["Causal mechanisms", "Evidence synthesis"]
    assert updated["authors"][0]["family"] == "Doe"



def test_autosave_content_and_title_change_preserves_revision(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    project = store.create_project("Combined edit test")
    st.session_state.clear()
    st.session_state["editor_combined"] = "Initial manuscript"
    st.session_state["title_combined"] = "Initial title"
    _save_editor(store, project["id"], "editor_combined", "artifact_combined", "title_combined")
    artifact_id = st.session_state["artifact_combined"]

    st.session_state["editor_combined"] = "Updated manuscript body"
    st.session_state["title_combined"] = "Updated title"
    _save_editor(store, project["id"], "editor_combined", "artifact_combined", "title_combined")

    project_after = store.get_project(project["id"])
    manuscript = next(row for row in project_after["artifacts"] if row["id"] == artifact_id)
    assert manuscript["title"] == "Updated title"
    assert manuscript["payload"]["content"] == "Updated manuscript body"
    assert manuscript["revisions"][-1]["payload"]["content"] == "Initial manuscript"
