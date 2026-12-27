"""Research Workspace layout contract: grouped navigation, honest notes, shared project context."""
from __future__ import annotations

import ast
import hashlib
import shutil
from pathlib import Path

import pytest

from sycophancy_search import workspace_layout as layout
from sycophancy_search.access_control.roles import APP_PAGE_PERMISSIONS

ROOT = Path(__file__).resolve().parents[1]


def _app_pages() -> set[str]:
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    pages = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Compare) and isinstance(node.left, ast.Name) and node.left.id == "page"
                and isinstance(node.comparators[0], ast.Constant)):
            pages.add(node.comparators[0].value)
    return pages


def test_every_app_page_has_a_layout_entry_and_permission():
    pages = _app_pages()
    assert pages == set(layout.PAGE_BY_ID), sorted(pages ^ set(layout.PAGE_BY_ID))
    assert set(layout.PAGE_BY_ID) <= set(APP_PAGE_PERMISSIONS)


def test_page_ids_are_unchanged_and_labels_are_plain_and_unique():
    # Ids are stored in sessions, permissions and nav_<id> keys, so the existing ones stay.
    for legacy in ("New Research", "Research Facets", "Access & Evidence", "Evidence Lab",
                   "Systematic Review", "Projects", "Chats", "Research Map", "Settings", "Access Admin"):
        assert legacy in layout.PAGE_BY_ID
    labels = [p.label for p in layout.PAGES]
    assert len(labels) == len(set(labels))
    assert layout.label_for("Access & Evidence") == "Find & Collect Sources"
    assert layout.label_for("Evidence Lab") == "Extract & Examine Evidence"
    assert layout.label_for("Write") == "Manuscript Workspace"
    assert layout.label_for("Research Map") == "Research Map"
    assert layout.label_for("unknown page") == "unknown page"


def test_research_map_is_separate_from_the_evidence_workflow():
    assert layout.PAGE_BY_ID["Research Map"].group == "Plan & Write"
    evidence = [p.page_id for p in layout.PAGES if p.group == "Evidence workflow"]
    assert evidence == ["Access & Evidence", "Evidence Lab", "Systematic Review"]
    assert tuple(evidence) == layout.EVIDENCE_WORKFLOW


def test_grouped_navigation_keeps_order_and_only_visible_pages():
    groups = layout.grouped_navigation(["Chats", "Research Map", "New Research", "Evidence Lab", "Projects"])
    assert groups == [("Start", ["Projects", "New Research"]), ("Evidence workflow", ["Evidence Lab"]),
                      ("Plan & Write", ["Research Map"]), ("Workspace", ["Chats"])]


def test_sidebar_navigation_hides_pages_opened_from_the_work():
    everything = list(layout.NAV_ORDER)
    groups = dict(layout.sidebar_navigation(everything))
    shown = {pid for members in groups.values() for pid in members}
    assert not shown & set(layout.EVIDENCE_WORKFLOW)            # opened from each paper
    assert not shown & {"Research Map", "Write", "Research Facets"}
    assert groups["Plan & Write"] == ["Plan & Write"]           # one unit
    assert "Evidence workflow" not in groups
    # A role that may open only Research Map still gets the Plan & Write entry.
    assert dict(layout.sidebar_navigation(["New Research", "Research Map"]))["Plan & Write"] == ["Plan & Write"]
    assert "Plan & Write" not in dict(layout.sidebar_navigation(["New Research"]))
    assert layout.grouped_navigation(["Mystery"]) == [("Other", ["Mystery"])]
    assert list(layout.NAV_ORDER)[:2] == ["Projects", "New Research"]
    assert "Access Admin" not in layout.NAV_ORDER  # appended by the access layer


def test_next_step_follows_the_flow_and_skips_hidden_pages():
    everything = set(layout.PAGE_BY_ID)
    assert layout.next_step("New Research", everything) == "Access & Evidence"
    assert layout.next_step("Access & Evidence", everything) == "Systematic Review"
    assert layout.next_step("Research Map", everything) == "Write"
    assert layout.next_step("Write", everything) is None
    assert layout.next_step("Settings", everything) is None
    tester = {"Projects", "New Research", "Access & Evidence", "Systematic Review", "Research Map", "Write"}
    assert layout.next_step("Access & Evidence", tester) == "Systematic Review"


def test_capability_notes_never_claim_validation():
    for page in layout.PAGES:
        assert page.purpose and page.answers and page.limits, page.page_id
        text = " ".join([page.purpose, page.answers, page.limits, layout.readiness_text(page.page_id)]).casefold()
        for overclaim in ("validated by", "scientifically proven", "guaranteed", "verified accurate"):
            assert overclaim not in text, page.page_id
        assert "not live-validated" in layout.readiness_text(page.page_id) or page.readiness == "early"
    assert "verify every claim" in layout.PAGE_BY_ID["Write"].limits


def _project(**extra):
    base = {"id": "project_0123456789ab", "name": "AI sycophancy", "searches": [], "saved_items": [], "artifacts": []}
    base.update(extra)
    return base


def test_project_progress_suggests_the_next_missing_step():
    assert layout.project_progress(None)["suggested_next"] == "Projects"
    assert layout.project_progress(_project())["suggested_next"] == "New Research"
    p = _project(saved_items=[{"title": "A"}])
    assert layout.project_progress(p)["suggested_next"] == "Access & Evidence"
    p["artifacts"].append({"id": "a1", "type": "source_document", "payload": {"sha256": "x", "file_name": "a.pdf"}})
    assert layout.project_progress(p)["suggested_next"] == "Saved Papers"
    p["artifacts"].append({"id": "a2", "type": "claim_assessment", "payload": {}})
    assert layout.project_progress(p)["suggested_next"] == "Research Map"
    progress = layout.project_progress(p, research_map_count=1)
    assert progress["suggested_next"] == "Write"
    assert layout.progress_line(progress) == "1 saved paper · 1 PDF · 1 evidence record · 1 research map"


def test_source_documents_are_deduplicated_by_checksum():
    p = _project(artifacts=[
        {"id": "a1", "type": "source_document", "created_at": "2026-01-01", "payload": {"sha256": "s1", "file_name": "a.pdf"}},
        {"id": "a2", "type": "source_document", "created_at": "2026-01-02", "payload": {"sha256": "s1", "file_name": "a.pdf"}},
        {"id": "a3", "type": "claim_assessment", "payload": {}},
    ])
    docs = layout.source_documents(p)
    assert [d["artifact_id"] for d in docs] == ["a2"]


def test_evidence_inventory_counts_reviewed_only_when_recorded():
    p = _project(artifacts=[
        {"id": "a1", "type": "claim_assessment", "title": "Claim", "created_at": "1", "payload": {}},
        {"id": "a2", "type": "study_level_synthesis", "title": "Synthesis", "created_at": "2",
         "payload": {"review_status": "reviewer_confirmed"}},
        {"id": "a3", "type": "scientific_extraction", "title": "Extraction", "created_at": "3",
         "payload": {"review_status": "not_reviewed"}},
        {"id": "a4", "type": "source_document", "title": "PDF", "payload": {}},
    ])
    rows = layout.evidence_inventory(p)
    assert [(r["title"], r["reviewed"]) for r in rows] == [("Claim", False), ("Synthesis", True), ("Extraction", False)]
    assert rows[0]["review_status"] == "not recorded"


def test_reference_list_and_outline_contain_no_generated_prose():
    p = _project(saved_items=[{"title": "Sycophancy study", "year": 2024, "doi": "10.1/abc"},
                              {"title": "Sycophancy study", "doi": "10.1/ABC"},
                              {"title": "No DOI paper"}])
    refs = layout.reference_list(p)
    assert refs == ["Sycophancy study (2024). https://doi.org/10.1/abc", "No DOI paper"]
    roadmap = {"mode": "Research paper / journal article",
               "steps": [{"order": 1, "title": "Introduction", "purpose": "Background.", "suggested_sources": [{"title": "Sycophancy study"}]}]}
    md = layout.manuscript_outline_markdown(p, roadmap)
    assert md.startswith("# AI sycophancy: Research paper / journal article outline")
    assert "Outline only. No manuscript text has been written." in md
    assert "### 1. Introduction" in md and "- Source: Sycophancy study" in md
    assert "No evidence records saved yet." in md
    assert "1. Sycophancy study (2024). https://doi.org/10.1/abc" in md


# --------------------------------------------------------------------------- saved PDFs reuse

def _store(tmp_path):
    pytest.importorskip("filelock")
    from sycophancy_search.workspace_store import WorkspaceStore
    return WorkspaceStore(tmp_path / "workspace")


PDF = b"%PDF-1.4\n% saved test document\n"


def test_saved_document_can_be_read_back_without_reupload(tmp_path):
    store = _store(tmp_path)
    pid = store.create_project("Reuse")["id"]
    saved = store.save_document(pid, "study a.pdf", PDF, {"page_count": 1})
    name, content = store.read_document_bytes(pid, saved["id"])
    assert name == "study_a.pdf" and content == PDF


def test_saved_document_read_fails_closed(tmp_path):
    store = _store(tmp_path)
    pid = store.create_project("Reuse")["id"]
    other = store.create_project("Other")["id"]
    saved = store.save_document(pid, "a.pdf", PDF, {"page_count": 1})
    with pytest.raises(KeyError):
        store.read_document_bytes(other, saved["id"])  # another project's document
    with pytest.raises(ValueError):
        store.read_document_bytes("../" + pid, saved["id"])
    # Tampered bytes no longer match the recorded checksum.
    stored = store.root / saved["payload"]["stored_path"]
    stored.write_bytes(PDF + b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        store.read_document_bytes(pid, saved["id"])
    # A stored path that escapes the project's document folder is refused.
    project = store.get_project(pid)
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(PDF)
    project["artifacts"][0]["payload"].update(stored_path="../outside.pdf", sha256=hashlib.sha256(PDF).hexdigest())
    store.update_project(project)
    with pytest.raises(ValueError, match="not inside"):
        store.read_document_bytes(pid, saved["id"])


def test_scoped_store_only_reads_its_own_workspace_documents(tmp_path):
    pytest.importorskip("filelock")
    from sycophancy_search.access_control import AccessStore
    from sycophancy_search.access_control.workspace_scope import ResourceRegistry, ScopedWorkspaceStore

    raw = _store(tmp_path)
    accounts = AccessStore(tmp_path / "access")
    alpha = accounts.create_workspace("Alpha")["id"]
    beta = accounts.create_workspace("Beta")["id"]
    registry = ResourceRegistry(accounts)
    scoped_alpha = ScopedWorkspaceStore(raw, registry, alpha)
    scoped_beta = ScopedWorkspaceStore(raw, registry, beta)
    pid = scoped_alpha.create_project("Alpha project")["id"]
    saved = scoped_alpha.save_document(pid, "a.pdf", PDF, {"page_count": 1})
    assert scoped_alpha.read_document_bytes(pid, saved["id"])[1] == PDF
    with pytest.raises(Exception):
        scoped_beta.read_document_bytes(pid, saved["id"])


# --------------------------------------------------------------------------- app integration

def _app(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest
    app_copy = tmp_path / "app.py"
    shutil.copy2(ROOT / "app.py", app_copy)
    shutil.copytree(ROOT / "src", tmp_path / "src")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    return AppTest.from_file(str(app_copy))


def _labels(app):
    return {b.key: b.label for b in app.sidebar.button if (b.key or "").startswith("nav_")}


def test_sidebar_shows_plain_labels_grouped_with_stable_keys(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch).run(timeout=30)
    assert not app.exception
    labels = _labels(app)
    # Evidence tools open from papers; Research Map and Manuscript are views of Plan & Write.
    for hidden in ("nav_Access & Evidence", "nav_Evidence Lab",
                   "nav_Systematic Review", "nav_Write", "nav_Research Map", "nav_Research Facets"):
        assert hidden not in labels
    assert labels["nav_Plan & Write"] == "Plan & Write"
    assert layout.label_for("Evidence Lab") == "Extract & Examine Evidence"
    # ChatGPT-style order: work pages, the project tree, recent chats, then workspace tools.
    assert list(labels) == ["nav_New Research", "nav_Plan & Write", "nav_Projects", "nav_Chats",
                            "nav_Settings", "nav_Plugins", "nav_Trash"]
    assert labels["nav_Chats"] == "Recent"
    # New Research is the one top action; New Chat was removed from the sidebar (user request).
    assert app.sidebar.button[0].key == "nav_New Research"
    assert "New Chat" not in [b.label for b in app.sidebar.button]
    groups = [m.value for m in app.sidebar.markdown]
    assert "**Evidence & Analysis**" not in groups and "**Start**" not in groups
    assert app.session_state["page"] == "New Research"
    assert [t.value for t in app.title] == ["New Research"]


def test_next_step_button_moves_along_the_flow(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch).run(timeout=30)
    app.button(key="next_step_New Research").click().run(timeout=30)
    assert not app.exception
    assert app.session_state["page"] == "Access & Evidence"
    assert [t.value for t in app.title] == ["Find & Collect Sources"]


def _seed_project_with_pdf(tmp_path):
    from sycophancy_search.workspace_store import WorkspaceStore
    store = WorkspaceStore(tmp_path / "data" / "workspace")
    project = store.create_project("Sycophancy")
    store.save_item(project["id"], {"title": "Sycophancy and decisions", "doi": "10.1/sd", "year": 2025})
    store.save_document(project["id"], "saved-study.pdf", PDF, {"page_count": 3})
    return project


def test_evidence_lab_offers_pdfs_saved_in_the_active_project(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    _seed_project_with_pdf(tmp_path)
    app.run(timeout=30)
    app.session_state["page"] = "Evidence Lab"; app.run(timeout=30)
    assert not app.exception
    picker = app.multiselect(key="evidence_lab_saved_documents")
    assert picker.label == "Use PDFs already saved in Sycophancy"
    assert any(option.startswith("saved-study.pdf · 3 pages") for option in picker.options)


def test_manuscript_workspace_holds_the_roadmap_outline_and_references(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    _seed_project_with_pdf(tmp_path)
    app.run(timeout=30)
    app.session_state["page"] = "Write"; app.run(timeout=30)
    assert not app.exception
    # "Write" opens Plan & Write on its Manuscript view (one unit with Research Map).
    assert [t.value for t in app.title] == ["Plan & Write"]
    assert app.session_state["plan_write_view"] == "Manuscript"
    # Planning and drafting are one view: no Manuscript / Plan & outline tabs.
    assert not [t.label for t in app.tabs if t.label in ("Manuscript", "Plan & outline")]
    assert any(m.value == "1. Sycophancy and decisions (2025). https://doi.org/10.1/sd" for m in app.markdown)
    assert [s.label for s in app.selectbox[:2]] == ["Deliverable", "Choose project for this output"]
    # The roadmap formerly on Research Map is still available here, under Planning tools.
    assert any(e.label.startswith("Planning tools") for e in app.expander)
    assert any(m.value == "### Research paper / journal article" for m in app.markdown)


def test_research_map_shows_the_graph_only(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    _seed_project_with_pdf(tmp_path)
    app.run(timeout=30)
    app.session_state["page"] = "Research Map"; app.run(timeout=30)
    assert not app.exception
    assert [t.label for t in app.tabs] == []
    assert [s.value for s in app.subheader if s.value in ("Research graph", "Saved collections")] == ["Research graph"]
    assert not [b for b in app.button if (b.key or "").startswith(("research_map_open_write_", "refresh_project_citations_"))]


def test_saved_papers_holds_the_literature_update_actions(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    _seed_project_with_pdf(tmp_path)
    app.run(timeout=30)
    app.session_state["page"] = "Saved Papers"; app.run(timeout=30)
    assert not app.exception
    assert any(e.label == "Literature updates and citation graph" for e in app.expander)
    assert [b for b in app.button if (b.key or "").startswith("refresh_project_citations_")]
