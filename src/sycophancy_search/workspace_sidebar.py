"""ChatGPT-style project/chat navigation for the Research Workspace."""
from __future__ import annotations

from typing import Any

from .research_sessions import (add_session_note, duplicate_session, list_sessions, rename_session,
                                session_export_bytes, trash_session)
from .workspace_exports import chat_export_bytes, project_export_bytes



def _navigate(st, page: str, *, project_id: str | None = None, chat_id: str | None = None,
              paper_id: str | None = None) -> None:
    if project_id is not None:
        st.session_state["active_project"] = project_id
    if chat_id is not None:
        st.session_state["active_chat"] = chat_id
    if paper_id is not None:
        st.session_state["selected_saved_paper_id"] = paper_id
    if page == "New Research":
        st.session_state.pop("research_slot", None)  # back to the unfinished new question
    st.session_state["page"] = page
    st.rerun()


ROW_MENU_CSS = """
<style>
div[data-testid="stVerticalBlock"][class*="st-key-rowmenu_"],
[class*="st-key-rowmenu_"] div[data-testid="stVerticalBlock"] { gap: 0; }
[class*="st-key-rowmenu_"] button[data-testid^="stBaseButton"] {
    justify-content: flex-start; border: none; background: transparent; box-shadow: none;
    min-height: 1.85rem; height: 1.85rem; padding: 0 0.55rem; border-radius: 0.4rem; width: 100%; }
[class*="st-key-rowmenu_"] div[data-testid="stForm"] div[data-testid="stVerticalBlock"] { gap: 0.35rem; }
[class*="st-key-rowmenu_"] button[data-testid^="stBaseButton"] > div { justify-content: flex-start; width: 100%; }
[class*="st-key-rowmenu_"] button[data-testid^="stBaseButton"]:hover { background: rgba(49, 51, 63, 0.07); }
[class*="st-key-rowmenu_"] button[data-testid^="stBaseButton"] p { font-size: 0.92rem; }
[class*="st-key-menu_delete_"] button, [class*="st-key-menu_delete_"] button p { color: #c0392b; }
[class*="st-key-rowmenu_"] hr { margin: 0.3rem 0; }
[class*="st-key-rowmenu_"] div[data-testid="stForm"] { border: none; padding: 0.2rem 0.3rem; }
[class*="st-key-rowmenu_"] label p { font-size: 0.8rem; }
</style>
"""


def _menu_item(st, label: str, key: str, mode_key: str, mode: str, icon: str | None = None) -> None:
    st.button(label, key=key, icon=icon, type="tertiary", use_container_width=True,
              on_click=lambda: st.session_state.update({mode_key: mode}))


def _row_menu(st, store, kind: str, obj: dict[str, Any], projects: list[dict[str, Any]] | None = None,
              *, place: str = "", scope_id: str = "local") -> None:
    """A compact ⋯ menu: one line per action; a clicked action opens its small form in place."""
    oid = obj["id"]
    uid = place + oid  # a chat can be listed twice (its project and Recent)
    mode_key = f"menu_mode_{kind}_{uid}"
    mode = st.session_state.get(mode_key)
    back = lambda: st.session_state.pop(mode_key, None)
    if kind == "draft":
        from . import draft_autosave, research_sessions as drafts
    with st.popover("", icon=":material/more_horiz:", help=f"{kind.title()} actions"):
        with st.container(key=f"rowmenu_{kind}_{uid}"):
            if mode is None:
                _menu_item(st, "Rename", f"menu_rename_{kind}_{uid}", mode_key, "rename", ":material/edit:")
                _menu_item(st, "Write note", f"menu_note_{kind}_{uid}", mode_key, "note", ":material/sticky_note_2:")
                _menu_item(st, "Export  ›", f"menu_export_{kind}_{uid}", mode_key, "export", ":material/download:")
                if kind == "chat":
                    _menu_item(st, "Move to project  ›", f"menu_move_{kind}_{uid}", mode_key, "move",
                               ":material/drive_file_move:")
                # One draft per project page, so a draft cannot be duplicated.
                if kind != "draft" and st.button("Duplicate", key=f"{kind}_duplicate_{uid}", icon=":material/content_copy:",
                             type="tertiary", use_container_width=True):
                    try:
                        if kind == "research":
                            duplicate_session(store, scope_id, oid)
                        elif kind == "project":
                            clone = store.duplicate_project(oid)
                            st.session_state["active_project"] = clone["id"]
                        else:
                            clone = store.duplicate_chat(oid)
                            st.session_state["active_chat"] = clone["id"]
                            st.session_state["page"] = "Chats"
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Could not duplicate: {type(exc).__name__}: {exc}")
                st.divider()
                with st.container(key=f"menu_delete_{kind}_{uid}"):
                    _menu_item(st, "Delete", f"menu_delete_btn_{kind}_{uid}", mode_key, "delete", ":material/delete:")
                return
            st.button("‹ Back", key=f"menu_back_{kind}_{uid}", type="tertiary", on_click=back)
            if mode == "rename":
                with st.form(f"{kind}_rename_{uid}", border=False):
                    value = st.text_input("Name", value=obj.get("name" if kind == "project" else "title") or "")
                    if st.form_submit_button("Save"):
                        try:
                            if kind == "draft":
                                drafts.rename_draft(store, scope_id, oid, value)
                            elif kind == "research":
                                rename_session(store, scope_id, oid, value)
                            else:
                                (store.rename_project if kind == "project" else store.rename_chat)(oid, value)
                            back(); st.rerun()
                        except Exception as exc:
                            st.error(f"Rename failed: {type(exc).__name__}: {exc}")
            elif mode == "note":
                with st.form(f"{kind}_note_{uid}", border=False):
                    title = st.text_input("Title", value=f"{kind.title()} note")
                    body = st.text_area("Note", height=90)
                    if st.form_submit_button("Save note"):
                        try:
                            if kind == "draft":
                                drafts.add_draft_note(store, scope_id, oid, title, body)
                            elif kind == "research":
                                add_session_note(store, scope_id, oid, title, body)
                            else:
                                (store.add_project_note if kind == "project" else store.add_chat_note)(oid, title, body)
                            st.success("Note saved.")
                        except Exception as exc:
                            st.error(f"Note could not be saved: {type(exc).__name__}: {exc}")
            elif mode == "export":
                formats = ((("zip", "Complete project (ZIP)"), ("ris", "Saved papers (RIS)"),
                            ("bibtex", "Bibliography (BibTeX)"), ("csv", "Metadata (CSV)"),
                            ("markdown", "Notes (Markdown)"), ("json", "Project (JSON)")) if kind == "project" else
                           (("pdf", "PDF"), ("md", "Markdown"), ("docx", "DOCX"), ("txt", "TXT"),
                            ("sources_zip", "With sources (ZIP)")))
                if kind == "research":
                    formats = (("md", "Markdown"), ("json", "JSON"))
                elif kind == "draft":
                    formats = (("md", "Markdown"), ("txt", "TXT"), ("json", "JSON"))
                for fmt, label in formats:
                    try:
                        if kind == "draft":
                            data, mime, filename = drafts.draft_export_bytes(store, scope_id, oid, fmt)
                        elif kind == "research":
                            data, mime, filename = session_export_bytes(obj, fmt)
                        else:
                            data, mime, filename = (project_export_bytes if kind == "project" else chat_export_bytes)(store, oid, fmt)
                        st.download_button(label, data, file_name=filename, mime=mime, type="tertiary",
                                           icon=":material/description:", key=f"{kind}_export_{uid}_{fmt}")
                    except Exception as exc:
                        st.caption(f"{label}: unavailable ({type(exc).__name__})")
            elif mode == "move":
                destinations = [("No project", None)] + [(p["name"], p["id"]) for p in projects or []]
                for name, target in destinations:
                    if target == obj.get("project_id"):
                        continue
                    if st.button(name, key=f"chat_move_{uid}_{target}", type="tertiary", icon=":material/folder:",
                                 use_container_width=True):
                        try:
                            store.move_chat(oid, target)
                            back(); st.rerun()
                        except Exception as exc:
                            st.error(f"Chat could not be moved: {type(exc).__name__}: {exc}")
            elif mode == "delete":
                st.caption("Moves it to Trash" + (" with its chats." if kind == "project" else ".")
                           + " You can restore it from Trash.")
                if kind == "draft" and obj.get("slot") == "manuscript":
                    st.caption("This holds all the Write text for this project.")
                with st.container(key=f"menu_delete_confirm_{kind}_{uid}"):
                    if st.button("Delete", key=f"{kind}_trash_{uid}", icon=":material/delete:", type="tertiary",
                                 use_container_width=True):
                        try:
                            if kind == "draft":
                                drafts.trash_draft(store, scope_id, oid)
                                draft_autosave.forget(obj.get("project_id"), obj["slot"])
                            elif kind == "research":
                                trash_session(store, scope_id, oid)
                                if st.session_state.get("last_research_session_id") == oid:
                                    st.session_state.pop("last_research_session_id", None)
                                    st.session_state.pop("research_slot", None)
                                    st.session_state["last_result"] = None
                            elif kind == "project":
                                store.trash_project(oid)
                                if st.session_state.get("active_project") == oid:
                                    st.session_state["active_project"] = None
                            else:
                                store.trash_chat(oid)
                                if st.session_state.get("active_chat") == oid:
                                    st.session_state.pop("active_chat", None)
                            back(); st.rerun()
                        except Exception as exc:
                            st.error(f"Could not move to Trash: {type(exc).__name__}: {exc}")


def _project_actions(st, store, project: dict[str, Any]) -> None:
    _row_menu(st, store, "project", project)


def _chat_actions(st, store, chat: dict[str, Any], projects: list[dict[str, Any]]) -> None:
    _row_menu(st, store, "chat", chat, projects)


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


def _render_drafts(st, store, draft_scope: str) -> None:
    from .research_sessions import list_drafts
    try:
        drafts = list_drafts(store, draft_scope, limit=10)
    except (OSError, ValueError):
        return
    if not drafts:
        return
    st.markdown("**Unfinished drafts**")
    for draft in drafts:
        slot, project = draft["slot"], draft["project_id"]
        kind = {"manuscript": "Writing", "assistant": "Assistant"}.get(slot, "Chat" if slot.startswith("chat:") else "Research")
        text = " ".join(draft["text"].split()) or "Other saved versions"
        label = draft.get("title") or f"{kind}: {text}"
        row = st.columns([0.84, 0.16], vertical_alignment="center")
        with row[1]:
            _row_menu(st, store, "draft", {"id": draft["file"], "title": label[:120], "slot": slot,
                                           "project_id": project}, scope_id=draft_scope)
        if row[0].button(label[:52], key="draft_" + draft["file"], type="tertiary", use_container_width=True):
            if project and project != "unassigned":
                st.session_state["active_project"] = project
            if slot.startswith("chat:"):
                st.session_state["active_chat"] = slot.split(":", 1)[1]
                st.session_state["page"] = "Chats"
            elif slot in ("manuscript", "assistant"):
                st.session_state["page"] = "Write"
            else:
                st.session_state["page"] = "Research Facets" if draft["field"] == "facet_query" else "New Research"
                st.session_state["research_slot"] = [st.session_state.get("active_project"), slot]
            st.rerun()
        if draft["conflicts"]:
            with st.expander(f"Earlier versions kept ({len(draft['conflicts'])})"):
                for version in reversed(draft["conflicts"]):
                    st.code(version["value"], language=None, wrap_lines=True)


def render_sidebar(st, store, allowed_pages: list[str] | tuple[str, ...], *,
                  access=None, principal=None, raw_store=None, export_workspace_fn=None,
                  scope_id: str = "local", draft_scope: str | None = None) -> None:
    """ChatGPT-style sidebar: New Chat, work pages, a project tree, recent chats, workspace tools.

    Page ids (``nav_<id>`` keys) stay stable for sessions, permissions and tests.
    """
    allowed = set(allowed_pages)
    can_plan_write = bool(allowed & {"Plan & Write", "Research Map", "Write"})
    projects = store.list_projects()
    chats = store.list_chats()
    active_project = st.session_state.get("active_project")
    with st.sidebar:
        st.markdown(SIDEBAR_CSS + ROW_MENU_CSS, unsafe_allow_html=True)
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
            row = st.columns([0.84, 0.16], vertical_alignment="center")
            if row[0].button((chat.get("title") or "New chat")[:58], key="recent_chat_" + chat["id"], type="tertiary",
                             icon=":material/chat_bubble:", use_container_width=True):
                _navigate(st, "Chats", project_id=chat.get("project_id"), chat_id=chat["id"])
            with row[1]:
                _row_menu(st, store, "chat", chat, projects, place="recent_")
        if not chats:
            st.caption("No chats yet.")
        if len(chats) > 8 and st.button("Show more" if not st.session_state.get("show_all_recent") else "Show fewer",
                                         key="recent_show_more", type="tertiary"):
            st.session_state["show_all_recent"] = not st.session_state.get("show_all_recent", False)
            st.rerun()

        # Research sessions are created before provider work starts, so they remain
        # visible here even while searching or after a failed/interrupted run.
        try:
            research_sessions = list_sessions(store, scope_id, limit=20)
        except (OSError, ValueError):
            research_sessions = []
        st.markdown("**Recent research**")
        status_icon = {"searching": "◌", "completed": "✓", "failed": "!", "interrupted": "Ⅱ"}
        for research in research_sessions:
            label = f"{status_icon.get(research.get('status'), '•')} {research.get('title') or research.get('query') or 'Untitled research'}"
            row = st.columns([0.84, 0.16], vertical_alignment="center")
            if row[0].button(label[:62], key="recent_research_" + research["id"], type="tertiary",
                             icon=":material/travel_explore:", use_container_width=True):
                if research.get("project_id") != "unassigned":
                    st.session_state["active_project"] = research["project_id"]
                st.session_state["reopen_research_session_id"] = research["id"]
                st.session_state["page"] = "New Research"
                st.rerun()
            with row[1]:
                _row_menu(st, store, "research", research, scope_id=scope_id)
        if not research_sessions:
            st.caption("No research sessions yet.")

        _render_drafts(st, store, draft_scope or scope_id)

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
