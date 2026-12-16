"""Streamlit panel: "Visual patent search" on the Research Facets page.

The index path comes from the ``SYCO_DRAWING_INDEX`` environment variable, or from a path the user
types for this session. With no index configured the panel says so and shows no results; it never
invents candidates.

A query is either an uploaded drawing (validated, metadata stripped, previewed as the cleaned
image that is actually compared) or a drawing already in the index. Each candidate can be
inspected: its provenance, score breakdown and the corpus it came from. The panel states plainly
that the ranking is retrieval similarity only.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from sycophancy_search.ui_role import TESTER, current_role
from sycophancy_search.visual_index import (SIMILARITY_CAVEAT, IndexLimits, load_index, rank_features,
                                            summarise_manifest)
from sycophancy_search.visual_patent import VisualInputError
from sycophancy_search.visual_preprocess import EXTRACTOR_VERSION, extract_features
from sycophancy_search.visual_upload import UploadLimits, ValidatedDrawing, validate_drawing_bytes

ENV_VAR = "SYCO_DRAWING_INDEX"
UPLOAD_TYPES = ["png", "jpg", "jpeg", "tif", "tiff", "gif", "pdf"]
NO_INDEX_MESSAGE = ("No drawing index configured. Set SYCO_DRAWING_INDEX to an index built with "
                    "scripts/patents/build_drawing_index.py, or enter its path above. No results are shown "
                    "without an index.")
RETRIEVAL_NOTICE = ("Retrieval similarity only: this ranks drawings that look alike. It is not an infringement, "
                    "novelty or validity finding, and it is not legal advice.")
QUERY_SOURCES = ["Upload a drawing", "Select a drawing from the index"]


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


def _refused(message: str) -> dict[str, Any]:
    return {"status": "refused", "message": message, "candidates": [], "caveat": SIMILARITY_CAVEAT,
            "retrieval_notice": RETRIEVAL_NOTICE}


def run_visual_query(index, data: bytes, *, top_k: int = 10, first_frame_only: bool = False) -> dict[str, Any]:
    """Validate and rank one uploaded drawing. The result carries the cleaned query image for preview."""
    try:
        if index.manifest.get("feature_extractor_version") != EXTRACTOR_VERSION:
            raise VisualInputError("Drawing index feature version differs from this code; rebuild the index.")
        arr, drawing = validate_drawing_bytes(data, UploadLimits(first_frame_only=first_frame_only))
        result = rank_features(index, extract_features(arr), drawing, top_k=max(1, min(int(top_k), 100)))
    except VisualInputError as exc:
        return _refused(str(exc))
    result["query_preview_png"] = drawing.clean_png
    result["query_source"] = "upload"
    result["retrieval_notice"] = RETRIEVAL_NOTICE
    return result


def item_label(item: dict[str, Any]) -> str:
    return f"{item['patent_number']} · {item['figure_id']}"


def run_index_item_query(index, label: str, *, top_k: int = 10) -> dict[str, Any]:
    """Rank the index against one of its own drawings; the drawing itself is left out of the results."""
    item = next((it for it in index.items if item_label(it) == label), None)
    if item is None:
        return _refused("That drawing is not in the configured index.")
    if (item.get("features") or {}).get("extractor_version") != EXTRACTOR_VERSION:
        return _refused("That drawing's features come from another extractor; rebuild the index.")
    image = item.get("image") or {}
    drawing = ValidatedDrawing(kind=str(image.get("kind", "index")), width=int(image.get("width", 0)),
                               height=int(image.get("height", 0)), source_sha256=item["sha256"], clean_png=b"",
                               clean_sha256=item["clean_sha256"], frames_in_source=int(image.get("frames_in_source", 1)),
                               notes=("query taken from the index",))
    top_k = max(1, min(int(top_k), 100))
    result = rank_features(index, item["features"], drawing, top_k=top_k + 1)
    result["candidates"] = [c for c in result["candidates"]
                            if (c["patent_number"], c["figure_id"]) != (item["patent_number"], item["figure_id"])][:top_k]
    for rank, row in enumerate(result["candidates"], start=1):
        row["rank"] = rank
    if not result["candidates"]:
        result["status"] = "empty_index"
        result["note"] = "The index holds no other drawings to compare with."
    result["query_preview_png"] = None
    result["query_source"] = "index"
    result["query_label"] = label
    result["retrieval_notice"] = RETRIEVAL_NOTICE
    return result


def render_visual_patent_search(st=None, uploader=None) -> None:
    """``uploader`` lets the app apply per-role upload limits (defaults to ``st.file_uploader``)."""
    if st is None:
        import streamlit as st  # noqa: WPS433
    tester = current_role() == TESTER
    uploader = uploader or st.file_uploader
    with st.expander("Visual patent search"):
        st.caption("Rank patent drawings in a local, provenance-tagged index by visual similarity to a drawing "
                   "you upload or pick from the index. Nothing is sent to any service.")
        st.warning(SIMILARITY_CAVEAT)
        st.info(RETRIEVAL_NOTICE)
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
        line = (f"Index: {s['items']} drawing(s) · corpus: {s['corpus']} · approved by: {s['approved_by']} · "
                f"built {s['created_at']}")
        if not tester:
            line += f" · extractor {s['feature_extractor_version']}"
            if s.get("corpus_sha256"):
                line += f" · corpus digest {s['corpus_sha256'][:12]}…"
        st.caption(line)
        index = loaded["index"]
        source = st.radio("Query drawing source", QUERY_SOURCES, horizontal=True, key="visual_query_source")
        top_k = st.slider("Candidates to show", 1, 25, 10, key="visual_top_k")
        if source == QUERY_SOURCES[0]:
            upload = uploader("Query drawing (PNG, JPEG, TIFF, GIF or single-page PDF)", type=UPLOAD_TYPES,
                                      key="visual_query_upload")
            first_frame = st.checkbox("Use only the first frame of animated or multi-page files", value=False,
                                      key="visual_first_frame")
            if st.button("Search drawings", key="visual_search_submit", disabled=upload is None):
                st.session_state["visual_result"] = run_visual_query(index, upload.getvalue(), top_k=top_k,
                                                                     first_frame_only=first_frame)
        else:
            labels = [item_label(it) for it in index.items]
            if not labels:
                st.info("The index has no drawings to choose from.")
                return
            picked = st.selectbox("Drawing from the index", labels, key="visual_index_pick")
            if st.button("Search drawings like this one", key="visual_index_search_submit"):
                st.session_state["visual_result"] = run_index_item_query(index, picked, top_k=top_k)
        _render_result(st, st.session_state.get("visual_result"), tester=tester)


def _render_result(st, result: dict[str, Any] | None, *, tester: bool = False) -> None:
    if not result:
        st.caption("No search yet. Choose a query drawing and press Search.")
        return
    if result.get("status") == "refused":
        st.error(f"Drawing refused: {result['message']}")
        return
    q = result["query"]
    if result.get("query_source") == "index":
        st.caption(f"Query: drawing {result['query_label']} from the index (no image is stored in the index, so "
                   "there is no preview).")
    else:
        if result.get("query_preview_png"):
            st.image(result["query_preview_png"], caption="Query as compared (cleaned, metadata stripped)", width=220)
        st.caption(f"Query: {q['kind']} {q['width']}×{q['height']} · sha256 {q['source_sha256'][:12]}… · "
                   f"metadata stripped · style: {q['style']}"
                   + (f" · flags: {', '.join(q['quality_flags'])}" if q["quality_flags"] else ""))
    if result["status"] == "empty_index":
        st.info(result["note"])
        return
    st.subheader(f"Visual similarity candidates ({len(result['candidates'])})")
    st.caption(RETRIEVAL_NOTICE)
    for row in result["candidates"]:
        prov = row["provenance"]
        with st.container(border=True):
            st.markdown(f"**{row['rank']}. {row['patent_number']} · {row['figure_id']}** · score {row['score']:.3f}")
            st.caption(row["explanation"])
            st.caption(f"Source: {prov['source_url']} · licence: {prov['licence']} · drawing sha256 "
                       f"{prov['drawing_sha256'][:12]}… · corpus: {prov['corpus']}")
            parts = row["score_breakdown"]["weighted_contributions"]
            st.caption("Score breakdown: " + ", ".join(f"{k} {v:.3f}" for k, v in parts.items()))
            with st.expander(f"Inspect record {row['patent_number']} · {row['figure_id']}"):
                st.markdown(f"**Label:** visual similarity candidate (rank {row['rank']}); not a match verdict.")
                st.table([{"component": k, "similarity": round(v, 4),
                           "weight": row["score_breakdown"]["weights"][k],
                           "contribution": row["score_breakdown"]["weighted_contributions"][k]}
                          for k, v in row["score_breakdown"]["components"].items()])
                record = {"patent_number": row["patent_number"], "figure_id": row["figure_id"],
                          "source": prov["source_url"], "licence": prov["licence"],
                          "drawing_sha256": prov["drawing_sha256"], "corpus": prov["corpus"],
                          "corpus_approved_by": prov["corpus_approved_by"], "index_built": prov["index_created_at"]}
                if not tester:
                    record["file"] = prov.get("file", "")
                st.json(record)
                st.caption("Read the patent's claims before drawing any conclusion; drawings do not define scope.")
    st.caption(result["caveat"])
