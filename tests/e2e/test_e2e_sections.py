"""Functional E2E checks for each of the eight Research Workspace sections.

Every test drives the real Streamlit app in a browser and verifies an outcome
(state change, persisted file, downloaded content or explicit validation
message), not merely that a control is visible. All checks are offline:
scholarly providers and model endpoints are never called.
"""
from __future__ import annotations

import io
import json
import re
import zipfile

from e2e_support import (
    open_claim_check,
    LABELS, SECTIONS, active_section, alert, enter_text, assert_no_app_exception, click, create_project, download, expand, go,
    load_projects, open_app, open_project_and_export, selected_value, send_chat, set_checkbox, sha256_file, timed, upload, wait_idle, write_pdf,
)


def test_startup_and_navigation_across_all_eight_sections(page, server, diagnostics):
    with timed("first render", diagnostics.steps):
        open_app(page, server.base_url)
    assert active_section(page) == "New Research"
    for label, heading in list(SECTIONS[1:]) + [SECTIONS[0]]:
        with timed(f"navigate {label}", diagnostics.steps):
            go(page, label)
        if LABELS[label]:  # a sidebar section is highlighted when open
            assert active_section(page) == LABELS[label], f"{label} navigation did not change the active section"
        else:  # reached through the work; its heading is shown instead
            assert page.get_by_role("heading", name=heading, exact=True).is_visible(), label
        assert_no_app_exception(page)
    # A full reload starts a new session at the default section; it must render cleanly.
    page.reload(wait_until="domcontentloaded")
    page.get_by_role("heading", name="New Research", exact=True).wait_for()
    assert active_section(page) == "New Research"


def test_new_research_rejects_an_empty_query_without_calling_providers(page, server, diagnostics):
    open_app(page, server.base_url)
    click(page, "Search literature")
    alert(page, "warning", "Enter a research question or search terms before searching.")
    assert page.get_by_role("heading", name="Search results").count() == 0
    assert not any("openalex" in r["url"] or "crossref" in r["url"] for r in diagnostics.request_failures)


def test_projects_create_validate_reject_duplicates_and_export_empty_project(page, server, tmp_path):
    open_app(page, server.base_url)
    go(page, "Projects")
    click(page, "Create project")
    alert(page, "error", "Project name is required")
    assert load_projects(server.workspace) == []

    create_project(page, "Empty E2E Project", "No artefacts yet")
    projects = load_projects(server.workspace)
    assert [p["name"] for p in projects] == ["Empty E2E Project"]

    # Duplicate action: same name (different case) must not create a second project.
    enter_text(page, "Project name", "empty e2e project")
    click(page, "Create project")
    alert(page, "error", "A project with this name already exists")
    assert len(load_projects(server.workspace)) == 1

    exported = open_project_and_export(page, "Empty E2E Project", tmp_path / "empty.json")
    assert exported["id"] == projects[0]["id"]
    assert exported["artifacts"] == [] and exported["searches"] == [] and exported["saved_items"] == []
    # The sidebar picker reflects the persisted project.
    assert selected_value(page, "Active project") == "Empty E2E Project"


def test_access_and_evidence_multi_document_analysis_persists_documents(page, server, tmp_path):
    pdf_a = write_pdf(tmp_path / "study-a.pdf", title="Study A", pages=2)
    pdf_b = write_pdf(tmp_path / "study-b.pdf", title="Study B", pages=1,
                      passage="An unrelated passage about volcanic soil chemistry.")
    open_app(page, server.base_url)
    create_project(page, "Collection Project")
    go(page, "Access & Evidence")
    page.get_by_role("tab", name="Multi-document evidence extraction").click()
    wait_idle(page)
    upload(page, "Upload research PDFs", pdf_a, pdf_b)
    enter_text(page, "What should be found across these documents?", "sycophancy measurement result")
    set_checkbox(page, "Attempt OCR on sparse scanned pages", False)
    click(page, "Analyse document collection")
    alert(page, "success", "Saved 2 source PDFs and the evidence report to the selected project.")
    metrics = page.get_by_test_id("stMetric")
    assert metrics.filter(has_text="Documents").get_by_test_id("stMetricValue").inner_text() == "2"
    assert int(metrics.filter(has_text="Candidate passages").get_by_test_id("stMetricValue").inner_text()) >= 3

    report_path = download(page, "Download evidence register and coverage report", tmp_path / "report.json")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["documents_processed"] == 2
    assert {d["sha256"] for d in report["documents"]} == {sha256_file(pdf_a), sha256_file(pdf_b)}
    assert all(c["page"] >= 1 for d in report["documents"] for c in d["candidate_passages"])

    project = load_projects(server.workspace)[0]
    stored = {a["payload"]["sha256"] for a in project["artifacts"] if a["type"] == "source_document"}
    assert stored == {sha256_file(pdf_a), sha256_file(pdf_b)}
    for artifact in project["artifacts"]:
        if artifact["type"] == "source_document":
            on_disk = server.workspace / artifact["payload"]["stored_path"]
            assert sha256_file(on_disk) == artifact["payload"]["sha256"]
    assert any(a["type"] == "multi_document_evidence_report" for a in project["artifacts"])


def test_evidence_lab_claim_assessment_abstains_without_a_model(page, server, tmp_path):
    open_app(page, server.base_url)
    create_project(page, "Claims Project")
    open_claim_check(page)
    enter_text(page, "Research claim", "Language models agree with incorrect users")
    enter_text(page, "Evidence passages as JSON", json.dumps([
        {"evidence_id": "E1", "paper_id": "P1", "title": "Paper", "page": 4,
         "text": "Models agreed with incorrect users in most trials."},
        {"evidence_id": "E2", "paper_id": "P2", "title": "Paper", "text": "Paper"},
    ]))
    click(page, "Assess claim")
    assert_no_app_exception(page)
    page.get_by_text("insufficient_evidence").first.wait_for()
    result = json.loads(download(page, "Download claim assessment", tmp_path / "claim.json").read_text(encoding="utf-8"))
    assert result["verdict"] == "insufficient_evidence" and result["abstained"] is True
    assert result["mode"] == "candidate_retrieval_only"
    assert [c["evidence_id"] for c in result["candidates"]] == ["E1", "E2"] or "E1" in {
        c["evidence_id"] for c in result["candidates"]}
    click(page, "Save claim assessment")
    alert(page, "success", "Claim assessment saved to the project.")
    saved = [a for a in load_projects(server.workspace)[0]["artifacts"] if a["type"] == "claim_assessment"]
    assert len(saved) == 1 and saved[0]["payload"]["verdict"] == "insufficient_evidence"


def test_evidence_lab_rejects_malformed_evidence_json(page, server):
    open_app(page, server.base_url)
    open_claim_check(page)
    enter_text(page, "Research claim", "Any claim")
    enter_text(page, "Evidence passages as JSON", '{"not": "a list"}')
    click(page, "Assess claim")
    alert(page, "error", "Evidence JSON must be a list of passage objects.")
    enter_text(page, "Evidence passages as JSON", "[not json")
    click(page, "Assess claim")
    alert(page, "error", "JSONDecodeError")


def test_systematic_review_deduplication_and_prisma_reconciliation(page, server, tmp_path):
    records = tmp_path / "records.csv"
    records.write_text("title,doi\nPaper One,10.1234/one\nPaper One,https://doi.org/10.1234/ONE\n"
                       "Paper Two,10.1234/two\n", encoding="utf-8")
    open_app(page, server.base_url)
    create_project(page, "Review Project")
    go(page, "Systematic Review")
    expand(page, "2. Import records and deduplicate")
    upload(page, "Records CSV (title, DOI and metadata columns)", records)
    click(page, "Deduplicate records")
    page.get_by_text("Identified 3 · unique 2 · duplicates removed 1").wait_for()

    expand(page, "5. PRISMA-style flow reconciliation")
    for label, value in (("Records identified", 10), ("Duplicates removed", 2), ("Records screened", 8),
                         ("Records excluded", 5), ("Reports sought", 3), ("Reports not retrieved", 0),
                         ("Reports assessed", 3), ("Full-text reports excluded", 1), ("Studies included", 2)):
        field = page.get_by_label(label, exact=True)
        field.fill(str(value)); field.press("Enter"); wait_idle(page)
    click(page, "Check PRISMA-style arithmetic")
    alert(page, "success", "All arithmetic reconciles.")

    field = page.get_by_label("Studies included", exact=True)
    field.fill("5"); field.press("Enter"); wait_idle(page)
    click(page, "Check PRISMA-style arithmetic")
    alert(page, "error", "Flow does not reconcile")

    kinds = [a["type"] for a in load_projects(server.workspace)[0]["artifacts"]]
    assert kinds.count("systematic_review_deduplication") == 1
    assert kinds.count("prisma_flow_audit") == 2


def test_chats_create_and_persist_notes_across_restart(page, context, server):
    open_app(page, server.base_url)
    create_project(page, "Chat Project")
    go(page, "Chats")
    enter_text(page, "New chat title", "Unlinked notes")
    click(page, "Create chat")
    send_chat(page, "First research note")
    page.get_by_text("This chat is not linked to a project.").wait_for()

    enter_text(page, "New chat title", "Linked chat")
    page.get_by_test_id("stForm").filter(has_text="Link to project").get_by_test_id("stSelectbox").click()
    page.get_by_role("option", name="Chat Project").click()
    click(page, "Create chat")
    send_chat(page, "Question needing a model")
    page.get_by_text(re.compile(r"AI reply was not generated: ModelConfigurationError")).wait_for()

    page.close()
    server.restart()
    fresh = context.new_page()
    open_app(fresh, server.base_url)
    go(fresh, "Chats")
    fresh.get_by_test_id("stMainBlockContainer").get_by_text("Question needing a model").wait_for()
    # The app renames a chat to its first user message.
    chats = {c["messages"][0]["content"]: c for c in
             (json.loads(p.read_text(encoding="utf-8")) for p in (server.workspace / "chats").glob("*.json"))}
    assert set(chats) == {"First research note", "Question needing a model"}
    assert [m["role"] for m in chats["First research note"]["messages"]] == ["user", "system"]
    assert chats["First research note"]["project_id"] is None
    assert chats["Question needing a model"]["project_id"] == load_projects(server.workspace)[0]["id"]
    assert [m["role"] for m in chats["Question needing a model"]["messages"]] == ["user", "system"]


def test_research_map_create_edit_export_and_persist_inside_workspace(context, server, tmp_path):
    import sys
    from e2e_support import REPO_ROOT
    sys.path.insert(0, str(REPO_ROOT / "src"))
    from sycophancy_search.workspace_store import WorkspaceStore

    # Test setup: a saved paper normally comes from a live provider search.
    store = WorkspaceStore(server.workspace)
    project = store.create_project("Map Project")
    store.save_item(project["id"], {"title": "Seed paper on sycophancy", "doi": "10.1234/seed"})
    repo_maps = REPO_ROOT / "data" / "workspace" / "research_maps"
    repo_maps_before = sorted(p.name for p in repo_maps.glob("*")) if repo_maps.exists() else []

    server.start()
    page = context.new_page()
    open_app(page, server.base_url)
    go(page, "Research Map")
    page.get_by_role("heading", name="Research graph").wait_for()
    wait_idle(page)
    click(page, "Create research map")
    alert(page, "success", "Research map created and saved.")
    page.get_by_text(re.compile(r"· 1 boxes")).wait_for()
    page.get_by_text("A topic or question", exact=True).click()
    wait_idle(page)
    # "Name" also labels the Edit tab's box, so fill the Add tab's own field.
    name_box = page.locator(".st-key-rg_topic_name_0 input")
    name_box.fill("Mechanisms of agreement")
    name_box.press("Enter")
    wait_idle(page)
    click(page, "Add to map")
    # The app reruns immediately after saving, so assert the persisted outcome.
    page.get_by_text(re.compile(r"· 2 boxes")).wait_for()

    exported = json.loads(download(page, "Export research map JSON", tmp_path / "map.json").read_text(encoding="utf-8"))
    titles = {n["title"] for n in exported["nodes"].values()} if isinstance(exported["nodes"], dict) else {
        n["title"] for n in exported["nodes"]}
    assert {"Seed paper on sycophancy", "Mechanisms of agreement"} <= titles

    map_dir = server.workdir / "data" / "workspace" / "research_maps" / project["id"]
    assert any(map_dir.glob("*.json")), "research map was not persisted beside the workspace"
    after = sorted(p.name for p in repo_maps.glob("*")) if repo_maps.exists() else []
    assert after == repo_maps_before, "research map was written into the repository, not the app workspace"

    page.close()
    server.restart()
    fresh = context.new_page()
    open_app(fresh, server.base_url)
    go(fresh, "Research Map")
    fresh.get_by_role("heading", name="Research graph").wait_for()
    wait_idle(fresh)
    fresh.get_by_text(re.compile(r"· 2 boxes")).first.wait_for()
    assert "Seed paper on sycophancy · created" in selected_value(fresh, "Choose a map")


def test_settings_reports_offline_model_status_and_produces_a_valid_backup(page, server, tmp_path):
    open_app(page, server.base_url)
    create_project(page, "Settings Project")
    go(page, "Settings")
    page.get_by_text("Not configured").wait_for()
    backup = download(page, "Download complete workspace backup", tmp_path / "backup.zip")
    with zipfile.ZipFile(io.BytesIO(backup.read_bytes())) as archive:
        assert archive.testzip() is None
        names = archive.namelist()
    project_id = load_projects(server.workspace)[0]["id"]
    assert f"projects/{project_id}.json" in names
    assert page.get_by_role("button", name="Restore workspace backup").is_disabled()


def test_research_facets_reports_blocked_providers_and_invents_no_results(page, server, diagnostics):
    """Offline, every provider must show why it was not searched; nothing is shown as zero results."""
    open_app(page, server.base_url)
    go(page, "Research Facets")
    click(page, "Search facets")
    alert(page, "warning", "Enter a research question before searching.")
    enter_text(page, "Research question or keywords", "continuous glucose monitoring")
    click(page, "Search facets", timeout_ms=120_000)
    assert_no_app_exception(page)
    table = page.get_by_test_id("stTable")
    table.first.wait_for(timeout=30_000)
    text = table.first.inner_text()
    assert "blocked_egress_not_configured" in text
    # PatentsView is paused upstream (USPTO, 2026-03-20), so it is reported as
    # paused before any credential or network check.
    assert "provider_paused" in text
    # Its replacement, the USPTO Open Data Portal, needs USPTO_ODP_API_KEY; the
    # E2E runner has none, so it is blocked before any request.
    assert "USPTO Open Data Portal" in text and "blocked_missing_credential" in text
    assert "zero_results" not in text and "success" not in text
    for label in ("Articles", "Datasets", "Journals", "Patents / IP", "Verifiable primary sources"):
        alert(page, "warning", f"{label}: no provider could be searched")
    alert(page, "info", "No results from the providers that could be searched.")
    provider_hosts = ("datacite", "zenodo", "doaj", "patentsview", "uspto", "federalregister", "clinicaltrials",
                      "courtlistener", "openalex", "crossref")
    assert not any(h in r["url"] for r in diagnostics.request_failures for h in provider_hosts)
