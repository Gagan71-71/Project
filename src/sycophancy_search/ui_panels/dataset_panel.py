"""Streamlit panel: upload -> parse -> profile -> validate -> link -> cite, on the Research Facets page.

All validation and parsing lives in the ``dataset_*`` modules; this module only renders and
wires them together. Nothing is saved unless the user presses a save button, and values of a
dataset whose stated access level is restricted are hidden unless revealed for the session.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from .. import back_navigation
from typing import Any

import streamlit as st

from .. import dataset_upload as du
from ..dataset_citation import CitationError, cite_dataset, render_research_output
from ..dataset_examples import EXAMPLE_FILE_NAME, EXAMPLE_NOTICE, EXAMPLE_SCHEMA, example_dataset_bytes
from ..dataset_limits import bounded_process_upload_table
from ..dataset_lineage import LineageError, build_lineage, export_lineage
from ..dataset_links import describe_link
from ..dataset_registry import DatasetAccessError, DatasetRecordError, DatasetRegistry
from ..dataset_terms import TermsError, capture_terms, redact_profile, visibility
from ..dataset_validation import SchemaError, infer_schema, validate_upload_table
from ..research_map.service import ResearchMapService
from ..research_map.store import ResearchMapStore
from ..ui_role import TESTER, current_role

_STATE_KEY = "dataset_upload_result"
_EXAMPLE_KEY = "dataset_upload_example"
_VALIDATION_KEY = "dataset_upload_validation"
_NOTE_KEY = "dataset_upload_note"
_ACCESS_OPTIONS = ["unknown", "open", "registered", "restricted", "confidential"]
_ACCESS_LABELS = {"unknown": "Not stated (unknown)", "open": "Open", "registered": "Registered users",
                  "restricted": "Restricted", "confidential": "Confidential"}
_SCHEMA_MODES = ["Infer from this file", "Paste a schema (JSON)"]


def _profile_for(token: str, data_fn, name: str, size: int, limits: du.UploadLimits) -> dict[str, Any]:
    """Process a file once per token; reruns reuse the stored result."""
    cached = st.session_state.get(_STATE_KEY)
    if cached and cached.get("token") == token:
        return cached
    try:
        du.check_size(int(size), limits)  # before reading the bytes into the profile step
        result = {"token": token, "table": bounded_process_upload_table(data_fn(), name, upload_limits=limits)}
    except du.DatasetUploadError as exc:
        result = {"token": token, "error": {"code": exc.code, "message": str(exc)}}
    st.session_state[_STATE_KEY] = result
    st.session_state.pop(_VALIDATION_KEY, None)
    st.session_state.pop(_NOTE_KEY, None)
    return result


def _display(value: Any) -> Any:
    return None if value is None else str(value)


def _terms_inputs() -> dict[str, Any] | None:
    st.markdown("**Licence and terms (as you state them)**")
    licence = st.text_input("Licence stated by the source (leave blank if you do not know)",
                            key="dataset_upload_licence")
    access = st.selectbox("Access level", _ACCESS_OPTIONS, format_func=lambda v: _ACCESS_LABELS[v],
                          key="dataset_upload_access_level")
    terms_url = st.text_input("Terms of use URL (optional, https)", key="dataset_upload_terms_url")
    conditions = st.text_area("Conditions of use (optional)", key="dataset_upload_conditions", height=68)
    try:
        terms = capture_terms(licence=licence, terms_url=terms_url, access_level=access, conditions=conditions)
    except TermsError as exc:
        st.error(f"Terms not accepted: {exc}")
        return None
    rules = visibility(terms)
    if rules["restricted"]:
        st.warning(rules["explanation"])
    else:
        st.caption(rules["explanation"])
    if {"conditions_mention_restrictions", "licence_mentions_restrictions"} & set(terms["flags"]):
        st.warning("The terms you entered mention restrictions (for example non-commercial use or a data use "
                   "agreement). Check them before sharing anything derived from this dataset.")
    return terms


def _render_profile(profile: dict[str, Any], terms: dict[str, Any] | None, report: dict[str, Any] | None) -> None:
    cols = st.columns(4)
    cols[0].metric("Rows read", profile["row_count"])
    cols[1].metric("Columns", profile["column_count"])
    cols[2].metric("Format", profile["detected_format"].upper())
    cols[3].metric("Size (bytes)", profile["size_bytes"])
    st.caption(f"SHA-256: {profile['sha256']}")
    if report and current_role() != TESTER:
        memory = f", peak memory {report['peak_rss_bytes'] // 2**20} MB" if report.get("peak_rss_bytes") else ""
        where = "an isolated worker process" if report.get("isolated_process") else "this process (isolation off)"
        st.caption(f"Parsed in {where} in {report['elapsed_s']} s{memory}.")
    if profile["truncated"]:
        st.warning(f"Only the first {profile['row_count']} of {profile['row_count_seen']} rows were read.")
    for warning in profile["warnings"]:
        st.warning(warning)
    st.markdown("**Column profile**")
    st.table([{"column": c["name"], "type": c["inferred_type"], "missing": c["missing_count"],
               "missing %": c["missing_percent"]} for c in profile["columns"]])
    reveal = False
    if visibility(terms)["requires_reveal"]:
        st.info("Row values are hidden because the access level is restricted.")
        reveal = st.checkbox("Reveal row values for this session only", key="dataset_upload_reveal")
    shown = redact_profile(profile, terms, purpose="session", reveal=reveal)
    if shown["preview"]:
        st.markdown(f"**Preview (first {len(shown['preview'])} rows)**")
        st.dataframe([{k: _display(v) for k, v in row.items()} for row in shown["preview"]],
                     use_container_width=True)
    st.caption("The file was parsed as data only: formulas are not evaluated, macros are not run and archives are not extracted.")


def _provenance_inputs(profile: dict[str, Any], terms: dict[str, Any] | None) -> tuple[
        dict[str, Any] | None, dict[str, Any] | None]:
    st.markdown("**Provenance and publication link (as you state them)**")
    source_url = st.text_input("Source URL (optional, https)", key="dataset_upload_source_url")
    source_doi = st.text_input("Dataset DOI (optional)", key="dataset_upload_source_doi")
    pub_id = st.text_input("Linked publication DOI, PMID, PMCID or arXiv id (optional, exact identifier)",
                           key="dataset_upload_publication_id")
    provenance = link = None
    stated_licence = "" if not terms or terms["licence"] == "unknown" else terms["licence"]
    try:
        provenance = du.build_upload_provenance(profile, source_url=source_url, source_doi=source_doi,
                                                licence=stated_licence)
    except du.DatasetUploadError as exc:
        st.error(f"Provenance not accepted ({exc.code}): {exc}")
    if pub_id.strip():
        try:
            link = du.link_dataset_to_publication(profile["sha256"], pub_id)
            row = describe_link(link)
            ev = link["evidence"]
            st.caption(f"Link: {row['label']} by exact {ev['identifier_type']} {ev['identifier']}. {row['caution']}")
        except du.DatasetUploadError as exc:
            st.error(f"Publication link not accepted ({exc.code}): {exc}")
            return provenance, {"invalid": True}
    if provenance:
        st.caption(f"Licence: {provenance['licence']} ({provenance['licence_basis'].replace('_', ' ')}).")
        with st.expander("Provenance record"):
            st.json({k: v for k, v in provenance.items() if k != "manifest"})
    return provenance, link


def _render_validation(table: dict[str, Any], is_example: bool) -> dict[str, Any] | None:
    profile = table["profile"]
    st.markdown("**Validate against a schema**")
    mode = st.radio("Schema", _SCHEMA_MODES, horizontal=True, key="dataset_upload_schema_mode")
    suggested = EXAMPLE_SCHEMA if is_example else infer_schema(profile)
    schema_text = ""
    if mode == _SCHEMA_MODES[1]:
        schema_text = st.text_area("Schema (JSON: fields with name, type, required, nullable, constraints)",
                                   key="dataset_upload_schema_json", height=140,
                                   placeholder=json.dumps(suggested, indent=1)[:2000])
    if st.button("Validate dataset", key="dataset_upload_validate"):
        try:
            schema = suggested if mode == _SCHEMA_MODES[0] else schema_text
            st.session_state[_VALIDATION_KEY] = validate_upload_table(table, schema)
        except SchemaError as exc:
            st.session_state.pop(_VALIDATION_KEY, None)
            st.error(f"Schema not usable: {exc}")
    report = st.session_state.get(_VALIDATION_KEY)
    if not report or report.get("dataset_sha256") != profile["sha256"]:
        st.caption("Not validated yet.")
        return None
    status = report["status"]
    message = (f"Validation: {status.replace('_', ' ')} · {report['rows_checked']} row(s) checked · "
               f"{report['error_count']} problem(s)")
    if status == "valid":
        st.success(message)
    elif status == "valid_with_warnings":
        st.warning(message)
    else:
        st.error(message)
    problems = report["errors"] + [w for w in report["warnings"] if w["code"] != "note"]
    if problems:
        st.dataframe([{"check": p["code"], "column": p["column"] or "", "severity": p["severity"],
                       "count": p["count"], "first rows": ", ".join(map(str, p["rows"]))} for p in problems],
                     use_container_width=True, hide_index=True)
    for note in (w for w in report["warnings"] if w["code"] == "note"):
        st.caption(note["message"])
    st.download_button("Download validation report (JSON)", json.dumps(report, indent=2, sort_keys=True),
                       file_name=f"validation-{profile['sha256'][:12]}.json", mime="application/json",
                       key="dataset_upload_validation_download")
    return report


def _render_workspace_save(store_root: Path, project_id: str | None, profile: dict[str, Any],
                           provenance: dict[str, Any] | None, terms: dict[str, Any] | None,
                           validation: dict[str, Any] | None, link: dict[str, Any] | None) -> None:
    st.markdown("**Save to this project**")
    if not project_id:
        st.info("Create or choose a project in the sidebar to save this dataset's record.")
        return
    from ..workspace_store import WorkspaceStore
    store = WorkspaceStore(store_root)
    registry = DatasetRegistry(store_root, project_exists=lambda pid: bool(store.get_project(pid)))
    blocked = provenance is None or terms is None or (link or {}).get("invalid")
    st.caption("The record is bound to the active project and cannot be opened from another project. "
               "The file itself is not stored; restricted or unstated access keeps row values out of the record.")
    if st.button("Save dataset record to project", key="dataset_upload_save_workspace", disabled=bool(blocked)):
        try:
            record = registry.register(project_id, profile, provenance, terms, validation=validation,
                                       links=[link] if link else [])
            st.success(f"Saved dataset record {record['dataset_id']} to the active project.")
        except (DatasetAccessError, DatasetRecordError) as exc:
            st.error(f"Could not save the dataset record: {exc}")


def _render_map_save(store_root: Path, project_id: str | None, profile: dict[str, Any],
                     provenance: dict[str, Any] | None, link: dict[str, Any] | None) -> None:
    st.markdown("**Add to Saved Map (optional)**")
    if not project_id:
        st.info("Create or choose a project in the sidebar to add this dataset to a map.")
        return
    map_store = ResearchMapStore(Path(store_root) / "research_maps" / project_id)
    labels = {f"{m['title']} · {m['id'][-6:]}": m["id"] for m in map_store.list_maps()}
    destination = st.selectbox("Destination map", ["Create a new map"] + list(labels), key="dataset_upload_map_destination")
    blocked = provenance is None or (link or {}).get("invalid")
    if st.button("Add to Saved Map", key="dataset_upload_add_to_map", disabled=bool(blocked)):
        try:
            item = du.to_research_item(profile, provenance, publication_link=link)
            report = du.add_upload_to_map(ResearchMapService(map_store), map_store, item,
                                          map_id=None if destination == "Create a new map" else labels[destination])
            st.session_state["active_research_map_id"] = report["map_id"]
            if report["skipped"]:
                st.info("This dataset (same SHA-256) is already on that map; nothing was added.")
            elif report["linked_to_node"]:
                st.success("Added the dataset to the map under the publication with the same identifier.")
            else:
                st.success("Added the dataset to the map.")
        except Exception as exc:
            st.error(f"Could not add the dataset to the map: {type(exc).__name__}: {exc}")


def _render_citation(store_root: Path, project_id: str | None, profile: dict[str, Any],
                     provenance: dict[str, Any] | None, terms: dict[str, Any] | None,
                     validation: dict[str, Any] | None, link: dict[str, Any] | None, is_example: bool) -> None:
    st.markdown("**Cite in a research note**")
    if provenance is None or terms is None or (link or {}).get("invalid"):
        st.info("Fix the provenance, terms or link above to cite this dataset.")
        return
    citation = cite_dataset(profile, provenance, terms=terms, links=[link] if link else [], validation=validation)
    st.code(citation["text"], language=None)
    with st.expander("BibTeX and CSL-JSON"):
        st.code(citation["bibtex"], language=None)
        st.json(citation["csl_json"])
    title = st.text_input("Research note title", key=back_navigation.prefilled(
        st.session_state, "dataset_upload_note_title", "Example investigation (synthetic data)" if is_example else ""))
    statements = st.text_area("Statements that draw on this dataset (one per line; each is cited where it is made)",
                              key="dataset_upload_note_statements", height=90)
    if st.button("Create research note", key="dataset_upload_create_note"):
        lines = [line.strip() for line in statements.splitlines() if line.strip()]
        if is_example:
            lines.append(EXAMPLE_NOTICE)
        rows = [{"text": line, "datasets": [profile["sha256"]]} for line in lines] or [
            {"text": f"This note draws on {citation['title']}.", "datasets": [profile["sha256"]]}]
        try:
            st.session_state[_NOTE_KEY] = render_research_output(title or f"Research note: {citation['title']}",
                                                                 rows, [citation])
        except CitationError as exc:
            st.error(f"Research note not created: {exc}")
    note = st.session_state.get(_NOTE_KEY)
    if not note or profile["sha256"] not in note.get("dataset_markers", {}):
        return
    with st.container(border=True):
        st.markdown(note["markdown"])
    st.download_button("Download research note (Markdown)", note["markdown"], file_name="research-note.md",
                       mime="text/markdown", key="dataset_upload_note_download")
    if project_id and st.button("Save research note to project", key="dataset_upload_save_note"):
        from ..workspace_store import WorkspaceStore
        try:
            artifact = WorkspaceStore(store_root).add_artifact(project_id, "research_output", note["title"], note,
                                                               source_refs=[profile["sha256"]])
            st.success(f"Saved the research note to the active project ({artifact['id']}).")
        except (OSError, ValueError, KeyError) as exc:
            st.error(f"Could not save the research note: {exc}")


def _render_lineage(project_id: str | None, profile: dict[str, Any], provenance: dict[str, Any] | None,
                    terms: dict[str, Any] | None, validation: dict[str, Any] | None,
                    link: dict[str, Any] | None) -> None:
    if provenance is None or (link or {}).get("invalid"):
        return
    with st.expander("Lineage export"):
        try:
            lineage = build_lineage(profile, provenance, terms=terms, validation=validation,
                                    links=[link] if link else [], workspace_project_id=project_id)
            st.caption(f"{len(lineage['steps'])} recorded step(s); chain head {lineage['head_sha256'][:16]}…. "
                       "No cell values are included.")
            for fmt, label, mime, ext in (("json", "Lineage (JSON)", "application/json", "json"),
                                          ("prov-json", "Lineage (W3C PROV-JSON)", "application/json", "prov.json"),
                                          ("markdown", "Lineage (Markdown)", "text/markdown", "md")):
                st.download_button(label, export_lineage(lineage, fmt),
                                   file_name=f"lineage-{profile['sha256'][:12]}.{ext}", mime=mime,
                                   key=f"dataset_upload_lineage_{fmt}")
        except LineageError as exc:
            st.error(f"Lineage could not be exported: {exc}")


def render_dataset_upload_panel(store_root: Path, project_id: str | None, uploader=None) -> None:
    """Render the Dataset upload section of the Research Facets page.

    ``uploader`` lets the app apply per-role upload limits (defaults to ``st.file_uploader``).
    """
    uploader = uploader or st.file_uploader
    limits = du.upload_limits_from_env()
    st.divider()
    st.subheader("Dataset upload")
    st.caption(f"Profile a CSV, TSV, JSON, JSON Lines, Parquet or Excel (.xlsx) file up to "
               f"{limits.max_bytes // (1024 * 1024)} MB, validate it, link it to a publication and cite it. "
               "The file is checked by content, parsed as data only in a time- and memory-limited worker, "
               "and kept in this session unless you save it.")
    if st.button("Load the synthetic example dataset", key="dataset_upload_use_example"):
        st.session_state[_EXAMPLE_KEY] = True
    uploaded = uploader("Dataset file", type=du.UPLOADER_TYPES, key="dataset_upload_file")
    is_example = False
    if uploaded is not None:
        st.session_state.pop(_EXAMPLE_KEY, None)
        token = f"{getattr(uploaded, 'file_id', '')}:{uploaded.name}:{uploaded.size}"
        result = _profile_for(token, uploaded.getvalue, uploaded.name, uploaded.size, limits)
    elif st.session_state.get(_EXAMPLE_KEY):
        is_example = True
        data = example_dataset_bytes()
        token = "example:" + hashlib.sha256(data).hexdigest()
        result = _profile_for(token, lambda: data, EXAMPLE_FILE_NAME, len(data), limits)
    else:
        st.session_state.pop(_STATE_KEY, None)
        st.info("No dataset yet. Upload a file, or load the synthetic example to try the workflow.")
        return
    if "error" in result:
        st.error(f"Upload refused ({result['error']['code']}): {result['error']['message']}")
        return
    if is_example:
        st.info(EXAMPLE_NOTICE)
    table = result["table"]
    profile = table["profile"]
    terms = _terms_inputs()
    _render_profile(profile, terms, table.get("limits"))
    provenance, link = _provenance_inputs(profile, terms)
    validation = _render_validation(table, is_example)
    _render_workspace_save(store_root, project_id, profile, provenance, terms, validation, link)
    _render_map_save(store_root, project_id, profile, provenance, link)
    _render_citation(store_root, project_id, profile, provenance, terms, validation, link, is_example)
    _render_lineage(project_id, profile, provenance, terms, validation, link)
