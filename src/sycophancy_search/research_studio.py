"""Three-panel, project-aware manuscript workspace for the Streamlit application."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import streamlit as st


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _question_tags(paper: dict[str, Any], project: dict[str, Any]) -> list[str]:
    tags = paper.get("research_questions") or paper.get("question_tags") or paper.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    tags = [str(tag).strip() for tag in tags if str(tag).strip()]
    if tags:
        return tags[:5]
    doi = paper.get("doi")
    title = paper.get("title")
    for search in reversed(project.get("searches", [])):
        records = (search.get("result") or {}).get("papers", [])
        if any((doi and row.get("doi") == doi) or (title and row.get("title") == title) for row in records):
            query = str(search.get("query") or "").strip()
            if query:
                return [query]
    return ["Question tag not yet assigned"]


def _paper_key(paper: dict[str, Any]) -> str:
    return str(paper.get("id") or paper.get("doi") or paper.get("url") or paper.get("title") or "saved-paper")


def _save_editor(store, project_id: str, state_key: str, artifact_key: str) -> None:
    body = str(st.session_state.get(state_key, ""))
    artifact_id = st.session_state.get(artifact_key)
    project = store.get_project(project_id)
    artifact = next((row for row in project.get("artifacts", []) if row.get("id") == artifact_id), None)
    payload = {"content": body, "format": "markdown", "autosaved_at": _utc_now()}
    title = str(st.session_state.get("studio_manuscript_title") or "Working manuscript").strip() or "Working manuscript"
    if artifact is None:
        row = store.add_artifact(project_id, "manuscript", title, payload)
        st.session_state[artifact_key] = row["id"]
    else:
        changed = False
        if artifact.get("payload", {}).get("content") != body:
            store.update_artifact(project_id, artifact_id, payload, event_type="manuscript_autosaved")
            changed = True
        if artifact.get("title") != title:
            project["artifacts"] = [
                {**item, "title": title} if item.get("id") == artifact_id else item
                for item in project.get("artifacts", [])
            ]
            store.update_project(project)
    st.session_state["research_studio_saved_at"] = _utc_now()


def render_research_studio(store, project_id: str, chat_client_factory=None, chat_reply=None) -> None:
    """Render persistent saved-library / manuscript / assistant columns.

    Persistence is delegated to WorkspaceStore, which uses atomic JSON replacement
    and a cross-process FileLock. No browser localStorage or untrusted file path is used.
    """
    if not project_id:
        st.title("Write")
        st.info("Create or select a project first. Manuscripts, papers and notes are scoped to a project.")
        return

    project = store.get_project(project_id)
    st.title("Write")
    st.caption("Your saved research, manuscript and project-aware assistant in one workspace.")
    saved = sorted(project.get("saved_items", []), key=lambda row: row.get("saved_at") or "", reverse=True)
    artifacts = project.get("artifacts", [])
    manuscripts = [row for row in artifacts if row.get("type") == "manuscript"]
    notes = [row for row in artifacts if row.get("type") in {"research_note", "note"}]
    documents = [row for row in artifacts if row.get("type") == "source_document"]

    left, centre, right = st.columns([1.12, 1.72, 1.12], gap="medium")

    with left:
        st.subheader("Saved library")
        st.caption(f"{len(saved)} saved papers · {len(documents)} source documents · {len(notes)} notes")
        library_tab = st.radio("Library", ["Papers", "All materials"], horizontal=True, key="studio_library_tab")
        search_text = st.text_input("Search saved material", key="studio_library_search", placeholder="Title, DOI or question")
        question_options = sorted({tag for paper in saved for tag in _question_tags(paper, project)})
        selected_question = st.selectbox("Research question", ["All questions"] + question_options, key="studio_question_filter")
        filtered = []
        for paper in saved:
            tags = _question_tags(paper, project)
            haystack = " ".join([str(paper.get("title") or ""), str(paper.get("doi") or ""), *tags]).casefold()
            if search_text.casefold() not in haystack:
                continue
            if selected_question != "All questions" and selected_question not in tags:
                continue
            filtered.append(paper)
        if library_tab == "Papers":
            if not filtered:
                st.info("No saved papers match this filter. Save a search result to populate this library.")
            for paper in filtered:
                key = _paper_key(paper)
                with st.container(border=True):
                    st.markdown(f"**{paper.get('title') or 'Untitled paper'}**")
                    for tag in _question_tags(paper, project):
                        st.caption("↳ " + tag)
                    st.caption("Saved " + str(paper.get("saved_at") or "date unavailable"))
                    if paper.get("year"):
                        st.caption(f"Year: {paper['year']}")
                    if st.button("Open paper context", key="studio_open_" + key):
                        st.session_state["studio_selected_paper"] = key
                        st.rerun()
        else:
            for paper in filtered:
                st.markdown("📄 " + str(paper.get("title") or "Untitled paper"))
            for item in documents:
                st.markdown("📎 " + str(item.get("title") or "Source document"))
            for item in notes:
                st.markdown("📝 " + str(item.get("title") or "Research note"))
            for item in manuscripts:
                st.markdown("✍️ " + str(item.get("title") or "Manuscript"))

        selected_key = st.session_state.get("studio_selected_paper")
        selected_paper = next((paper for paper in saved if _paper_key(paper) == selected_key), None)
        if selected_paper is None and saved:
            selected_paper = saved[0]
            st.session_state["studio_selected_paper"] = _paper_key(selected_paper)
        st.divider()
        st.markdown("**Saved order**")
        st.caption("Newest saved first. Question tags are filters; a paper can answer multiple questions without being duplicated.")

    with centre:
        st.subheader("Manuscript")
        manuscript_options = {row.get("title", "Manuscript"): row for row in manuscripts}
        manuscript_names = ["New manuscript"] + list(manuscript_options)
        selected_manuscript_name = st.selectbox("Document", manuscript_names, key="studio_manuscript_selector")
        selected_manuscript = manuscript_options.get(selected_manuscript_name)
        state_key = "studio_editor_" + (selected_manuscript["id"] if selected_manuscript else "new")
        pending_citation = st.session_state.pop("studio_pending_citation", None)
        if pending_citation:
            st.session_state[state_key] = str(st.session_state.get(state_key, "")) + "\n\n" + pending_citation
        artifact_key = "studio_artifact_" + str(project_id)
        if selected_manuscript:
            st.session_state[artifact_key] = selected_manuscript["id"]
            if state_key not in st.session_state:
                st.session_state[state_key] = str((selected_manuscript.get("payload") or {}).get("content") or "")
        else:
            st.session_state.pop(artifact_key, None)
            st.session_state.setdefault(state_key, "")
        manuscript_title = st.text_input("Title", value=selected_manuscript_name if selected_manuscript else "Working manuscript", key="studio_manuscript_title")
        st.caption("Markdown editor · changes are persisted to the selected project")
        st.text_area(
            "Manuscript content",
            key=state_key,
            height=520,
            label_visibility="collapsed",
            on_change=_save_editor,
            args=(store, project_id, state_key, artifact_key),
        )
        saved_at = st.session_state.get("research_studio_saved_at")
        if saved_at:
            st.caption("Last saved: " + saved_at)
        if st.button("Save manuscript now", type="primary", use_container_width=True):
            if selected_manuscript and manuscript_title != selected_manuscript_name:
                st.warning("Rename support will be added with the document-management controls; content is saved under the existing title.")
            _save_editor(store, project_id, state_key, artifact_key)
            st.success("Manuscript saved to this project's workspace.")
            st.rerun()

        if selected_paper:
            st.divider()
            st.markdown("**Selected source for citation**")
            st.write(selected_paper.get("title") or "Untitled paper")
            st.caption("DOI: " + str(selected_paper.get("doi") or "Not recorded"))
            if st.button("Prepare citation insertion", use_container_width=True):
                doi = selected_paper.get("doi")
                year = selected_paper.get("year")
                title = selected_paper.get("title") or "Untitled paper"
                citation = f"[CITATION NEEDED: {title}"
                if year:
                    citation += f", {year}"
                if doi:
                    citation += f", DOI: {doi}"
                citation += "]"
                st.session_state["studio_pending_citation"] = citation
                st.rerun()

    with right:
        st.subheader("Research assistant")
        st.caption("Uses the active project context and clearly identifies missing evidence.")
        if selected_paper:
            st.markdown("**Selected paper**")
            st.write(selected_paper.get("title") or "Untitled paper")
            for tag in _question_tags(selected_paper, project):
                st.caption("Question: " + tag)
            abstract = str(selected_paper.get("abstract") or "")
            if abstract:
                st.markdown("**Available indexed text**")
                st.write(abstract[:3500] + ("…" if len(abstract) > 3500 else ""))
            else:
                st.warning("No abstract or extracted full text is stored for this saved record.")
        question = st.text_area("Ask about your paper or manuscript", key="studio_assistant_question", height=130,
                                placeholder="Explain this paper in the context of my research gap…")
        if st.button("Ask research assistant", type="primary", use_container_width=True, disabled=not question.strip()):
            try:
                from sycophancy_search.model_orchestration import OpenAICompatibleClient, project_chat_reply
                client = chat_client_factory() if chat_client_factory else OpenAICompatibleClient()
                reply = chat_reply(client, question.strip(), store.get_project(project_id), []) if chat_reply else project_chat_reply(client, question.strip(), store.get_project(project_id), [])
                st.session_state["studio_assistant_answer"] = reply
            except Exception as exc:
                st.session_state["studio_assistant_answer"] = (
                    f"Assistant unavailable: {type(exc).__name__}. Check the configured model/API endpoint and try again. "
                    "The assistant did not return an answer; do not assume a request was never transmitted merely because it failed."
                )
        if st.session_state.get("studio_assistant_answer"):
            st.markdown("**Answer**")
            st.write(st.session_state["studio_assistant_answer"])
        st.divider()
        st.markdown("**Evidence and source integrity**")
        if selected_paper:
            st.caption("DOI: " + str(selected_paper.get("doi") or "missing"))
            st.caption("URL: " + str(selected_paper.get("url") or "missing"))
            st.caption("Access: " + str(selected_paper.get("access_level") or "not recorded"))
            st.caption("Evidence completeness: " + str(selected_paper.get("evidence_completeness_status") or "not assessed"))
        st.info("A saved PDF is not automatically proof of full-text extraction. Full-text passages, page references and indexing must be present before the assistant claims complete-paper coverage.")
