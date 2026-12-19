from datetime import date

import pytest

from sycophancy_search.research_studio_features import (
    evidence_citation, markdown_wrap, progress_forecast, record_contribution, save_scratchpad,
)
from sycophancy_search.workspace_store import WorkspaceStore


def test_scratchpad_persists_and_updates_without_duplicate_artifacts(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    project = store.create_project("Notes")
    save_scratchpad(store, project["id"], "First note")
    save_scratchpad(store, project["id"], "Updated note")
    rows = [a for a in store.get_project(project["id"])["artifacts"]
            if a["type"] == "research_scratchpad"]
    assert len(rows) == 1
    assert rows[0]["payload"]["content"] == "Updated note"


def test_contribution_log_requires_contributor_and_action(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace")
    project = store.create_project("Collaboration")
    with pytest.raises(ValueError):
        record_contribution(store, project["id"], "", "Writing")
    item = record_contribution(store, project["id"], "Researcher A", "Writing", "Drafted methods")
    assert item["payload"]["contributor"] == "Researcher A"
    assert item["payload"]["detail"] == "Drafted methods"
    assert item["payload"]["recorded_at"]


def test_progress_forecast_is_transparent_and_counts_deadlines():
    tasks = [
        {"payload": {"status": "done", "due_date": "2026-12-01"}},
        {"payload": {"status": "todo", "due_date": "2026-12-18"}},
        {"payload": {"status": "todo", "due_date": "2026-12-23"}},
        {"payload": {"status": "in_progress"}},
    ]
    result = progress_forecast(tasks, today=date(2026, 12, 19))
    assert result["completion"] == 0.25
    assert result["overdue"] == 1
    assert result["due_within_7_days"] == 1
    assert result["undated_open"] == 1
    assert result["risk"] == "high"
    assert "no duration" in result["basis"]
    assert "dependency" in result["basis"]
    assert "capacity" in result["basis"]


def test_markdown_formatting_controls_and_evidence_citation():
    assert markdown_wrap("Claim", "bold") == "**Claim**"
    assert markdown_wrap("Line one\nLine two", "quote") == "> Line one\n> Line two"
    citation = evidence_citation(
        {"title": "Source PDF"},
        {"page": 4, "evidence_id": "ev-4", "text": "Exact supporting passage."},
    )
    assert "Source PDF, p. 4; evidence ev-4" in citation
    assert "Exact supporting passage." in citation
