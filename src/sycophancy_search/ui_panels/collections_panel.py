"""Saved Research Collections in the app: create, organise, open, edit, recover and delete (issue #213)."""
from __future__ import annotations

from typing import Any, Iterable
import json
import uuid

import streamlit as st

from ..collection_analysis import analyse_collection, collection_digest
from ..collection_exports import (audio_engine, build_report, export, narration, render_audio)
from ..saved_collections import (SavedCollectionStore, describe_record, project_collections, record_from_item,
                                 record_from_paper)

FACET_LABELS = {"articles": "Articles", "datasets": "Datasets", "journals": "Journals", "patents_ip": "Patents / IP",
                "primary_sources": "Primary sources", "unspecified": "Facet not recorded"}
NEW = "Create a new collection"


def _notice(kind: str, text: str) -> None:
    """Keep a message across the rerun that follows a change."""
    st.session_state["collections_notice"] = (kind, text)


def _show_notice() -> None:
    kind, text = st.session_state.pop("collections_notice", (None, None))
    if kind:
        {"success": st.success, "error": st.error, "info": st.info}[kind](text)


def _labels(rows: list[dict[str, Any]]) -> dict[str, str]:
    return {f"{r['name']} · {r['id'][-6:]}": r["id"] for r in rows}


def outcome_text(result: dict[str, Any]) -> str:
    parts = [f"Added {len(result['added'])} record(s)."]
    if result["skipped_existing"]:
        parts.append(f"{len(result['skipped_existing'])} already saved.")
    if result["same_work"]:
        parts.append(f"{len(result['same_work'])} matched a saved record by DOI or PMID; their source details were kept with it.")
    return " ".join(parts)


def save_records(store: SavedCollectionStore, destination: str, new_name: str, records: Iterable[dict[str, Any]],
                 labels: dict[str, str], request_id: str | None = None) -> dict[str, Any]:
    records = list(records)
    if destination == NEW:
        target = store.create(new_name, request_id=request_id)["id"]
    else:
        target = labels[destination]
    return store.add_records(target, records)


def render_save_results(workspace_root: Any, project_id: str | None, selected: list[dict[str, Any]], *, query: str,
                        can_edit: bool = True) -> None:
    """Save ticked facet results to a collection, keeping each result's facet, source and ranking signals."""
    st.subheader("Save selected results to a collection")
    if not project_id:
        st.info("Create or choose a project in the sidebar to save results to a collection.")
        return
    if not can_edit:
        st.info("Your role can view collections but not change them.")
        return
    try:
        store = project_collections(workspace_root, project_id)
        labels = _labels([r for r in store.list() if not r["archived"]])
    except (OSError, ValueError) as exc:
        st.error(f"Collections could not be opened: {exc}")
        return
    destination = st.selectbox("Collection", [NEW] + list(labels), key="facet_collection_destination")
    name = st.text_input("New collection name", key="facet_collection_name") if destination == NEW else ""
    if st.button(f"Save {len(selected)} selected to collection", key="facet_collection_submit",
                 disabled=not selected or (destination == NEW and not name.strip())):
        try:
            token = st.session_state.setdefault("facet_collection_request", uuid.uuid4().hex)
            result = save_records(store, destination, name,
                                  [record_from_item(r["item"], ranked=r, query=query) for r in selected], labels, token)
            st.session_state.pop("facet_collection_request", None)
            st.success(outcome_text(result) + " Open it under Research Map, Saved collections.")
        except (OSError, ValueError, TimeoutError) as exc:
            st.error(f"Nothing was saved: {exc}")


def _render_create(store: SavedCollectionStore) -> None:
    with st.expander("Create a collection", expanded=not store.list()):
        # The token makes a repeated submit of the same form return the same collection.
        token = st.session_state.setdefault("collection_create_request", uuid.uuid4().hex)
        with st.form("collection_create_form", clear_on_submit=True):
            name = st.text_input("Name", key="collection_create_name")
            description = st.text_area("Description (optional)", key="collection_create_description", height=68)
            tags = st.text_input("Tags, separated by commas (optional)", key="collection_create_tags")
            submitted = st.form_submit_button("Create collection", type="primary")
        if submitted:
            try:
                created = store.create(name, description, tags=[t for t in tags.split(",") if t.strip()], request_id=token)
            except (OSError, ValueError, TimeoutError) as exc:
                st.error(str(exc))
                return
            st.session_state.pop("collection_create_request", None)
            st.session_state["active_collection_id"] = created["id"]
            _notice("success", f"Created \u201c{created['name']}\u201d.")
            st.rerun()


def _render_unreadable(store: SavedCollectionStore, rows: list[dict[str, Any]], can_edit: bool) -> None:
    for row in rows:
        st.error(f"Collection {row['id']} cannot be read. The file was left as it is.")
        st.caption(row["reason"])
        if row["recoverable"] and can_edit and st.button("Restore its last readable version", key="collection_recover_" + row["id"]):
            try:
                store.recover_previous(row["id"])
                _notice("success", "Restored the last readable version. The most recent change may be missing.")
            except (OSError, ValueError, TimeoutError) as exc:
                _notice("error", f"It could not be restored: {exc}")
            st.rerun()


def _render_settings(store: SavedCollectionStore, value: dict[str, Any]) -> None:
    cid = value["id"]
    with st.expander("Rename, organise or delete"):
        name = st.text_input("Name", value["name"], key="collection_name_" + cid)
        description = st.text_area("Description", value["description"], key="collection_description_" + cid, height=68)
        tags = st.text_input("Tags, separated by commas", ", ".join(value.get("tags", [])), key="collection_tags_" + cid)
        archived = st.checkbox("Archived", value.get("archived", False), key="collection_archived_" + cid)
        if st.button("Save changes", key="collection_update_" + cid):
            try:
                store.update(cid, name=name, description=description, tags=[t for t in tags.split(",") if t.strip()], archived=archived)
                _notice("success", "Changes saved.")
                st.rerun()
            except (OSError, ValueError, TimeoutError) as exc:
                st.error(str(exc))
        confirm = st.checkbox("I want to permanently delete this collection", key="collection_delete_confirm_" + cid)
        if st.button("Delete collection", key="collection_delete_" + cid, disabled=not confirm):
            try:
                store.delete(cid)
                st.session_state.pop("active_collection_id", None)
                _notice("success", "Collection deleted.")
            except (OSError, ValueError, TimeoutError) as exc:
                _notice("error", f"It was not deleted: {exc}")
            st.rerun()


def _render_add_from_project(store: SavedCollectionStore, value: dict[str, Any], project: dict[str, Any]) -> None:
    papers = [p for p in project.get("saved_items", []) if p.get("title")]
    with st.expander("Add papers saved to this project"):
        if not papers:
            st.caption("This project has no saved papers. Save some from New Research, or save results from Research Facets.")
            return
        labels = {f"{i + 1}. {p['title']}": p for i, p in enumerate(papers)}
        chosen = st.multiselect("Saved papers", list(labels), key="collection_project_papers_" + value["id"])
        if st.button("Add to this collection", key="collection_project_add_" + value["id"], disabled=not chosen):
            try:
                _notice("success", outcome_text(store.add_records(value["id"], [record_from_paper(labels[c]) for c in chosen])))
                st.rerun()
            except (OSError, ValueError, TimeoutError) as exc:
                st.error(f"Nothing was added: {exc}")


def _render_records(store: SavedCollectionStore, value: dict[str, Any], can_edit: bool,
                    record_action=None) -> None:
    if not value["records"]:
        st.info("This collection is empty. Add papers saved to this project, or save results from Research Facets.")
        return
    facets = sorted({str(r.get("facet") or "unspecified") for r in value["records"]})
    shown = st.multiselect("Show facets", facets, default=facets, format_func=lambda f: FACET_LABELS.get(f, f),
                           key="collection_facets_" + value["id"])
    for index, record in enumerate(value["records"]):
        rid = str(record.get("record_id") or record.get("id"))
        facet = str(record.get("facet") or "unspecified")
        if facet not in shown:
            continue
        body = st
        if record_action is not None:
            body, side = st.columns([0.84, 0.16])
            with side:
                record_action(record, f"collection_{value['id']}_{index}")
        with body.expander(f"{index + 1}. {record.get('title') or 'Untitled record'}"):
            st.caption(f"{FACET_LABELS.get(facet, facet)} · {record.get('provider') or record.get('source') or 'source not recorded'} · "
                       f"access: {record.get('access_status') or 'unknown'} · licence: {record.get('license_status') or 'unknown'}")
            ids = record.get("identifiers") or {}
            st.write("Identifiers:", ", ".join(f"{k}: {v}" for k, v in sorted(ids.items())) or "none from the source")
            others = value.get("alternate_sources", {}).get(rid, [])
            if others:
                st.write("Also found in:", ", ".join(str(o.get("provider") or o.get("source") or "unknown source") for o in others))
            if record.get("summary") or record.get("abstract"):
                st.write(record.get("summary") or record.get("abstract"))
            missing = describe_record(record)["unavailable"]
            if missing:
                st.caption("Not provided by the source: " + ", ".join(m.replace("_", " ") for m in missing))
            st.json(record.get("provenance") or {}, expanded=False)
            if can_edit and st.button("Remove from collection", key=f"collection_remove_{value['id']}_{index}"):
                try:
                    store.remove_record(value["id"], rid)
                    _notice("success", "Record removed.")
                except (OSError, ValueError, TimeoutError) as exc:
                    _notice("error", f"It was not removed: {exc}")
                st.rerun()


_EXPORT_LABELS = {"study_guide": "Study guide (Markdown)", "executive_brief": "Executive brief (Markdown)",
                  "evidence_report": "Visual evidence report (HTML)", "slides": "Slides (PowerPoint, editable)",
                  "narration": "Narration script (Markdown, no audio)"}


def _render_statements(title: str, rows: list[dict[str, Any]], empty: str) -> None:
    st.markdown(f"**{title}**")
    if not rows:
        st.caption(empty)
        return
    st.dataframe([{"reading": r["text"], "quote": r.get("quote", ""), "records": ", ".join(map(str, r["refs"]))} for r in rows],
                 use_container_width=True, hide_index=True)


def _render_analysis(value: dict[str, Any]) -> None:
    """Extract, compare and export. Results stay on screen until the collection or the question changes."""
    cid = value["id"]
    st.markdown("#### Analyse and export")
    st.caption("State what you want to test to compare the papers. Leave it blank to describe them without judging agreement. "
               "Readings are rule-based and have not been reviewed by an expert.")
    left, right = st.columns(2)
    exposure = left.text_input("Exposure or intervention", key="collection_exposure_" + cid)
    outcome = right.text_input("Outcome", key="collection_outcome_" + cid)
    direction = left.selectbox("Expected change in the outcome", ["decrease", "increase"], key="collection_direction_" + cid)
    claim_type = right.selectbox("Type of claim", ["causal", "association"], key="collection_claim_type_" + cid)
    population = left.text_input("Population (optional)", key="collection_population_" + cid)
    comparator = right.text_input("Comparator (optional)", key="collection_comparator_" + cid)
    if st.button("Analyse collection", type="primary", key="collection_analyse_" + cid, disabled=not value["records"]):
        if bool(exposure.strip()) != bool(outcome.strip()):
            st.warning("Enter both an exposure and an outcome, or leave both blank.")
        else:
            try:
                proposition = {"exposure": exposure, "outcome": outcome, "direction": direction, "claim_type": claim_type,
                               "population": population, "comparator": comparator} if exposure.strip() else None
                st.session_state["collection_analysis_" + cid] = analyse_collection(value, proposition)
            except (TypeError, ValueError) as exc:
                st.error(f"The collection could not be analysed: {exc}")
    analysis = st.session_state.get("collection_analysis_" + cid)
    if not analysis:
        return
    if analysis["collection_digest"] != collection_digest(value):
        st.warning("The collection changed after this analysis. Analyse it again to export.")
        return
    report = build_report(value, analysis=analysis)
    if report["question"]:
        st.write("Tested:", report["question"])
        st.write(f"Confidence: {report['confidence']['level']}. {report['confidence']['rationale']}")
    _render_statements("Summary", report["key_findings"], "None.")
    if report["has_synthesis"]:
        _render_statements("Evidence for", report["evidence"]["direct_support"] + report["evidence"]["partial_support"], "None found in the saved papers.")
        _render_statements("Evidence against", report["evidence"]["contradiction"], "None found in the saved papers.")
        _render_statements("Does not settle it, or could not be assessed", report["evidence"]["neutral"] + report["evidence"]["insufficient_evidence"], "None.")
        _render_statements("How the papers relate", report["comparisons"], "There were no two studies to compare.")
    else:
        _render_statements("What the papers report", report["findings"], "No finding could be read from the saved text.")
    _render_statements("How the papers differ", report["differences"], "No recorded differences.")
    _render_statements("Stated limitations", report["limitations"], "The saved text states none.")
    _render_statements("Gaps", report["gaps"], "None recorded.")
    st.markdown("**Check next**")
    for step in report["next_steps"]:
        st.write("• " + step)
    kind = st.selectbox("Export", list(_EXPORT_LABELS), format_func=_EXPORT_LABELS.get, key="collection_export_kind_" + cid)
    try:
        made = export(report, kind)
    except ValueError as exc:
        st.error(str(exc))
        return
    st.download_button("Download " + _EXPORT_LABELS[kind].split(" (")[0].lower(), made["data"], file_name=made["file_name"],
                       mime=made["mime"], key=f"collection_export_{kind}_{cid}")
    if kind == "narration":
        engine = audio_engine()
        if not engine["available"]:
            st.info("Audio is not available here. " + engine["reason"])
        elif st.button("Create audio with this computer's speech program", key="collection_audio_" + cid):
            try:
                with st.spinner("Creating audio"):
                    data = render_audio(narration(report), engine=engine)
                st.audio(data, format="audio/wav")
                st.download_button("Download audio (WAV)", data, file_name=made["file_name"].replace("-narration-script.md", "-narration.wav"),
                                   mime="audio/wav", key="collection_audio_download_" + cid)
            except RuntimeError as exc:
                st.error(str(exc))


def render_collections(workspace_root: Any, project: dict[str, Any], *, can_edit: bool = True,
                       record_action=None) -> dict[str, Any] | None:
    """Render the collections of one project and return the open collection, if any."""
    st.subheader("Saved collections")
    st.caption("Keep records from any facet together with their identifiers, source, access and licence.")
    _show_notice()
    try:
        store = project_collections(workspace_root, project["id"])
        scan = store.scan()
    except (OSError, ValueError) as exc:
        st.error(f"Collections could not be opened: {exc}")
        return None
    _render_unreadable(store, scan["unreadable"], can_edit)
    if can_edit:
        _render_create(store)
    show_archived = any(r["archived"] for r in scan["collections"]) and st.checkbox("Show archived", key="collections_show_archived")
    rows = [r for r in scan["collections"] if show_archived or not r["archived"]]
    tags = sorted({t for r in rows for t in r["tags"]})
    if tags:
        wanted = st.multiselect("Filter by tag", tags, key="collections_tag_filter")
        rows = [r for r in rows if not wanted or set(wanted) & set(r["tags"])]
    if not rows:
        st.info("No collections to show yet." if not scan["collections"] else "No collections match.")
        return None
    labels = _labels(rows)
    active = st.session_state.get("active_collection_id")
    index = next((i for i, cid in enumerate(labels.values()) if cid == active), 0)
    chosen = labels[st.selectbox("Open a collection", list(labels), index=index, key="collection_open_" + project["id"])]
    st.session_state["active_collection_id"] = chosen
    try:
        value = store.get(chosen)
    except (OSError, ValueError, TimeoutError) as exc:
        st.error(str(exc))
        return None
    st.markdown(f"#### {value['name']}")
    if value["description"]:
        st.write(value["description"])
    st.caption(f"{len(value['records'])} record(s) · last changed {value['updated_at'][:16].replace('T', ' ')} UTC"
               + (" · tags: " + ", ".join(value["tags"]) if value.get("tags") else ""))
    if can_edit:
        _render_settings(store, value)
        _render_add_from_project(store, value, project)
    _render_records(store, value, can_edit, record_action)
    _render_analysis(value)
    st.download_button("Download collection (JSON)", json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True),
                       file_name=f"{value['id']}.json", mime="application/json", key="collection_json_" + value["id"])
    return value
