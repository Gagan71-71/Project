"""Regression coverage for the unified Research Workspace navigation and data lifecycle."""
from __future__ import annotations

import io
import json
import zipfile

import pytest

from sycophancy_search.workspace_store import WorkspaceStore
from sycophancy_search.workspace_exports import chat_export_bytes, project_export_bytes
from sycophancy_search.research_discovery import (
    field_scoped_records, selected_provider_facets, suggested_search_rows, worth_looking_papers,
)


def _store(tmp_path):
    return WorkspaceStore(tmp_path / "workspace")


def test_project_and_chat_lifecycle_is_reversible(tmp_path):
    store = _store(tmp_path)
    project = store.create_project("Original")
    pid = project["id"]
    chat = store.create_chat("Discussion", pid)
    cid = chat["id"]

    store.rename_project(pid, "Renamed")
    store.rename_chat(cid, "Renamed discussion")
    assert store.get_project(pid)["name"] == "Renamed"
    assert store.get_chat(cid)["title"] == "Renamed discussion"

    store.trash_project(pid)
    assert pid not in {row["id"] for row in store.list_projects()}
    assert cid not in {row["id"] for row in store.list_chats()}
    assert {row["id"] for row in store.list_trash()} == {pid}

    store.restore_project(pid)
    assert pid in {row["id"] for row in store.list_projects()}
    assert cid in {row["id"] for row in store.list_chats()}


def test_chat_move_duplicate_and_trash(tmp_path):
    store = _store(tmp_path)
    first = store.create_project("First")["id"]
    second = store.create_project("Second")["id"]
    chat = store.create_chat("Original", first)
    cid = chat["id"]
    store.add_message(cid, "user", "Question")
    store.move_chat(cid, second)
    assert store.get_chat(cid)["project_id"] == second

    clone = store.duplicate_chat(cid)
    assert clone["id"] != cid
    assert clone["messages"] == store.get_chat(cid)["messages"]
    store.trash_chat(cid)
    assert cid not in {row["id"] for row in store.list_chats()}
    store.restore_chat(cid)
    assert cid in {row["id"] for row in store.list_chats()}


def test_project_duplicate_preserves_saved_records_but_gets_new_identity(tmp_path):
    store = _store(tmp_path)
    project = store.create_project("Research")
    pid = project["id"]
    store.save_item(pid, {"title": "Paper", "doi": "10.1234/test", "deliverables": ["Article"]})
    clone = store.duplicate_project(pid)
    assert clone["id"] != pid
    assert clone["name"] == "Research copy"
    assert clone["saved_items"] == store.get_project(pid)["saved_items"]


def test_saved_paper_deliverables_are_deduplicated_and_assignable(tmp_path):
    store = _store(tmp_path)
    pid = store.create_project("Research")["id"]
    project = store.save_item(pid, {"title": "Paper", "doi": "10.1234/test", "deliverables": ["Article"]})
    item_id = project["saved_items"][0]["id"]
    project = store.save_item(pid, {"title": "Paper updated", "doi": "10.1234/test", "deliverables": ["Article", "PPTX"]})
    assert len(project["saved_items"]) == 1
    assert project["saved_items"][0]["title"] == "Paper updated"
    assert project["saved_items"][0]["deliverables"] == ["Article", "PPTX"]
    store.assign_item_deliverable(pid, item_id, "Synthesis")
    assert "Synthesis" in store.get_project(pid)["saved_items"][0]["deliverables"]
    with pytest.raises(ValueError):
        store.assign_item_deliverable(pid, item_id, "Unapproved format")


def test_project_export_formats_and_zip_manifest(tmp_path):
    store = _store(tmp_path)
    project = store.create_project("Research")
    pid = project["id"]
    store.save_item(pid, {"title": "Paper", "doi": "10.1234/test", "year": 2025})
    store.add_project_note(pid, "Decision", "Retain the study.")

    for fmt, suffix in (("json", ".json"), ("markdown", ".md"), ("csv", ".csv"),
                        ("ris", ".ris"), ("bibtex", ".bib"), ("zip", ".zip")):
        data, mime, filename = project_export_bytes(store, pid, fmt)
        assert data and filename.endswith(suffix)
        if fmt == "json":
            assert json.loads(data)["name"] == "Research"
        elif fmt == "zip":
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                assert "project.json" in archive.namelist()
                assert json.loads(archive.read("project.json"))["saved_items"][0]["doi"] == "10.1234/test"


def test_chat_exports_include_notes_and_conversation(tmp_path):
    store = _store(tmp_path)
    pid = store.create_project("Research")["id"]
    chat = store.create_chat("Discussion", pid)
    store.add_message(chat["id"], "user", "What is the evidence?")
    store.add_chat_note(chat["id"], "Follow-up", "Check the methods.")
    for fmt, suffix in (("md", ".md"), ("txt", ".txt"), ("docx", ".docx"), ("pdf", ".pdf"), ("sources_zip", ".zip")):
        data, mime, filename = chat_export_bytes(store, chat["id"], fmt)
        assert data and filename.endswith(suffix)
        if fmt == "sources_zip":
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                markdown = archive.read("chat.md").decode()
                assert "What is the evidence?" in markdown
                assert "Check the methods." in markdown


def test_facet_mapping_and_scoped_search_are_explicit():
    assert selected_provider_facets(["datasets", "patents", "clinical"]) == ["datasets", "patents_ip", "primary_sources"]
    papers = [
        {"title": "Causal inference in health", "abstract": "A study of causal effects.", "relevance_score": 0.8},
        {"title": "Construction procurement", "abstract": "A study of project delivery.", "relevance_score": 0.5},
    ]
    scoped = field_scoped_records(papers, "causal inference", ["article_title", "abstract"])
    assert [row["title"] for row in scoped] == ["Causal inference in health"]
    assert scoped[0]["field_scope_coverage"] == 1.0


def test_worth_looking_requires_explicit_restricted_access_and_direct_relevance():
    papers = [
        {"title": "Candidate", "abstract": "x" * 250, "relevance_band": "direct",
         "relevance_score": 0.9, "discovery_assessment_confidence": 0.92,
         "access_status": "paywalled"},
        {"title": "Unknown access", "abstract": "x" * 250, "relevance_band": "direct",
         "relevance_score": 0.99, "discovery_assessment_confidence": 0.99},
        {"title": "Adjacent", "abstract": "x" * 250, "relevance_band": "adjacent",
         "relevance_score": 0.99, "discovery_assessment_confidence": 0.99,
         "access_status": "paywalled"},
    ]
    rows = worth_looking_papers(papers)
    assert [row["title"] for row in rows] == ["Candidate"]


def test_pri_suggestions_keep_dimension_and_rationale():
    rows = suggested_search_rows({"recommendations": [{
        "label": "Methods", "description": "Compare methods", "rationale": "Coverage is thin",
        "suggested_queries": ["causal inference robustness"],
    }]})
    assert rows[0]["dimension"] == "Methods"
    assert rows[0]["rationale"] == "Coverage is thin"
    assert rows[0]["query"] == "causal inference robustness"


def test_scoped_workspace_lifecycle_cannot_cross_workspace_boundaries(tmp_path):
    from sycophancy_search.access_control import AccessStore
    from sycophancy_search.access_control.workspace_scope import ResourceRegistry, ScopedWorkspaceStore

    raw = _store(tmp_path)
    accounts = AccessStore(tmp_path / "access")
    alpha = accounts.create_workspace("Alpha")["id"]
    beta = accounts.create_workspace("Beta")["id"]
    registry = ResourceRegistry(accounts)
    a = ScopedWorkspaceStore(raw, registry, alpha)
    b = ScopedWorkspaceStore(raw, registry, beta)

    project = a.create_project("Alpha research")
    chat = a.create_chat("Alpha discussion", project["id"])
    assert [row["id"] for row in a.list_projects()] == [project["id"]]
    assert [row["id"] for row in a.list_chats(project_id=project["id"])] == [chat["id"]]
    with pytest.raises(Exception):
        b.rename_project(project["id"], "Cross-workspace rename")
    with pytest.raises(Exception):
        b.rename_chat(chat["id"], "Cross-workspace rename")
    with pytest.raises(Exception):
        b.move_chat(chat["id"], None)

    clone = a.duplicate_project(project["id"])
    assert clone["id"] in {row["id"] for row in a.list_projects()}
    assert clone["id"] not in {row["id"] for row in b.list_projects()}
    a.trash_project(project["id"])
    assert project["id"] in {row["id"] for row in [dict(id=x["id"]) for x in a.list_trash()]}
    assert not b.list_trash()
    a.restore_project(project["id"])
    assert project["id"] in {row["id"] for row in a.list_projects()}
