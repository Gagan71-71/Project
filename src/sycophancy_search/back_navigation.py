"""The Back button: return to the page shown before this one.

Every way of changing page (sidebar, paper menus, "Next" buttons) ends in
``st.session_state["page"]``, so the history is built by watching that value
rather than by hooking each caller. A history entry also holds the papers that
had been sent to that page, so the page comes back as it was left.
"""
from __future__ import annotations

import inspect
from typing import Any, Iterable

from .ui_panels.evidence_actions import FOCUS_KEY, SELECTION_KEY

HISTORY_KEY = "nav_history"
CURRENT_KEY = "nav_current"
MAX_HISTORY = 50

TAB_MEMORY_KEY = "nav_tabs"
UPLOADS_KEY = "nav_uploads"
SEEDS_KEY = "nav_seeds"
OWNER_KEY = "nav_owner"
PROJECT_KEY = "nav_project"

# Streamlit forgets a widget's value once its page is no longer drawn. These are the
# boxes a user types or picks in. Buttons cannot be set from code, so none is listed;
# nor are passphrases or delete confirmations. A widget with a starting value must use
# prefilled() instead of value=, or keeping it would raise a Streamlit warning.
KEPT_WIDGETS = (
    "access_title", "access_doi", "access_abstract", "access_email",
    "hierarchical_query", "hierarchical_ocr", "figure_pages", "evidence_lab_saved_documents",
    "causal_graph_start", "causal_graph_end", "causal_graph_hops",
    "scientific_correction_field", "scientific_correction_original",
    "scientific_correction_value", "scientific_correction_note",
    "research_claim", "claim_evidence_json", "context_paper_text", "context_claim",
    "study_appraisal_question_type",
    "sr_protocol_question", "sr_protocol_databases", "sr_protocol_date", "sr_protocol_strategy",
    "sr_protocol_inclusion", "sr_protocol_exclusion", "sr_protocol_study_types", "sr_protocol_outcomes",
    "sr_protocol_screening", "sr_protocol_extraction", "sr_protocol_freeze",
    "sr_extraction_rows", "sr_allowed_fields",
    "prisma_identified", "prisma_duplicates", "prisma_screened", "prisma_excluded", "prisma_sought",
    "prisma_not_retrieved", "prisma_assessed", "prisma_full_excluded", "prisma_included",
    "plan_write_view", "research_map_import_json", "research_map_new_title", "research_map_new_description",
    "results_sort", "results_full_text_only",
    "visual_query_source", "visual_top_k", "visual_first_frame", "visual_index_path",
    "dataset_upload_licence", "dataset_upload_access_level", "dataset_upload_terms_url",
    "dataset_upload_conditions", "dataset_upload_source_url", "dataset_upload_source_doi",
    "dataset_upload_publication_id", "dataset_upload_schema_mode", "dataset_upload_schema_json",
    "dataset_upload_note_title", "dataset_upload_note_statements",
    "facet_collection_name", "collection_create_name", "collection_create_description", "collection_create_tags",
)
# Widgets drawn once per study or per paper.
STUDY_PREFIXES = (
    "study_synthesis_", "study_estimand_", "study_population_", "study_exposure_", "study_comparator_",
    "study_outcome_", "study_timeframe_", "study_analysis_method_",
)
KEPT_PREFIXES = STUDY_PREFIXES + ("causal_pdf_doi_", "pa_question_", "fix_title_", "fix_year_", "fix_doi_", "note_",
                                 "focus_question_", "focus_points_", "focus_careful_", "focus_uses_", "assistant_attach_")
PAPER_TICK_PREFIX = "sel_"  # the "Select" checkbox beside each listed paper
# Choices that only make sense in the project they were made in.
PROJECT_CHOICES = ("evidence_lab_saved_documents",)


def _is_kept(key: str, state: Any) -> bool:
    if key.startswith(PAPER_TICK_PREFIX):
        return SELECTION_KEY in state
    return key in KEPT_WIDGETS or key.startswith(KEPT_PREFIXES)


def keep_widget_values(state: Any) -> None:
    """Re-assign kept values so they outlive a visit to another page. Call before any widget."""
    project = state.get("active_project")
    if PROJECT_KEY in state and state[PROJECT_KEY] != project:
        for key in PROJECT_CHOICES:
            state.pop(key, None)
    state[PROJECT_KEY] = project
    for key in list(state.keys()):
        if _is_kept(str(key), state):
            state[key] = state[key]


def claim(state: Any, owner: str) -> None:
    """Drop everything remembered for someone else who used this browser tab."""
    if state.get(OWNER_KEY, owner) != owner:
        for key in list(state.keys()):
            if _is_kept(str(key), state) or str(key).startswith("nav_"):
                state.pop(key, None)
        state.pop(FOCUS_KEY, None)
        state.pop(SELECTION_KEY, None)
    state[OWNER_KEY] = owner


def forget(state: Any, prefixes: tuple[str, ...]) -> None:
    """Drop kept values that belonged to replaced content, such as an earlier set of studies."""
    for key in list(state.keys()):
        if str(key).startswith(prefixes):
            state.pop(key, None)


def prefilled(state: Any, key: str, default: Any) -> str:
    """Give a widget its starting value through state; returns the key for the widget.

    What the user typed is left alone until the starting value itself changes.
    """
    seeds = state.setdefault(SEEDS_KEY, {})
    if key not in state or seeds.get(key, default) != default:
        state[key] = default
    seeds[key] = default
    return key


def expander(st, label: str, key: str, **kwargs):
    """``st.expander`` that stays open across reruns.

    Without a key, a panel can be rebuilt (and so close) while someone is filling it in.
    Streamlit releases that take no expander key get the plain expander.
    """
    if "key" in inspect.signature(st.expander).parameters:
        kwargs["key"] = key
    return st.expander(label, **kwargs)


def tabs(st, labels: list[str], key: str):
    """st.tabs that opens on the tab last used. Older Streamlit gets plain tabs."""
    if "on_change" not in inspect.signature(st.tabs).parameters:
        return st.tabs(labels)
    memory = st.session_state.setdefault(TAB_MEMORY_KEY, {})
    if key not in st.session_state and memory.get(key) in labels:
        st.session_state[key] = memory[key]  # a changing default= would rebuild the tabs
    drawn = st.tabs(labels, key=key, on_change="rerun")
    memory[key] = st.session_state.get(key)
    return drawn


def uploader(st, label, *args, scope: str = "local", **kwargs):
    """st.file_uploader whose files are still there after a visit to another page.

    Streamlit cannot put a file back into the box, so the kept files are named
    under it, with a button to remove them.
    """
    key = kwargs.get("key")
    if not key:
        return st.file_uploader(label, *args, **kwargs)
    kept = st.session_state.setdefault(UPLOADS_KEY, {})
    slot = (scope, st.session_state.get("active_project"), key)

    def changed() -> None:  # runs only when the user adds or removes files
        value = st.session_state.get(key)
        if value:
            kept[slot] = value
        else:
            kept.pop(slot, None)

    value = st.file_uploader(label, *args, on_change=changed, **kwargs)
    held = kept.get(slot)
    if value or not held:
        return value
    files = held if isinstance(held, list) else [held]
    for item in files:
        item.seek(0)
    st.caption("Still attached: " + ", ".join(item.name for item in files))
    st.button("Remove", key=f"nav_drop_{key}", on_click=kept.pop, args=(slot, None))
    return held


def record(state: Any) -> None:
    """Note the page about to be drawn; when it changed, the one left behind joins the history."""
    page = state.get("page")
    current = state.get(CURRENT_KEY)
    if current and current["page"] != page:
        state[HISTORY_KEY] = [*state.get(HISTORY_KEY, []), current][-MAX_HISTORY:]
    state[CURRENT_KEY] = {"page": page, "focus": state.get(FOCUS_KEY)}


def go_back(state: Any, allowed: Iterable[str]) -> None:
    """Show the most recent earlier page this user may still open."""
    history = list(state.get(HISTORY_KEY, []))
    allowed = set(allowed)
    while history:
        entry = history.pop()
        if entry["page"] not in allowed or entry["page"] == state.get("page"):
            continue
        state["page"] = entry["page"]
        if entry["focus"]:
            state[FOCUS_KEY] = entry["focus"]
        else:
            state.pop(FOCUS_KEY, None)
        state[CURRENT_KEY] = entry  # arriving by Back must not add to the history
        break
    state[HISTORY_KEY] = history


def button(st, allowed: Iterable[str]) -> None:
    """The Back button at the top of the page."""
    st.button("Back", key="nav_back", icon=":material/arrow_back:",
              disabled=not st.session_state.get(HISTORY_KEY),
              on_click=go_back, args=(st.session_state, tuple(allowed)))
