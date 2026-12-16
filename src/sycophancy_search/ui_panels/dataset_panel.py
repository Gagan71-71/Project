"""Streamlit panel: upload a dataset file, see its profile, optionally add it to a Saved Map.

All validation and parsing lives in :mod:`sycophancy_search.dataset_upload`; this
module only renders. Nothing is saved unless the user presses the add button.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

from .. import dataset_upload as du
from ..research_map.service import ResearchMapService
from ..research_map.store import ResearchMapStore

_STATE_KEY = "dataset_upload_result"


def _profile_for(uploaded: Any, limits: du.UploadLimits) -> dict[str, Any]:
    """Process an upload once per file; reruns reuse the stored result."""
    token = f"{getattr(uploaded, 'file_id', '')}:{uploaded.name}:{uploaded.size}"
    cached = st.session_state.get(_STATE_KEY)
    if cached and cached.get("token") == token:
        return cached
    try:
        du.check_size(int(uploaded.size), limits)  # before reading the bytes into the profile step
        result = {"token": token, "profile": du.process_upload(uploaded.getvalue(), uploaded.name, limits=limits)}
    except du.DatasetUploadError as exc:
        result = {"token": token, "error": {"code": exc.code, "message": str(exc)}}
    st.session_state[_STATE_KEY] = result
    return result


def _display(value: Any) -> Any:
    return None if value is None else str(value)


def _render_profile(profile: dict[str, Any]) -> None:
    cols = st.columns(4)
    cols[0].metric("Rows read", profile["row_count"])
    cols[1].metric("Columns", profile["column_count"])
    cols[2].metric("Format", profile["detected_format"].upper())
    cols[3].metric("Size (bytes)", profile["size_bytes"])
    st.caption(f"SHA-256: {profile['sha256']}")
    if profile["truncated"]:
        st.warning(f"Only the first {profile['row_count']} of {profile['row_count_seen']} rows were read.")
    for warning in profile["warnings"]:
        st.warning(warning)
    st.markdown("**Column profile**")
    st.table([{"column": c["name"], "type": c["inferred_type"], "missing": c["missing_count"],
               "missing %": c["missing_percent"]} for c in profile["columns"]])
    st.markdown(f"**Preview (first {len(profile['preview'])} rows)**")
    if profile["preview"]:
        st.dataframe([{k: _display(v) for k, v in row.items()} for row in profile["preview"]],
                     use_container_width=True)
    st.caption("The file was parsed as data only: formulas are not evaluated, macros are not run and archives are not extracted.")


def _provenance_inputs(profile: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    st.markdown("**Provenance and licence (as you state them)**")
    source_url = st.text_input("Source URL (optional, https)", key="dataset_upload_source_url")
    source_doi = st.text_input("Dataset DOI (optional)", key="dataset_upload_source_doi")
    licence = st.text_input("Licence stated by the source (leave blank if you do not know)",
                            key="dataset_upload_licence")
    pub_id = st.text_input("Linked publication DOI, PMID, PMCID or arXiv id (optional, exact identifier)",
                           key="dataset_upload_publication_id")
    provenance = link = None
    try:
        provenance = du.build_upload_provenance(profile, source_url=source_url, source_doi=source_doi,
                                                licence=licence)
    except du.DatasetUploadError as exc:
        st.error(f"Provenance not accepted ({exc.code}): {exc}")
    if pub_id.strip():
        try:
            link = du.link_dataset_to_publication(profile["sha256"], pub_id)
            ev = link["evidence"]
            st.caption(f"Linked by exact {ev['identifier_type']}: {ev['identifier']} (asserted by you, not verified).")
        except du.DatasetUploadError as exc:
            st.error(f"Publication link not accepted ({exc.code}): {exc}")
            return provenance, {"invalid": True}
    if provenance:
        st.caption(f"Licence: {provenance['licence']} ({provenance['licence_basis'].replace('_', ' ')}).")
        with st.expander("Provenance record"):
            st.json({k: v for k, v in provenance.items() if k != "manifest"})
    return provenance, link


def _render_save(store_root: Path, project_id: str | None, profile: dict[str, Any],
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


def render_dataset_upload_panel(store_root: Path, project_id: str | None, uploader=None) -> None:
    """Render the Dataset upload section of the Research Facets page.

    ``uploader`` lets the app apply per-role upload limits (defaults to ``st.file_uploader``).
    """
    uploader = uploader or st.file_uploader
    limits = du.upload_limits_from_env()
    st.divider()
    st.subheader("Dataset upload")
    st.caption(f"Profile a CSV, TSV, JSON, JSON Lines, Parquet or Excel (.xlsx) file up to "
               f"{limits.max_bytes // (1024 * 1024)} MB. The file is checked by content, parsed as data only, "
               "and kept in this session unless you add it to a map.")
    uploaded = uploader("Dataset file", type=du.UPLOADER_TYPES, key="dataset_upload_file")
    if uploaded is None:
        st.session_state.pop(_STATE_KEY, None)
        return
    result = _profile_for(uploaded, limits)
    if "error" in result:
        st.error(f"Upload refused ({result['error']['code']}): {result['error']['message']}")
        return
    profile = result["profile"]
    _render_profile(profile)
    provenance, link = _provenance_inputs(profile)
    _render_save(store_root, project_id, profile, provenance, link)
