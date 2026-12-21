"""ChatGPT-style project/chat navigation for the Research Workspace."""
from __future__ import annotations

from typing import Any

from .workspace_exports import chat_export_bytes, project_export_bytes


DELIVERABLES = ("Audiobook", "Article", "PPTX", "Synthesis", "Study Guide")


def _navigate(st, page: str, *, project_id: str | None = None, chat_id: str | None = None,
              paper_id: str | None = None) -> None:
    if project_id is not None:
        st.session_state["active_project"] = project_id
    if chat_id is not None:
        st.session_state["active_chat"] = chat_id
    if paper_id is not None:
        st.session_state["selected_saved_paper_id"] = paper_id
    st.session_state["page"] = page
    st.rerun()


def _project_actions(st, store, project: dict[str, Any]) -> None:
    """One ⋯ menu per project: rename, note, export, duplicate, delete."""
    pid = project["id"]
    with st.popover("", icon=":material/more_horiz:", help="Project actions"):
        with st.form("project_rename_" + pid):
            name = st.text_input("Rename project", value=project.get("name", ""))
            if st.form_submit_button("Save name"):
                try:
                    store.rename_project(pid, name)
                    st.success("Project renamed.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Rename failed: {type(exc).__name__}: {exc}")
        with st.form("project_note_" + pid):
            title = st.text_input("Note title", value="Project note")
            body = st.text_area("Write a note")
            if st.form_submit_button("Save note"):
                try:
                    store.add_project_note(pid, title, body)
                    st.success("Note saved to project.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Note could not be saved: {type(exc).__name__}: {exc}")
        st.markdown("**Export project**")
        for fmt, label in (("zip", "Complete project ZIP"), ("ris", "Saved papers (RIS)"),
                           ("bibtex", "Bibliography (BibTeX)"), ("csv", "Metadata (CSV)"),
                           ("markdown", "Project notes (Markdown)"), ("json", "Project JSON")):
            try:
                data, mime, filename = project_export_bytes(store, pid, fmt)
                st.download_button(label, data, file_name=filename, mime=mime, key=f"project_export_{pid}_{fmt}")
            except Exception as exc:
                st.caption(f"{label}: unavailable ({type(exc).__name__})")
        st.divider()
        if st.button("Duplicate project", key="project_duplicate_" + pid):
            try:
                clone = store.duplicate_project(pid)
                st.session_state["active_project"] = clone["id"]
                st.success("Project duplicated.")
                st.rerun()
            except Exception as exc:
                st.error(f"Project could not be duplicated: {type(exc).__name__}: {exc}")
        confirm = st.checkbox("Confirm move to Trash", key="project_trash_confirm_" + pid)
        if st.button("Delete project", key="project_trash_" + pid, disabled=not confirm):
            try:
                store.trash_project(pid)
                if st.session_state.get("active_project") == pid:
                    st.session_state["active_project"] = None
                st.success("Project and its chats moved to Trash.")
                st.rerun()
            except Exception as exc:
                st.error(f"Project could not be moved to Trash: {type(exc).__name__}: {exc}")


def _chat_actions(st, store, chat: dict[str, Any], projects: list[dict[str, Any]]) -> None:
    """One ⋯ menu per chat: rename, note, export, move, duplicate, delete."""
    cid = chat["id"]
    with st.popover("", icon=":material/more_horiz:", help="Chat actions"):
        with st.form("chat_rename_" + cid):
            title = st.text_input("Rename chat", value=chat.get("title", ""))
            if st.form_submit_button("Save title"):
                try:
                    store.rename_chat(cid, title)
                    st.success("Chat renamed.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Rename failed: {type(exc).__name__}: {exc}")
        with st.form("chat_note_" + cid):
            title = st.text_input("Note title", value="Chat note")
            body = st.text_area("Write a note")
            if st.form_submit_button("Save note"):
                try:
                    store.add_chat_note(cid, title, body)
                    st.success("Note saved to chat.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Note could not be saved: {type(exc).__name__}: {exc}")
        st.markdown("**Export chat**")
        for fmt, label in (("pdf", "PDF"), ("md", "Markdown"), ("docx", "DOCX"),
                           ("txt", "TXT"), ("sources_zip", "Export with sources (ZIP)")):
            try:
                data, mime, filename = chat_export_bytes(store, cid, fmt)
                st.download_button(label, data, file_name=filename, mime=mime, key=f"chat_export_{cid}_{fmt}")
            except Exception as exc:
                st.caption(f"{label}: unavailable ({type(exc).__name__})")
        st.divider()
        destinations = [("No project", None)] + [(p["name"], p["id"]) for p in projects]
        labels = [row[0] for row in destinations]
        current = next((i for i, row in enumerate(destinations) if row[1] == chat.get("project_id")), 0)
        selected = st.selectbox("Move to project", labels, index=current, key="chat_move_select_" + cid)
        if st.button("Move chat", key="chat_move_" + cid):
            try:
                store.move_chat(cid, dict(destinations)[selected])
                st.success("Chat moved.")
                st.rerun()
            except Exception as exc:
                st.error(f"Chat could not be moved: {type(exc).__name__}: {exc}")
        if st.button("Duplicate chat", key="chat_duplicate_" + cid):
            try:
                clone = store.duplicate_chat(cid)
                st.session_state["active_chat"] = clone["id"]
                st.session_state["page"] = "Chats"
                st.rerun()
            except Exception as exc:
                st.error(f"Chat could not be duplicated: {type(exc).__name__}: {exc}")
        confirm = st.checkbox("Confirm move to Trash", key="chat_trash_confirm_" + cid)
        if st.button("Delete chat", key="chat_trash_" + cid, disabled=not confirm):
            try:
                store.trash_chat(cid)
                if st.session_state.get("active_chat") == cid:
                    st.session_state.pop("active_chat", None)
                st.success("Chat moved to Trash.")
                st.rerun()
            except Exception as exc:
                st.error(f"Chat could not be moved to Trash: {type(exc).__name__}: {exc}")


SIDEBAR_CSS = """
<style>
section[data-testid="stSidebar"] div[data-testid="stVerticalBlock"] { gap: 0.15rem; }
section[data-testid="stSidebar"] button[data-testid^="stBaseButton"] {
    justify-content: flex-start; text-align: left; border: none; background: transparent;
    padding: 0.3rem 0.55rem; min-height: 2.1rem; border-radius: 0.5rem; box-shadow: none; }
section[data-testid="stSidebar"] button[data-testid^="stBaseButton"] > div { justify-content: flex-start; width: 100%; }
section[data-testid="stSidebar"] button[data-testid^="stBaseButton"] p { font-size: 0.95rem; text-align: left; }
section[data-testid="stSidebar"] button[data-testid="stBaseButton-tertiary"] { color: inherit; }
section[data-testid="stSidebar"] button[data-testid="stPopoverButton"] {
    border: none; background: transparent; box-shadow: none; padding: 0.2rem 0.35rem; min-height: 2rem; }
section[data-testid="stSidebar"] button[data-testid="stPopoverButton"]:hover { background: rgba(49, 51, 63, 0.07); }
section[data-testid="stSidebar"] button[data-testid="stPopoverButton"] div[aria-hidden="true"] { display: none; }
section[data-testid="stSidebar"] button[data-testid^="stBaseButton"]:hover { background: rgba(49, 51, 63, 0.07); }
section[data-testid="stSidebar"] button[data-testid="stBaseButton-primary"] {
    background: rgba(49, 51, 63, 0.10); color: inherit; font-weight: 600; }
section[data-testid="stSidebar"] .st-key-workspace_new_chat button {
    background: #8c1d40; color: #fff; font-weight: 600; margin: 0.3rem 0 0.6rem; }
section[data-testid="stSidebar"] .st-key-workspace_new_chat button > div { justify-content: center; }
section[data-testid="stSidebar"] .st-key-workspace_new_chat button:hover { background: #6f1733; color: #fff; }
section[data-testid="stSidebar"] .st-key-nav_Projects, section[data-testid="stSidebar"] .st-key-nav_Chats { margin-top: 0.7rem; }
section[data-testid="stSidebar"] .sidebar-heading {
    font-size: 0.78rem; font-weight: 600; letter-spacing: 0.02em; color: rgba(49, 51, 63, 0.6);
    margin: 0.9rem 0 0.1rem 0.55rem; }
</style>
"""

PAGE_ICONS = {
    "New Research": ":material/search:", "Plan & Write": ":material/edit_note:", "Projects": ":material/folder:",
    "Chats": ":material/history:", "Settings": ":material/settings:", "Plugins": ":material/extension:",
    "Trash": ":material/delete:", "Access Admin": ":material/admin_panel_settings:",
}
# Sidebar order (ChatGPT style): work at the top, workspace tools at the bottom. The evidence
# tools open from papers, Research Map and Write are views of Plan & Write, Source Tools opens
# from New Research and Saved Papers from each project, so none of them is listed here.
SIDEBAR_TOP = ("New Research", "Plan & Write")
SIDEBAR_BOTTOM = ("Settings", "Plugins", "Trash", "Access Admin")


def _heading(st, text: str) -> None:
    st.markdown(f'<div class="sidebar-heading">{text}</div>', unsafe_allow_html=True)


def _nav_button(st, page_id: str, label: str, active_project: str | None) -> None:
    if st.button(label, key="nav_" + page_id, icon=PAGE_ICONS.get(page_id), use_container_width=True,
                 type="primary" if st.session_state.get("page") == page_id else "tertiary"):
        _navigate(st, page_id, project_id=active_project if page_id in ("Projects", "Plan & Write") else None)


def render_sidebar(st, store, allowed_pages: list[str] | tuple[str, ...], *,
                  access=None, principal=None, raw_store=None, export_workspace_fn=None) -> None:
    """ChatGPT-style sidebar: New Chat, work pages, a project tree, recent chats, workspace tools.

    Page ids (``nav_<id>`` keys) stay stable for sessions, permissions and tests.
    """
    allowed = set(allowed_pages)
    can_plan_write = bool(allowed & {"Plan & Write", "Research Map", "Write"})
    projects = store.list_projects()
    chats = store.list_chats()
    active_project = st.session_state.get("active_project")
    with st.sidebar:
        st.markdown(SIDEBAR_CSS, unsafe_allow_html=True)
        st.markdown("### :material/science: Research Workspace")
        st.button("New Chat", icon=":material/edit_square:", type="secondary", use_container_width=True,
                  key="workspace_new_chat",
                  on_click=lambda: _navigate(st, "Chats", project_id=active_project,
                                             chat_id=store.create_chat("New chat", active_project)["id"]))
        for page_id in SIDEBAR_TOP:
            if page_id in allowed or (page_id == "Plan & Write" and can_plan_write):
                _nav_button(st, page_id, page_id, active_project)

        # ---------------------------------------------------------------- Projects
        head = st.columns([0.62, 0.19, 0.19], vertical_alignment="center")
        with head[0]:
            if "Projects" in allowed:
                _nav_button(st, "Projects", "Projects", active_project)
            else:
                _heading(st, "Projects")
        with head[1].popover("", icon=":material/search:", help="Find a project"):
            st.text_input("Find a project", key="sidebar_project_filter", placeholder="Project name")
        with head[2].popover("", icon=":material/add:", help="New project"):
            with st.form("workspace_create_project"):
                name = st.text_input("Project name")
                description = st.text_area("Description")
                if st.form_submit_button("Create project"):
                    try:
                        project = store.create_project(name, description)
                        st.session_state["active_project"] = project["id"]
                        st.success("Project created.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Project could not be created: {type(exc).__name__}: {exc}")
        needle = str(st.session_state.get("sidebar_project_filter") or "").strip().casefold()
        shown_projects = [p for p in projects if not needle or needle in str(p.get("name", "")).casefold()]
        if not projects:
            st.caption("No projects yet. Use + to create one.")
        elif not shown_projects:
            st.caption("No project matches that name.")
        for project in shown_projects:
            pid = project["id"]
            expanded_ids = set(st.session_state.get("expanded_project_ids", []))
            is_open = pid in expanded_ids
            row = st.columns([0.84, 0.16], vertical_alignment="center")
            if row[0].button(project["name"], key="project_toggle_" + pid, use_container_width=True,
                             icon=":material/expand_more:" if is_open else ":material/chevron_right:",
                             type="primary" if pid == active_project and is_open else "tertiary"):
                if is_open:
                    expanded_ids.remove(pid)
                else:
                    expanded_ids.add(pid)
                st.session_state["expanded_project_ids"] = sorted(expanded_ids)
                st.session_state["active_project"] = pid
                st.rerun()
            with row[1]:
                _project_actions(st, store, project)
            if not is_open:
                continue
            _, tree = st.columns([0.08, 0.92])
            with tree:
                saved = project.get("saved_items", [])
                # Deliverable grouping and the evidence tools live on the Saved Papers page.
                if "Saved Papers" in allowed and st.button(f"Saved Papers ({len(saved)})", key="project_saved_open_" + pid,
                                                           icon=":material/bookmarks:", type="tertiary",
                                                           use_container_width=True):
                    _navigate(st, "Saved Papers", project_id=pid)
                project_chats = store.list_chats(project_id=pid)
                chats_open = st.session_state.get("expanded_chat_project") == pid
                if st.button(f"Chats ({len(project_chats)})", key="project_chats_toggle_" + pid, type="tertiary",
                             icon=":material/expand_more:" if chats_open else ":material/chevron_right:",
                             use_container_width=True):
                    st.session_state["expanded_chat_project"] = None if chats_open else pid
                    st.rerun()
                if chats_open:
                    for chat in project_chats:
                        c1, c2 = st.columns([0.84, 0.16], vertical_alignment="center")
                        if c1.button((chat.get("title") or "New chat")[:42], key="chat_open_" + chat["id"],
                                     icon=":material/chat_bubble:", use_container_width=True,
                                     type="primary" if chat["id"] == st.session_state.get("active_chat")
                                     and st.session_state.get("page") == "Chats" else "tertiary"):
                            _navigate(st, "Chats", project_id=pid, chat_id=chat["id"])
                        with c2:
                            _chat_actions(st, store, chat, projects)
                    if st.button("New Chat in Project", key="new_chat_project_" + pid, icon=":material/add:",
                                 type="tertiary", use_container_width=True):
                        chat = store.create_chat("New chat", pid)
                        _navigate(st, "Chats", project_id=pid, chat_id=chat["id"])

        # ---------------------------------------------------------------- Recent chats
        if "Chats" in allowed:
            _nav_button(st, "Chats", "Recent", active_project)
        else:
            _heading(st, "Recent")
        recent_limit = 20 if st.session_state.get("show_all_recent") else 8
        for chat in chats[:recent_limit]:
            if st.button((chat.get("title") or "New chat")[:58], key="recent_chat_" + chat["id"], type="tertiary",
                         icon=":material/chat_bubble:", use_container_width=True):
                _navigate(st, "Chats", project_id=chat.get("project_id"), chat_id=chat["id"])
        if not chats:
            st.caption("No chats yet.")
        if len(chats) > 8 and st.button("Show more" if not st.session_state.get("show_all_recent") else "Show fewer",
                                         key="recent_show_more", type="tertiary"):
            st.session_state["show_all_recent"] = not st.session_state.get("show_all_recent", False)
            st.rerun()

        # ---------------------------------------------------------------- workspace tools
        st.divider()
        for page_id in SIDEBAR_BOTTOM:
            if page_id in allowed:
                _nav_button(st, page_id, page_id, active_project)

        if access is None:
            from .ui_role import is_tester
            if is_tester():
                st.caption("Tester view · diagnostic details are hidden.")
            st.caption("Workspace data is stored locally in the project folder.")
        else:
            from .access_control.roles import has_permission
            if not has_permission(principal.role, "view.diagnostics"):
                st.caption("Tester view · diagnostic details are hidden.")
            st.caption(f"Signed in as {principal.email} ({principal.role}).")
            if export_workspace_fn is not None and raw_store is not None:
                from .access_control.roles import has_permission
                if has_permission(principal.role, "workspace.export"):
                    st.download_button("Export this workspace",
                        export_workspace_fn(raw_store, access.registry, principal.workspace_id),
                        file_name="workspace-export.zip", mime="application/zip", key="access_workspace_export",
                        on_click=lambda: access.log("data.export", principal, resource_kind="export",
                                                     resource_id=principal.workspace_id, detail={"surface": "app"}))
            if st.button("Sign out", key="access_sign_out"):
                access.accounts.revoke_session(principal.session_id, reason="logout")
                access.log("auth.logout", principal, detail={"surface": "app"})
                st.session_state.pop("access_session_token", None)
                st.rerun()
