"""The research assistant: a floating button that opens a panel on the right of every page."""
from __future__ import annotations

from typing import Any

import streamlit as st

from . import manuscript_assistant_panel as panel

OPEN_KEY = "assistant_open"
# Saved-paper selections made on the page, so "this paper" means the one the user is looking at.
SELECTED_KEYS = ("selected_saved_paper_id", "write_selected_paper")

FAB_CSS = """<style>
.st-key-assistant_fab{position:fixed;right:1.4rem;bottom:1.4rem;z-index:999990;width:auto!important}
.st-key-assistant_fab button{width:3.5rem;height:3.5rem;border-radius:50%;box-shadow:0 6px 18px rgba(0,0,0,.28)}
.st-key-assistant_fab button span{font-size:1.6rem}
</style>"""
DRAWER_CSS = """<style>
.st-key-assistant_drawer{position:fixed;top:3.75rem;right:0;bottom:0;width:min(430px,100vw)!important;
  z-index:999980;overflow-y:auto;overflow-x:hidden;flex-wrap:nowrap;padding:.8rem 1rem 1.2rem;
  background:BACKGROUND;border-left:1px solid rgba(128,128,128,.3);box-shadow:-10px 0 28px rgba(0,0,0,.12)}
.st-key-assistant_close_button{position:absolute;top:.8rem;right:.8rem;width:auto!important;z-index:1}
@media (min-width:1200px){[data-testid="stMainBlockContainer"]{padding-right:450px}}
</style>"""


def _background() -> str:
    theme = getattr(getattr(st, "context", None), "theme", None)
    return "#0e1117" if getattr(theme, "type", None) == "dark" else "#ffffff"


def _toggle(value: bool) -> None:
    st.session_state[OPEN_KEY] = value


def _attachments(store, pid: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Papers the user picks from their other projects, each with the project it came from."""
    others = {p["id"]: p for p in store.list_projects() if p.get("id") != pid and p.get("saved_items")}
    with st.expander("Attach from other projects"):
        if not others:
            st.caption("No other project has saved papers yet.")
            return []
        choices = {f"{project_id}:{item.get('id')}": (item, project)
                   for project_id, project in others.items() for item in project.get("saved_items", [])}
        key = f"assistant_attach_{pid}"
        if key in st.session_state:  # a paper or project removed since it was picked
            st.session_state[key] = [x for x in st.session_state[key] if x in choices]
        picked = st.multiselect(
            "Saved papers", list(choices), key=key,
            format_func=lambda c: f"{choices[c][0].get('title') or 'Untitled paper'} · {choices[c][1].get('name')}")
        st.caption("Their saved PDF, focus, review and analysis come with them. Nothing is copied into this project.")
    return [choices[x] for x in picked]


@st.fragment
def _body(store, draft_scope: str, page_drawn_for: tuple) -> None:
    """Runs on its own, so opening the panel or sending a message leaves the page as it is."""
    if (st.session_state.get("page"), st.session_state.get("active_project")) != page_drawn_for:
        st.rerun()  # a button in the panel moved to another page
    if not st.session_state.get(OPEN_KEY):
        st.markdown(FAB_CSS, unsafe_allow_html=True)
        with st.container(key="assistant_fab"):
            st.button("", icon=":material/forum:", key="assistant_open_button", type="primary",
                      help="Research assistant", on_click=_toggle, args=(True,))
        return
    st.markdown(DRAWER_CSS.replace("BACKGROUND", _background()), unsafe_allow_html=True)
    with st.container(key="assistant_drawer"):
        pid = st.session_state.get("active_project")
        try:
            project = store.get_project(pid) if pid else None
        except (FileNotFoundError, KeyError):
            project = None
        st.markdown("#### Research assistant")
        st.button("", icon=":material/close:", key="assistant_close_button", type="tertiary",
                     help="Close", on_click=_toggle, args=(False,))
        if project is None:
            st.caption("Create or choose a project to use the assistant.")
            return
        st.caption(f"Project: {project.get('name')}. Answers use what is saved here and what you attach; "
                   "nothing is fetched from the web.")
        attached = _attachments(store, pid)
        items = list(project.get("saved_items", []))
        wanted = next((st.session_state[k] for k in SELECTED_KEYS if st.session_state.get(k)), None)
        selected = next((x for x in items if x.get("id") == wanted), None)
        panel.render_assistant(store, project, items, selected, draft_scope=draft_scope, height=380,
                               attached=attached,
                               intro="Ask about your papers, your review or your focus notes, or attach a data file.")


def render(store, *, draft_scope: str = "local") -> None:
    """Call once on every run, at the same place, so the page below keeps its widgets."""
    with st.container(key="assistant_dock"):
        _body(store, draft_scope, (st.session_state.get("page"), st.session_state.get("active_project")))
