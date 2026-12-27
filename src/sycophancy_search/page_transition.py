"""Stop the previous view flashing under the next one.

Streamlit redraws a page element by element over what is already there, so while a
new view is still loading, the rest of the old one stays on screen. ``open_view``
draws each view in the other of two slots: the slot left behind is emptied before
anything new is drawn. The same view keeps its slot, so ordinary reruns do not
rebuild the page.
"""
from __future__ import annotations

from typing import Any

SHOWN_KEY = "view_shown"  # (slot number, identity of the view drawn in it)

# The project dropdown of each page. Its choice reaches active_project only after the
# page has started drawing, so the dropdown's own value is what shows the move.
_PROJECT_PICKERS = {
    "Plan & Write": ("Choose project_select", "Choose project for this output_select"),
    "Research Map": ("Choose project_select",),
    "Write": ("Choose project for this output_select",),
    "Saved Papers": ("Project_select",),
}

# Buttons and one-shot requests that replace the results on screen with other ones.
_REPLACES_RESULTS = (
    ("last_result", ("search_literature_submit", "rerun_research_session_id", "pending_search_query")),
    ("facet_result", ("facet_search_submit",)),
)


def view_identity(state: Any) -> tuple:
    """What the page is showing, read from state that is set before the page is drawn."""
    page = state.get("page")
    identity: list = [page]
    identity += [state.get(key) for key in _PROJECT_PICKERS.get(page, ())]
    if page == "Saved Papers":
        identity.append(state.get("active_project"))
    elif page == "Chats":
        identity.append(state.get("active_chat"))
    elif page in ("Plan & Write", "Research Map", "Write"):
        default = "Manuscript" if page == "Write" else "Research Map"
        seen = state.get("plan_write_page_seen") == page
        view = (state.get("plan_write_view") if seen else None) or default
        project = state.get("active_project")
        identity += [view, project]
        if view == "Manuscript":
            identity.append(state.get(f"write_deliverable_{project}"))
    return tuple(identity)


def open_view(st):
    """Return the container to draw the current view in; call once, before the page."""
    state = st.session_state
    slot, shown = state.get(SHOWN_KEY, (0, None))
    identity = view_identity(state)
    replaced = bool(state.get("reopen_research_session_id")) or any(
        state.get(result) and any(state.get(key) for key in triggers)
        for result, triggers in _REPLACES_RESULTS)
    if shown is not None and (identity != shown or replaced):
        slot = 1 - slot
    state[SHOWN_KEY] = (slot, identity)
    slots = (st.empty(), st.empty())  # both first: the unused one clears at once
    return slots[slot].container()


def settle(state: Any) -> None:
    """Call after the page is drawn, so a value the page filled in is not read as a move."""
    slot, _ = state.get(SHOWN_KEY, (0, None))
    state[SHOWN_KEY] = (slot, view_identity(state))
