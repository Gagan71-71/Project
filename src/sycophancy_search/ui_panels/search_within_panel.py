"""New Research search controls: source-type chips and Scopus-style "Search within" rows.

Replaces the Research Facets picker. Rows, the year range and the advanced
query live in ``st.session_state`` so they survive reruns; the advanced query is
applied through a callback because widget values must be set before the widgets
are drawn.
"""
from __future__ import annotations

from typing import Any

import streamlit as st

from .. import search_within as sw
from ..research_discovery import ARTICLE_DEFAULT_FIELDS, FACET_TREE, selected_provider_facets

SOURCE_TYPES = {"articles": "Articles", "patents": "Patents", "datasets": "Datasets", "clinical": "Clinical"}
ROWS_KEY = "sw_row_ids"


def _row_ids() -> list[int]:
    if ROWS_KEY not in st.session_state:
        st.session_state[ROWS_KEY] = [0]
    return st.session_state[ROWS_KEY]


def _add_row() -> None:
    ids = _row_ids()
    st.session_state[ROWS_KEY] = ids + [max(ids) + 1 if ids else 0]


def _remove_row(row_id: int) -> None:
    st.session_state[ROWS_KEY] = [i for i in _row_ids() if i != row_id] or [0]
    for key in (f"sw_op_{row_id}", f"sw_field_{row_id}", f"sw_terms_{row_id}"):
        st.session_state.pop(key, None)


def _toggle_dates() -> None:
    st.session_state["sw_dates_on"] = not st.session_state.get("sw_dates_on", False)


def _apply_advanced() -> None:
    parsed = sw.parse_advanced_query(st.session_state.get("sw_advanced_text", ""))
    st.session_state["sw_advanced_errors"] = parsed["errors"]
    if parsed["errors"] or not (parsed["rows"] or parsed["year_from"] or parsed["year_to"]):
        return
    for row_id in _row_ids():
        for key in (f"sw_op_{row_id}", f"sw_field_{row_id}", f"sw_terms_{row_id}"):
            st.session_state.pop(key, None)
    ids = list(range(max(1, len(parsed["rows"]))))
    st.session_state[ROWS_KEY] = ids
    for row_id, row in zip(ids, parsed["rows"]):
        st.session_state[f"sw_field_{row_id}"] = row["field"]
        st.session_state[f"sw_terms_{row_id}"] = row["terms"]
        if row["op"]:
            st.session_state[f"sw_op_{row_id}"] = row["op"]
    if parsed["year_from"] or parsed["year_to"]:
        st.session_state["sw_dates_on"] = True
        st.session_state["sw_year_from"] = parsed["year_from"] or 1900
        st.session_state["sw_year_to"] = parsed["year_to"] or 2100


def render_search_within() -> dict[str, Any]:
    """Draw the controls and return the search configuration they describe."""
    st.markdown("#### Search within")
    chosen = st.pills("Source types", options=list(SOURCE_TYPES), format_func=SOURCE_TYPES.get,
                      selection_mode="multi", default=["articles"], key="sw_source_types",
                      help="Which kinds of records to search. Articles are always searched with the scholarly engine.")
    chosen = list(chosen or [])
    all_types = set(chosen) == set(SOURCE_TYPES)
    options = sw.field_options(chosen or ["articles"])

    for index, row_id in enumerate(_row_ids()):
        cols = st.columns([0.16, 0.34, 0.44, 0.06]) if index else [None, *st.columns([0.38, 0.62])]
        if index:
            cols[0].selectbox("Operator", sw.OPERATORS, key=f"sw_op_{row_id}", label_visibility="collapsed")
        field_key = f"sw_field_{row_id}"
        if st.session_state.get(field_key) not in options:
            st.session_state[field_key] = sw.DEFAULT_FIELD if sw.DEFAULT_FIELD in options else options[0]
        cols[1].selectbox("Search within", options, format_func=sw.label, key=field_key,
                          label_visibility="visible" if index == 0 else "collapsed")
        cols[2].text_input("Search documents", key=f"sw_terms_{row_id}",
                           placeholder="Leave empty to use the research question" if index == 0 else "Search terms",
                           label_visibility="visible" if index == 0 else "collapsed",
                           help='All words must appear in the chosen field; put a phrase in "quotes".')
        if index:
            cols[3].button("✕", key=f"sw_remove_{row_id}", on_click=_remove_row, args=(row_id,), help="Remove this row")

    a, b, c = st.columns([0.17, 0.17, 0.66])
    a.button("＋ Add search field", key="sw_add_row", on_click=_add_row)
    b.button("▣ Add date range" if not st.session_state.get("sw_dates_on") else "✕ Remove date range",
             key="sw_toggle_dates", on_click=_toggle_dates)
    year_from = year_to = None
    if st.session_state.get("sw_dates_on"):
        st.session_state.setdefault("sw_year_from", 2015)
        st.session_state.setdefault("sw_year_to", 2026)
        y1, y2, _ = st.columns([0.2, 0.2, 0.6])
        year_from = int(y1.number_input("Published from", 1900, 2100, step=1, key="sw_year_from"))
        year_to = int(y2.number_input("Published to", 1900, 2100, step=1, key="sw_year_to"))
    with st.expander("Advanced document search ›", expanded=False):
        st.caption("Field codes: " + ", ".join(sorted({sw.FIELDS[f][2] for f in options})) +
                   ", PUBYEAR. Example: TITLE-ABS-KEY(\"blood pressure\" stroke) AND NOT AUTH(smith) AND PUBYEAR > 2015")
        st.text_area("Advanced query", key="sw_advanced_text", height=80, label_visibility="collapsed",
                     placeholder="TITLE-ABS-KEY(...) AND AUTH(...) AND PUBYEAR > 2015")
        st.button("Apply to search rows", key="sw_apply_advanced", on_click=_apply_advanced)
        for error in st.session_state.get("sw_advanced_errors") or []:
            st.error("Advanced query not applied: " + error)

    rows = [{"op": st.session_state.get(f"sw_op_{rid}") if i else None,
             "field": st.session_state.get(f"sw_field_{rid}", sw.DEFAULT_FIELD),
             "terms": st.session_state.get(f"sw_terms_{rid}", "")} for i, rid in enumerate(_row_ids())]
    active = sw.active_rows(rows)
    if active or year_from or year_to:
        st.caption("Filter: " + sw.to_advanced_query(active, year_from, year_to))

    # Mapping onto the existing search configuration.
    if all_types:
        provider_facets = selected_provider_facets([], all_facets=True)
    else:
        provider_facets = selected_provider_facets(chosen)
    default_fields: list[str] = []
    for facet in FACET_TREE:  # the old default scope, used when no row has terms
        if facet["id"] in chosen:
            default_fields += [fid for fid, _ in facet["fields"]
                               if facet["id"] != "articles" or fid in ARTICLE_DEFAULT_FIELDS]
    return {
        "all_facets": all_types, "selected_categories": chosen or ["articles"],
        "selected_fields": list(dict.fromkeys([r["field"] for r in active] or default_fields)),
        "provider_facets": list(provider_facets),
        "run_articles": "articles" in chosen or all_types or not chosen,
        "search_within_rows": active, "year_from": year_from, "year_to": year_to,
    }
