import json
from sycophancy_search.workspace_store import WorkspaceStore
from sycophancy_search.roadmap import MODES, build_roadmap

def test_project_search_pri_iasr_and_saved_paper_persist(tmp_path):
    store=WorkspaceStore(tmp_path)
    p=store.create_project("Sycophancy","Research project")
    store.add_search(p["id"],"LLM sycophancy measurement",{"papers":[{"title":"A"}]},pri={"recommendations":[{"label":"Methods"}]},iasr={"results":[{"title":"A"}]})
    store.save_item(p["id"],{"title":"A paper","doi":"10.1/test","tags":["methods"]})
    reopened=WorkspaceStore(tmp_path).get_project(p["id"])
    assert len(reopened["searches"])==1
    assert reopened["searches"][0]["pri"] is not None
    assert reopened["searches"][0]["iasr"] is not None
    assert reopened["saved_items"][0]["title"]=="A paper"

def test_chat_persists_and_links_project(tmp_path):
    store=WorkspaceStore(tmp_path); p=store.create_project("P")
    c=store.create_chat("Discussion",p["id"]); store.add_message(c["id"],"user","Check methods")
    reopened=WorkspaceStore(tmp_path).get_chat(c["id"])
    assert reopened["project_id"]==p["id"]
    assert reopened["messages"][0]["content"]=="Check methods"

def test_all_roadmap_modes_generate_ordered_steps(tmp_path):
    store=WorkspaceStore(tmp_path); p=store.create_project("P")
    store.add_search(p["id"],"methods and dataset in AI studies",{"papers":[]})
    store.save_item(p["id"],{"title":"Dataset methods paper","tags":["methods"]})
    project=store.get_project(p["id"])
    assert len(MODES)>=9
    for mode in MODES:
        plan=build_roadmap(mode,project)
        assert plan["mode"]==mode and plan["steps"]
        assert [x["order"] for x in plan["steps"]]==list(range(1,len(plan["steps"])+1))
        assert sum(len(x["suggested_searches"]) for x in plan["steps"])==1
        assert sum(len(x["suggested_sources"]) for x in plan["steps"])==1

def test_roadmap_rejects_unknown_mode():
    try: build_roadmap("magic",{})
    except ValueError: pass
    else: raise AssertionError("unknown roadmap mode accepted")

def test_roadmap_uses_persisted_pri_and_iasr_context(tmp_path):
    store=WorkspaceStore(tmp_path); p=store.create_project("Context project")
    store.add_search(p["id"],"AI sycophancy",{"papers":[]},
        pri={"recommendations":[{"label":"Measurement gap","description":"Compare evaluation measures","suggested_queries":["measurement benchmark"]}]},
        iasr={"results":[{"title":"Study on position change","advanced_alignment_score":81.5,"advanced_alignment_report":{"evaluations":[{"interpretation":"pushback"}]}}]})
    plan=build_roadmap("Research paper / journal article",store.get_project(p["id"]))
    assert plan["generated_from"]["pri_run_count"]==1
    assert plan["generated_from"]["iasr_run_count"]==1
    assert plan["pri_context_count"]==1 and plan["iasr_context_count"]==1
    assert any(step.get("pri_directions") for step in plan["steps"])
    assert any(step.get("iasr_interpretations") for step in plan["steps"])


def test_workspace_store_persists_analysis_artifacts(tmp_path):
    from sycophancy_search.workspace_store import WorkspaceStore
    store = WorkspaceStore(tmp_path)
    project = store.create_project('Evidence project')
    artifact = store.add_artifact(project['id'], 'claim_assessment', 'Claim A', {'verdict': 'mixed'}, ['E1'])
    loaded = store.get_project(project['id'])
    assert loaded['artifacts'][0]['id'] == artifact['id']
    assert loaded['artifacts'][0]['payload']['verdict'] == 'mixed'
    assert loaded['events'][-1]['type'] == 'artifact_saved'


def test_document_pdf_and_extraction_persist_with_provenance_and_revisions(tmp_path):
    store=WorkspaceStore(tmp_path); project=store.create_project("Document project")
    extraction={"page_count":1,"characters_extracted":14,"full_text":"[Page 1] evidence","pages":[{"page":1,"text":"evidence"}],"ocr_pages":[]}
    artifact=store.save_document(project["id"],"paper.pdf",b"%PDF-fake",extraction,[{"evidence_id":"E1","page":1,"text":"evidence"}])
    loaded=store.get_project(project["id"])
    saved=loaded["artifacts"][0]
    assert saved["payload"]["pages"][0]["page"]==1
    assert saved["payload"]["evidence_chunks"][0]["evidence_id"]=="E1"
    assert (tmp_path/saved["payload"]["stored_path"]).read_bytes()==b"%PDF-fake"
    store.add_review_correction(project["id"],artifact["id"],{"field":"claim","original":"A","corrected":"B","reviewer":"human"})
    revised=store.get_project(project["id"])["artifacts"][0]
    assert revised["payload"]["review_status"]=="reviewed_with_corrections"
    assert revised["revisions"] and revised["payload"]["review_corrections"][0]["corrected"]=="B"


def test_monitor_snapshot_persists_and_detects_additions_changes_and_removals(tmp_path):
    store=WorkspaceStore(tmp_path)
    first=store.save_monitor_snapshot("project_demo", [
        {"doi":"10.1/a","title":"A","year":2020},
        {"doi":"10.1/b","title":"B","year":2021},
    ])
    assert len(first["new_records"])==2
    second=WorkspaceStore(tmp_path).save_monitor_snapshot("project_demo", [
        {"doi":"10.1/a","title":"A corrected","year":2020,"is_retracted":True},
        {"doi":"10.1/c","title":"C","year":2024},
    ])
    assert len(second["new_records"])==1
    assert len(second["removed_record_ids"])==1
    assert len(second["changed_records"])==1
    assert len(second["retraction_or_correction_flags"])==1


def test_roadmap_markdown_and_pdf_exports_are_nonempty_and_include_provenance():
    from sycophancy_search.roadmap_export import roadmap_markdown, roadmap_pdf
    roadmap={"mode":"Research paper / journal article","project_name":"Demo",
        "generated_from":{"search_count":2,"saved_item_count":1,"pri_run_count":1,"iasr_run_count":1},
        "steps":[{"order":1,"title":"Question","purpose":"Define scope.","suggested_searches":[{"query":"AI evaluation"}],"suggested_sources":[{"title":"Paper A","doi":"10.1/a"}]}],
        "limitations":["Review source placement."]}
    md=roadmap_markdown(roadmap); pdf=roadmap_pdf(roadmap)
    assert "AI evaluation" in md and "10.1/a" in md
    assert pdf.startswith(b"%PDF") and len(pdf)>500


def test_workspace_backup_restore_roundtrip_and_safe_path_rejection(tmp_path):
    import io, zipfile, pytest
    source=WorkspaceStore(tmp_path/"source")
    project=source.create_project("Backup project")
    source.add_artifact(project["id"],"note","A note",{"text":"recover me"})
    backup=source.create_backup()
    restored=WorkspaceStore(tmp_path/"restored")
    result=restored.restore_backup(backup)
    assert result["restored_files"] >= 1
    assert restored.list_projects()[0]["name"] == "Backup project"
    assert restored.get_project(project["id"])["artifacts"][0]["payload"]["text"] == "recover me"
    malicious=io.BytesIO()
    with zipfile.ZipFile(malicious,"w") as archive: archive.writestr("../escape.txt","bad")
    with pytest.raises(ValueError): restored.restore_backup(malicious.getvalue())

def test_workspace_restore_rejects_corrupt_archive_before_writing_any_file(tmp_path):
    import io, zipfile, pytest
    store=WorkspaceStore(tmp_path/"workspace")
    archive_bytes=io.BytesIO()
    with zipfile.ZipFile(archive_bytes,"w") as archive:
        archive.writestr("projects/valid.json",b"valid payload")
        archive.writestr("projects/corrupt.json",b"UNIQUE_CORRUPTION_MARKER")
    damaged=bytearray(archive_bytes.getvalue())
    offset=damaged.index(b"UNIQUE_CORRUPTION_MARKER")
    damaged[offset]^=1
    with pytest.raises(ValueError,match="CRC check"):
        store.restore_backup(bytes(damaged))
    assert not (store.projects/"valid.json").exists()
    assert not (store.projects/"corrupt.json").exists()

def test_workspace_restore_rejects_duplicate_and_nonportable_paths_before_writing(tmp_path):
    import io, zipfile, pytest, warnings
    store=WorkspaceStore(tmp_path/"workspace")
    for entries in (
        [("projects/same.json",b"one"),("projects/same.json",b"two")],
        [("projects\\same.json",b"one")],
    ):
        archive_bytes=io.BytesIO()
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore",message="Duplicate name:.*",category=UserWarning)
            with zipfile.ZipFile(archive_bytes,"w") as archive:
                for name,payload in entries: archive.writestr(name,payload)
        with pytest.raises(ValueError): store.restore_backup(archive_bytes.getvalue())
        assert not (store.projects/"same.json").exists()

def test_workspace_restore_rejects_cross_platform_path_collisions_and_file_ancestors(tmp_path):
    import io, zipfile, pytest
    store=WorkspaceStore(tmp_path/"workspace")
    cases=(
        [("projects/Record.json",b"one"),("projects/record.json",b"two")],
        [("projects/caf\u00e9.json",b"one"),("projects/cafe\u0301.json",b"two")],
        [("projects/parent",b"file"),("projects/parent/child.json",b"child")],
        [("projects/CON.txt",b"reserved")],
    )
    for entries in cases:
        archive_bytes=io.BytesIO()
        with zipfile.ZipFile(archive_bytes,"w") as archive:
            for name,payload in entries: archive.writestr(name,payload)
        with pytest.raises(ValueError): store.restore_backup(archive_bytes.getvalue())
    assert not (store.projects/"Record.json").exists()
    assert not (store.projects/"record.json").exists()
    assert not (store.projects/"café.json").exists()
    assert not (store.projects/"parent").exists()

def test_workspace_restore_preflights_existing_parent_conflicts_before_writing(tmp_path):
    import io, zipfile, pytest
    store=WorkspaceStore(tmp_path/"workspace")
    (store.projects/"blocker").write_text("existing file")
    archive_bytes=io.BytesIO()
    with zipfile.ZipFile(archive_bytes,"w") as archive:
        archive.writestr("projects/valid.json",b"valid")
        archive.writestr("projects/blocker/child.json",b"cannot be placed")
    with pytest.raises(ValueError,match="parent conflicts"):
        store.restore_backup(archive_bytes.getvalue())
    assert not (store.projects/"valid.json").exists()

def test_workspace_backup_refuses_symlinks_that_escape_the_workspace(tmp_path):
    import pytest
    store=WorkspaceStore(tmp_path/"workspace")
    outside=tmp_path/"outside-secret.txt"
    outside.write_text("must not be included")
    (store.projects/"linked-secret.txt").symlink_to(outside)
    with pytest.raises(ValueError,match="does not include symlinks"):
        store.create_backup()


def test_workspace_store_rejects_path_traversal_ids(tmp_path):
    import pytest
    store = WorkspaceStore(tmp_path / "workspace")
    outside = tmp_path / "outside.json"
    outside.write_text('{"secret":"must not be readable"}', encoding="utf-8")
    for malicious in ("../../outside", "../outside", "/tmp/outside", "project_../../outside"):
        with pytest.raises(ValueError):
            store.get_project(malicious)
        with pytest.raises(ValueError):
            store.get_chat(malicious)
        with pytest.raises(ValueError):
            store.save_document(malicious, "paper.pdf", b"pdf", {})
    assert outside.read_text(encoding="utf-8") == '{"secret":"must not be readable"}'


def test_workspace_store_requires_existing_project_for_linked_chat(tmp_path):
    import pytest
    store = WorkspaceStore(tmp_path / "workspace")
    with pytest.raises(ValueError):
        store.create_chat("bad link", "../../outside")
    with pytest.raises(FileNotFoundError):
        store.create_chat("missing project", "project_000000000000")

def test_roadmap_tolerates_null_and_non_string_saved_tags():
    saved=[{"id":"a","title":"A","tags":None},{"id":"b","title":"B","tags":["gap",None,3]},{"id":"c","title":"C","tags":"method"}]
    plan=build_roadmap(list(MODES)[0],{"saved_items":saved})
    placed={src["id"]:step["title"].lower() for step in plan["steps"] for src in step["suggested_sources"]}
    assert set(placed)=={"a","b","c"}
    assert "method" in placed["c"]
