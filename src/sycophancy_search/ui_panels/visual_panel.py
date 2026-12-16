"""Streamlit panel: "Visual patent search" on the Research Facets page.

The index path comes from the ``SYCO_DRAWING_INDEX`` environment variable, or from a path the user
types for this session. With no index configured the panel says so and shows no results; it never
invents candidates.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from sycophancy_search.visual_index import (SIMILARITY_CAVEAT, IndexLimits, load_index, query_index,
                                            summarise_manifest)
from sycophancy_search.visual_patent import VisualInputError
from sycophancy_search.visual_upload import UploadLimits

ENV_VAR = "SYCO_DRAWING_INDEX"
UPLOAD_TYPES = ["png", "jpg", "jpeg", "tif", "tiff", "gif", "pdf"]
NO_INDEX_MESSAGE = ("No drawing index configured. Set SYCO_DRAWING_INDEX to an index built with "
                    "scripts/patents/build_drawing_index.py, or enter its path above. No results are shown "
                    "without an index.")


def configured_index_path(session_value: str | None = None) -> str:
    """Session override first, then the environment variable; empty string when neither is set."""
    return (session_value or "").strip() or os.getenv(ENV_VAR, "").strip()


def load_configured_index(path: str, limits: IndexLimits | None = None) -> dict[str, Any]:
    """Return ``{"state": "none"|"error"|"ready", ...}`` for the panel; never raises for bad input."""
    if not path:
        return {"state": "none", "message": NO_INDEX_MESSAGE}
    if Path(path).suffix.lower() != ".json":
        return {"state": "error", "message": "The drawing index must be a .json file."}
    try:
        index = load_index(path, limits)
    except VisualInputError as exc:
        return {"state": "error", "message": f"Drawing index could not be used: {exc}"}
    return {"state": "ready", "index": index, "summary": summarise_manifest(index.manifest)}


def run_visual_query(index, data: bytes, *, top_k: int = 10, first_frame_only: bool = False) -> dict[str, Any]:
    """Validate and rank one uploaded drawing; returns ``{"state": "error"|..., ...}`` for display."""
    try:
        return query_index(index, data, top_k=top_k, upload_limits=UploadLimits(first_frame_only=first_frame_only))
    except VisualInputError as exc:
        return {"status": "refused", "message": str(exc), "candidates": [], "caveat": SIMILARITY_CAVEAT}


def render_visual_patent_search(st=None, uploader=None) -> None:
    """``uploader`` lets the app apply per-role upload limits (defaults to ``st.file_uploader``)."""
    if st is None:
        import streamlit as st  # noqa: WPS433
    uploader = uploader or st.file_uploader
    with st.expander("Visual patent search"):
        st.caption("Rank patent drawings in a local, provenance-tagged index by visual similarity to a drawing "
                   "you upload. Nothing is sent to any service.")
        st.warning(SIMILARITY_CAVEAT)
        typed = st.text_input("Drawing index path (overrides SYCO_DRAWING_INDEX for this session)",
                              key="visual_index_path")
        loaded = load_configured_index(configured_index_path(typed))
        if loaded["state"] == "none":
            st.info(loaded["message"])
            return
        if loaded["state"] == "error":
            st.error(loaded["message"])
            return
        s = loaded["summary"]
        st.caption(f"Index: {s['items']} drawing(s) · corpus: {s['corpus']} · approved by: {s['approved_by']} · "
                   f"built {s['created_at']} · extractor {s['feature_extractor_version']}")
        upload = uploader("Query drawing (PNG, JPEG, TIFF, GIF or single-page PDF)", type=UPLOAD_TYPES,
                                  key="visual_query_upload")
        top_k = st.slider("Candidates to show", 1, 25, 10, key="visual_top_k")
        first_frame = st.checkbox("Use only the first frame of animated or multi-page files", value=False,
                                  key="visual_first_frame")
        if st.button("Search drawings", key="visual_search_submit", disabled=upload is None):
            st.session_state["visual_result"] = run_visual_query(loaded["index"], upload.getvalue(), top_k=top_k,
                                                                 first_frame_only=first_frame)
        _render_result(st, st.session_state.get("visual_result"))


def _render_result(st, result: dict[str, Any] | None) -> None:
    if not result:
        return
    if result.get("status") == "refused":
        st.error(f"Drawing refused: {result['message']}")
        return
    q = result["query"]
    st.caption(f"Query: {q['kind']} {q['width']}×{q['height']} · sha256 {q['source_sha256'][:12]}… · "
               f"metadata stripped · style: {q['style']}"
               + (f" · flags: {', '.join(q['quality_flags'])}" if q["quality_flags"] else ""))
    if result["status"] == "empty_index":
        st.info(result["note"])
        return
    st.subheader(f"Visual similarity candidates ({len(result['candidates'])})")
    for row in result["candidates"]:
        prov = row["provenance"]
        with st.container(border=True):
            st.markdown(f"**{row['rank']}. {row['patent_number']} · {row['figure_id']}** · score {row['score']:.3f}")
            st.caption(row["explanation"])
            st.caption(f"Source: {prov['source_url']} · licence: {prov['licence']} · drawing sha256 "
                       f"{prov['drawing_sha256'][:12]}… · corpus: {prov['corpus']}")
            parts = row["score_breakdown"]["weighted_contributions"]
            st.caption("Score breakdown: " + ", ".join(f"{k} {v:.3f}" for k, v in parts.items()))
    st.caption(result["caveat"])
