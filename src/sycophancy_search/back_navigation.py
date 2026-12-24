"""The Back button: return to the page shown before this one.

Every way of changing page (sidebar, paper menus, "Next" buttons) ends in
``st.session_state["page"]``, so the history is built by watching that value
rather than by hooking each caller. A history entry also holds the papers that
had been sent to that page, so the page comes back as it was left.
"""
from __future__ import annotations

from typing import Any, Iterable

from .ui_panels.evidence_actions import FOCUS_KEY, SELECTION_KEY

HISTORY_KEY = "nav_history"
CURRENT_KEY = "nav_current"
MAX_HISTORY = 50

# Streamlit forgets a widget's value once its page is no longer drawn. These are the
# boxes a user types or picks in on the evidence pages. Buttons and file uploaders
# cannot be set from code, and widgets declared with value= would warn, so neither is listed.
KEPT_WIDGETS = (
    "access_title", "access_doi", "access_abstract", "access_email",
    "hierarchical_query", "figure_pages", "evidence_lab_saved_documents",
    "scientific_correction_field", "scientific_correction_original",
    "scientific_correction_value", "scientific_correction_note",
    "research_claim", "claim_evidence_json", "context_paper_text", "context_claim",
    "assurance_split_records", "assurance_reviewer_labels", "assurance_third_reviewer",
    "assurance_evidence_profile", "assurance_sample_distribution", "assurance_study_appraisal",
    "assurance_benchmark_cases", "assurance_benchmark_split", "assurance_benchmark_reviewers",
    "assurance_benchmark_evidence",
    "prisma_identified", "prisma_duplicates", "prisma_screened", "prisma_excluded", "prisma_sought",
    "prisma_not_retrieved", "prisma_assessed", "prisma_full_excluded", "prisma_included",
)
PAPER_TICK_PREFIX = "sel_"  # the "Select" checkbox beside each listed paper


def keep_widget_values(state: Any) -> None:
    """Re-assign kept values so they outlive a visit to another page. Call before any widget."""
    ticks = [k for k in state.keys() if str(k).startswith(PAPER_TICK_PREFIX) and SELECTION_KEY in state]
    for key in (*KEPT_WIDGETS, *ticks):
        if key in state:
            state[key] = state[key]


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
