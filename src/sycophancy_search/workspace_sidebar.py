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
    pid = project["id"]
    actions = st.columns(3)
    with actions[0]:
        with st.popover("✎", help="Rename project"):
            with st.form("project_rename_" + pid):
                name = st.text_input("Project name", value=project.get("name", ""))
                if st.form_submit_button("Save name"):
                    try:
                        store.rename_project(pid, name)
                        st.success("Project renamed.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Rename failed: {type(exc).__name__}: {exc}")
    with actions[1]:
        with st.popover("▤", help="Write a project note"):
            with st.form("project_note_" + pid):
                title = st.text_input("Note title", value="Project note")
                body = st.text_area("Note")
                if st.form_submit_button("Save note"):
                    try:
                        store.add_project_note(pid, title, body)
                        st.success("Note saved to project.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Note could not be saved: {type(exc).__name__}: {exc}")
    with actions[2]:
        with st.popover("⋯", help="Project actions"):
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
    cid = chat["id"]
    actions = st.columns(3)
    with actions[0]:
        with st.popover("✎", help="Rename chat"):
            with st.form("chat_rename_" + cid):
                title = st.text_input("Chat title", value=chat.get("title", ""))
                if st.form_submit_button("Save title"):
                    try:
                        store.rename_chat(cid, title)
                        st.success("Chat renamed.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Rename failed: {type(exc).__name__}: {exc}")
    with actions[1]:
        with st.popover("▤", help="Write a chat note"):
            with st.form("chat_note_" + cid):
                title = st.text_input("Note title", value="Chat note")
                body = st.text_area("Note")
                if st.form_submit_button("Save note"):
                    try:
                        store.add_chat_note(cid, title, body)
                        st.success("Note saved to chat.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Note could not be saved: {type(exc).__name__}: {exc}")
    with actions[2]:
        with st.popover("⋯", help="Chat actions"):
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

def render_sidebar(st, store, allowed_pages: list[str] | tuple[str, ...], *,
                  access=None, principal=None, raw_store=None, export_workspace_fn=None) -> None:
    """Render project/chat navigation and preserve stable research page ids."""
    from . import workspace_layout as layout

    allowed = set(allowed_pages)
    # These destinations remain available through contextual controls or workspace
    # integrations, but are not part of the stable role-filtered primary navigation.
    primary_allowed = allowed - {"Saved Papers", "Plugins", "Trash"}
    projects = store.list_projects()
    chats = store.list_chats()
    active_project = st.session_state.get("active_project")
    with st.sidebar:
        st.markdown("## Research Workspace")
        st.caption("Find sources, examine evidence, map directions, and write.")
        st.button("＋  New Chat", type="secondary", use_container_width=True, key="workspace_new_chat",
                  on_click=lambda: _navigate(st, "Chats", project_id=active_project,
                                             chat_id=store.create_chat("New chat", active_project)["id"]))
        with st.expander("Projects", expanded=True):
            with st.popover("＋ New Project"):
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
            if not projects:
                st.caption("No projects yet.")
            for project in projects:
                pid = project["id"]
                expanded_ids = set(st.session_state.get("expanded_project_ids", []))
                row = st.columns([0.57, 0.43])
                if row[0].button(("▾ " if pid in expanded_ids else "▸ ") + project["name"],
                                 key="project_toggle_" + pid, use_container_width=True):
                    if pid in expanded_ids:
                        expanded_ids.remove(pid)
                    else:
                        expanded_ids.add(pid)
                    st.session_state["expanded_project_ids"] = sorted(expanded_ids)
                    st.session_state["active_project"] = pid
                    st.rerun()
                with row[1]:
                    _project_actions(st, store, project)
                if pid in expanded_ids:
                    st.caption(project.get("description") or "Project")
                    saved = project.get("saved_items", [])
                    saved_open = st.session_state.get("expanded_saved_project") == pid
                    if st.button(f"▾ Saved Papers ({len(saved)})" if saved_open else f"▸ Saved Papers ({len(saved)})",
                                 key="project_saved_toggle_" + pid):
                        st.session_state["expanded_saved_project"] = None if saved_open else pid
                        st.rerun()
                    if saved_open:
                        if "Saved Papers" in allowed and st.button(f"All Papers ({len(saved)})", key="project_all_papers_" + pid):
                            _navigate(st, "Saved Papers", project_id=pid)
                        for deliverable in DELIVERABLES:
                            members = [x for x in saved if deliverable in (x.get("deliverables") or [])]
                            if members:
                                with st.expander(f"{deliverable} ({len(members)})", expanded=False):
                                    for paper in members:
                                        label = (paper.get("title") or "Untitled paper")[:58]
                                        if st.button(label, key=f"paper_{pid}_{paper.get('id')}_{deliverable}", use_container_width=True):
                                            _navigate(st, "Saved Papers", project_id=pid, paper_id=paper.get("id"))
                    reviews = [a for a in project.get("artifacts", []) if str(a.get("type", "")).startswith("systematic_review") or a.get("type") == "prisma_flow_audit"]
                    if "Systematic Review" in allowed and st.button(f"Systematic Reviews ({len(reviews)})", key="project_reviews_" + pid):
                        _navigate(st, "Systematic Review", project_id=pid)
                    project_chats = store.list_chats(project_id=pid)
                    chats_open = st.session_state.get("expanded_chat_project") == pid
                    if st.button(f"▾ Chats ({len(project_chats)})" if chats_open else f"▸ Chats ({len(project_chats)})",
                                 key="project_chats_toggle_" + pid):
                        st.session_state["expanded_chat_project"] = None if chats_open else pid
                        st.rerun()
                    if chats_open:
                        for chat in project_chats:
                            c1, c2 = st.columns([0.57, 0.43])
                            if c1.button(("● " if chat["id"] == st.session_state.get("active_chat") else "○ ") + (chat.get("title") or "New chat")[:42],
                                         key="chat_open_" + chat["id"], use_container_width=True):
                                _navigate(st, "Chats", project_id=pid, chat_id=chat["id"])
                            with c2:
                                _chat_actions(st, store, chat, projects)
                        if st.button("＋ New Chat in Project", key="new_chat_project_" + pid, use_container_width=True):
                            chat = store.create_chat("New chat", pid)
                            _navigate(st, "Chats", project_id=pid, chat_id=chat["id"])
        with st.expander("Recent", expanded=True):
            recent_limit = 20 if st.session_state.get("show_all_recent") else 8
            for chat in chats[:recent_limit]:
                if st.button((chat.get("title") or "New chat")[:58], key="recent_chat_" + chat["id"], use_container_width=True):
                    _navigate(st, "Chats", project_id=chat.get("project_id"), chat_id=chat["id"])
            if len(chats) > 8 and st.button("Show more" if not st.session_state.get("show_all_recent") else "Show fewer",
                                             key="recent_show_more"):
                st.session_state["show_all_recent"] = not st.session_state.get("show_all_recent", False)
                st.rerun()

        # Preserve stable page ids and role-filtered navigation keys.
        _nav_icons = {
            "Find & Collect Sources": "🔍", "Extract & Examine Evidence": "📋",
            "Research Quality Check": "✅", "Systematic Review": "📊",
            "New Research": "🔬", "Research Facets": "🧩",
            "Projects": "📁", "Research Map": "🗺️", "Write": "✍️",
            "Settings": "⚙️", "Plugins": "🔌", "Trash": "🗑️",
        }
        for group, members in layout.grouped_navigation(primary_allowed):
            st.markdown(f"**{group}**")
            for page_id in members:
                _label = layout.label_for(page_id)
                _icon = _nav_icons.get(_label, "")
                display_label = f"{_icon}  {_label}" if _icon else _label
                if st.button(display_label, use_container_width=True,
                             type="primary" if st.session_state.get("page") == page_id else "secondary",
                             key="nav_" + page_id):
                    _navigate(st, page_id, project_id=active_project if page_id in ("Projects", "Saved Papers", "Research Map") else None)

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
