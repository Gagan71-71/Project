"""Three-panel, project-aware manuscript workspace for the Streamlit application."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import streamlit as st

from sycophancy_search.research_studio_features import evidence_citation, markdown_wrap, progress_forecast, record_contribution, save_scratchpad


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


def _save_editor(store, project_id: str, state_key: str, artifact_key: str, title_key: str) -> None:
    body = str(st.session_state.get(state_key, ""))
    artifact_id = st.session_state.get(artifact_key)
    project = store.get_project(project_id)
    artifact = next((row for row in project.get("artifacts", []) if row.get("id") == artifact_id), None)
    payload = {"content": body, "format": "markdown", "autosaved_at": _utc_now()}
    title = str(st.session_state.get(title_key) or "Working manuscript").strip() or "Working manuscript"
    if artifact is None:
        row = store.add_artifact(project_id, "manuscript", title, payload)
        st.session_state[artifact_key] = row["id"]
    else:
        if artifact.get("payload", {}).get("content") != body:
            store.update_artifact(project_id, artifact_id, payload, event_type="manuscript_autosaved")
        if artifact.get("title") != title:
            # Reload after update_artifact: its revision write must not be overwritten
            # by the stale project snapshot read at the start of this callback.
            project = store.get_project(project_id)
            project["artifacts"] = [
                {**item, "title": title} if item.get("id") == artifact_id else item
                for item in project.get("artifacts", [])
            ]
            store.update_project(project)
    st.session_state["research_studio_saved_at"] = _utc_now()


def _extract_and_save_pdf(store, project_id: str, uploaded_file) -> dict[str, Any]:
    """Extract an uploaded PDF with page provenance and persist it inside the project."""
    import os
    import tempfile
    from pathlib import Path
    from sycophancy_search.fast_pdf_extraction import extract_pdf, to_evidence_chunks

    content = uploaded_file.getvalue()
    if not content or len(content) > 50 * 1024 * 1024:
        raise ValueError("PDF must be non-empty and no larger than 50 MB.")
    if not content.startswith(b"%PDF-"):
        raise ValueError("The uploaded file does not have a valid PDF signature.")
    fd, path = tempfile.mkstemp(suffix=".pdf")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
        extracted = extract_pdf(
            path, ocr_if_needed=True,
            cache_dir=store.root.parent / "extraction_cache",
        )
    finally:
        Path(path).unlink(missing_ok=True)
    chunks = to_evidence_chunks(extracted)
    pages = extracted.get("pages", [])
    extraction_record = {
        "page_count": extracted.get("page_count", len(pages)),
        "characters_extracted": extracted.get("characters_extracted", sum(len(p.get("text", "")) for p in pages)),
        "pages": pages,
        "full_text": "\\n\\n".join(str(page.get("text", "")) for page in pages),
        "ocr_pages": [page.get("page") for page in pages if page.get("method") == "ocr"],
        "ocr_errors": extracted.get("extraction_warnings", []),
    }
    artifact = store.save_document(project_id, uploaded_file.name, content, extraction_record, chunks)
    return {"artifact": artifact, "extraction": extraction_record, "evidence_chunks": chunks}


def _apa_author_string(authors: Any) -> str:
    """Format available author metadata conservatively; never invent names."""
    if not authors:
        return ""
    if isinstance(authors, str):
        names = [part.strip() for part in authors.replace(" and ", ";").split(";") if part.strip()]
    elif isinstance(authors, list):
        names = []
        for author in authors:
            if isinstance(author, str) and author.strip():
                names.append(author.strip())
            elif isinstance(author, dict):
                name = author.get("name") or " ".join(
                    str(author.get(key) or "").strip()
                    for key in ("given", "family")
                ).strip()
                if name:
                    names.append(name)
    else:
        return ""
    formatted = []
    for name in names[:20]:
        if "," in name:
            formatted.append(name)
        else:
            bits = name.split()
            if len(bits) == 1:
                formatted.append(bits[0])
            else:
                formatted.append(bits[-1] + ", " + " ".join(part[0] + "." for part in bits[:-1]))
    if len(formatted) == 1:
        return formatted[0]
    if len(formatted) == 2:
        return formatted[0] + ", & " + formatted[1]
    if len(formatted) <= 20:
        return ", ".join(formatted[:-1]) + ", & " + formatted[-1]
    return ", ".join(formatted[:19]) + ", … " + formatted[-1]


def _apa7_reference(paper: dict[str, Any]) -> tuple[str, list[str]]:
    """Build APA-like reference only from supplied metadata and report omissions."""
    missing = []
    authors = _apa_author_string(paper.get("authors") or paper.get("author"))
    if not authors:
        authors = "[Author metadata missing]"
        missing.append("authors")
    year = str(paper.get("year") or "[n.d.]")
    if year == "[n.d.]":
        missing.append("year")
    title = str(paper.get("title") or "[Title missing]")
    if title == "[Title missing]":
        missing.append("title")
    venue = str(paper.get("journal") or paper.get("venue") or paper.get("publication") or "")
    if not venue:
        missing.append("journal / venue")
    doi = str(paper.get("doi") or "").strip()
    url = str(paper.get("url") or "").strip()
    reference = f"{authors} ({year}). {title}."
    if venue:
        reference += f" *{venue}*."
    if paper.get("volume"):
        reference += f" *{paper['volume']}*"
        if paper.get("issue"):
            reference += f"({paper['issue']})"
        reference += "."
    if paper.get("pages"):
        reference += f" {paper['pages']}."
    if doi:
        reference += " https://doi.org/" + doi.removeprefix("https://doi.org/")
    elif url:
        reference += " " + url
    else:
        missing.append("DOI / URL")
    return reference, missing


def _render_highlighted_page(page_text: str, chunks: list[dict[str, Any]]) -> None:
    """Render escaped source text with exact stored evidence quotes highlighted."""
    import html
    text_value = str(page_text or "")
    quotes = []
    for chunk in chunks:
        quote = str(chunk.get("text") or chunk.get("quote") or "").strip()
        if quote and quote in text_value:
            quotes.append(quote)
    escaped = html.escape(text_value)
    for quote in sorted(set(quotes), key=len, reverse=True):
        escaped_quote = html.escape(quote)
        escaped = escaped.replace(escaped_quote, f'<mark>{escaped_quote}</mark>')
    st.markdown(
        '<div style="white-space:pre-wrap;line-height:1.55;max-height:520px;overflow:auto;padding:12px;border:1px solid #8885;border-radius:8px">'
        + escaped + "</div>",
        unsafe_allow_html=True,
    )


def _build_supervisor_brief(project: dict[str, Any]) -> str:
    """Create a factual project-status brief from saved records, without model invention."""
    artifacts = project.get("artifacts", [])
    papers = project.get("saved_items", [])
    tasks = [row for row in artifacts if row.get("type") == "research_task"]
    documents = [row for row in artifacts if row.get("type") == "source_document"]
    manuscripts = [row for row in artifacts if row.get("type") == "manuscript"]
    lines = [
        "# Research project briefing",
        "",
        f"**Project:** {project.get('name') or 'Untitled project'}",
        f"**Generated:** {_utc_now()}",
        "",
        "## Project purpose",
        str(project.get("description") or "No project description has been recorded."),
        "",
        "## Current manuscript",
    ]
    if manuscripts:
        for manuscript in manuscripts:
            lines.append(f"- **{manuscript.get('title') or 'Untitled manuscript'}** — {len(str((manuscript.get('payload') or {}).get('content') or ''))} characters saved.")
    else:
        lines.append("- No manuscript artifact has been saved.")
    lines.extend(["", "## Research library"])
    if papers:
        for paper in papers:
            lines.append(f"- {paper.get('title') or 'Untitled paper'} (year: {paper.get('year') or 'not recorded'}; DOI: {paper.get('doi') or 'not recorded'}; evidence status: {paper.get('evidence_completeness_status') or 'not assessed'}).")
    else:
        lines.append("- No saved papers.")
    lines.extend(["", "## Source documents and extraction"])
    if documents:
        for document in documents:
            payload = document.get("payload") or {}
            lines.append(
                f"- {document.get('title') or 'Source PDF'} — {payload.get('page_count', 0)} pages; "
                f"{payload.get('characters_extracted', 0)} extracted characters; "
                f"{len(payload.get('evidence_chunks') or [])} evidence chunks; "
                f"review status: {payload.get('review_status', 'not reviewed')}."
            )
    else:
        lines.append("- No source PDFs have been extracted into this project.")
    lines.extend(["", "## Tasks and milestones"])
    if tasks:
        for task in tasks:
            payload = task.get("payload") or {}
            lines.append(
                f"- **{task.get('title') or 'Task'}** — {payload.get('status', 'todo')}; "
                f"owner: {payload.get('owner') or 'unassigned'}; "
                f"due: {payload.get('due_date') or 'not set'}; "
                f"sprint: {payload.get('sprint') or 'unassigned'}."
            )
    else:
        lines.append("- No research tasks have been recorded.")
    lines.extend([
        "",
        "## Evidence and reporting limitations",
        "- A saved bibliographic record or abstract is not proof of full-text access.",
        "- Extracted text and evidence chunks require page-by-page source review before publication.",
        "- Citation metadata gaps must be resolved against the publisher or authoritative index.",
        "- This briefing reports saved project state; it does not independently validate research findings.",
    ])
    return "\\n".join(lines)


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
    contributions = [row for row in artifacts if row.get("type") == "research_contribution"]
    scratchpads = [row for row in artifacts if row.get("type") == "research_scratchpad"]
    saved_scratchpad = (scratchpads[-1].get("payload") or {}).get("content", "") if scratchpads else ""

    st.markdown("#### Research notes")
    scratchpad_key = "studio_scratchpad_" + str(project_id)
    if scratchpad_key not in st.session_state:
        st.session_state[scratchpad_key] = saved_scratchpad
    st.text_area("Quick notes / scribble pad", key=scratchpad_key, height=100,
                 placeholder="Capture an idea, question, reminder or rough thought…")
    if st.button("Save notes", key="studio_save_scratchpad"):
        save_scratchpad(store, project_id, st.session_state[scratchpad_key])
        st.success("Research notes saved.")
    st.caption("Notes are private to this project workspace. Record a contribution below when working in a team.")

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
        if selected_paper and selected_paper.get("id"):
            st.markdown("**Research-question tags**")
            tag_key = "studio_tags_" + str(selected_paper["id"])
            existing_tags = selected_paper.get("research_questions") or []
            if isinstance(existing_tags, str):
                existing_tags = [existing_tags]
            st.text_area(
                "One research question per line",
                value="\\n".join(str(tag) for tag in existing_tags),
                key=tag_key,
                height=90,
            )
            if st.button("Save question tags", key="studio_save_tags", use_container_width=True):
                tags = list(dict.fromkeys(
                    line.strip() for line in st.session_state.get(tag_key, "").splitlines()
                    if line.strip()
                ))
                store.update_saved_item(project_id, selected_paper["id"], {"research_questions": tags})
                st.success("Research-question tags saved.")
                st.rerun()
        st.divider()
        st.markdown("**Saved order**")
        st.caption("Newest saved first. Question tags are filters; a paper can answer multiple questions without being duplicated.")
        st.divider()
        st.markdown("**Add a source PDF**")
        source_pdf = st.file_uploader("Upload PDF into this project", type=["pdf"], key="studio_source_pdf")
        if source_pdf and st.button("Extract and save source PDF", key="studio_extract_pdf", use_container_width=True):
            try:
                with st.spinner("Extracting pages and evidence passages…"):
                    result = _extract_and_save_pdf(store, project_id, source_pdf)
                st.session_state["studio_last_extracted_artifact"] = result["artifact"]["id"]
                st.success(
                    f"Saved {result['artifact']['title']} · "
                    f"{result['extraction']['page_count']} pages · "
                    f"{len(result['evidence_chunks'])} evidence chunks."
                )
                st.rerun()
            except Exception as exc:
                st.error(f"PDF extraction failed: {type(exc).__name__}: {exc}")

    with centre:
        st.subheader("Manuscript")
        manuscript_options = {str(row.get("id")): row for row in manuscripts}
        manuscript_ids = ["new"] + list(manuscript_options)
        selected_manuscript_id = st.selectbox(
            "Document", manuscript_ids,
            format_func=lambda key: "New manuscript" if key == "new" else manuscript_options[key].get("title", "Manuscript"),
            key="studio_manuscript_selector",
        )
        selected_manuscript = manuscript_options.get(selected_manuscript_id)
        selected_manuscript_name = selected_manuscript.get("title", "Manuscript") if selected_manuscript else "New manuscript"
        state_key = "studio_editor_" + (selected_manuscript["id"] if selected_manuscript else "new")
        artifact_key = "studio_artifact_" + str(project_id)
        if selected_manuscript:
            st.session_state[artifact_key] = selected_manuscript["id"]
            if state_key not in st.session_state:
                st.session_state[state_key] = str((selected_manuscript.get("payload") or {}).get("content") or "")
        else:
            st.session_state.pop(artifact_key, None)
            st.session_state.setdefault(state_key, "")
        pending_citation = st.session_state.pop("studio_pending_citation", None)
        if pending_citation:
            current_body = str(st.session_state.get(state_key, ""))
            st.session_state[state_key] = current_body + ("\n\n" if current_body else "") + pending_citation
        title_key = "studio_title_" + (selected_manuscript["id"] if selected_manuscript else "new")
        st.session_state.setdefault(title_key, selected_manuscript_name if selected_manuscript else "Working manuscript")
        st.text_input("Title", key=title_key)
        st.caption("Document editor · Markdown formatting controls · changes are persisted to the selected project")
        fmt_cols = st.columns(5)
        for col, (label, kind) in zip(fmt_cols, [("Bold", "bold"), ("Italic", "italic"), ("Heading", "heading"), ("Quote", "quote"), ("Bullets", "bullet")]):
            if col.button(label, key="studio_format_" + kind, use_container_width=True):
                st.session_state[state_key] = str(st.session_state.get(state_key, "")) + "\n\n" + markdown_wrap("Selected or new text", kind)
        st.text_area(
            "Manuscript content",
            key=state_key,
            height=520,
            label_visibility="collapsed",
            on_change=_save_editor,
            args=(store, project_id, state_key, artifact_key, title_key),
        )
        saved_at = st.session_state.get("research_studio_saved_at")
        if saved_at:
            st.caption("Last saved: " + saved_at)
        if st.button("Save manuscript now", type="primary", use_container_width=True):
            _save_editor(store, project_id, state_key, artifact_key, title_key)
            st.success("Manuscript saved to this project's workspace.")
            st.rerun()

        if documents:
            st.divider()
            st.markdown("**Extracted source passages**")
            document_names = {str(row.get("id")): row for row in documents}
            chosen_document_id = st.selectbox(
                "Source document",
                list(document_names),
                format_func=lambda key: document_names[key].get("title", "Source document"),
                key="studio_document_viewer",
            )
            chosen_document = document_names[chosen_document_id]
            document_payload = chosen_document.get("payload") or {}
            pages = document_payload.get("pages") or []
            if pages:
                page_numbers = [int(page.get("page", index + 1)) for index, page in enumerate(pages)]
                chosen_page = st.selectbox("Page", page_numbers, key="studio_source_page")
                page_record = next((page for index, page in enumerate(pages)
                                    if int(page.get("page", index + 1)) == chosen_page), {})
                page_chunks = [chunk for chunk in document_payload.get("evidence_chunks", [])
                               if chunk.get("page") == chosen_page or chunk.get("page_start") == chosen_page]
                _render_highlighted_page(page_record.get("text", ""), page_chunks)
                st.caption(f"Extraction method: {page_record.get('method', 'not recorded')} · "
                           f"{len(page_chunks)} stored evidence chunks on this page.")
            else:
                st.warning("This document has no page-level extraction records.")
            st.caption("SHA-256: " + str(document_payload.get("sha256") or "not recorded"))

        tasks = [row for row in artifacts if row.get("type") == "research_task"]
        st.divider()
        st.markdown("**Research tasks and sprint**")
        completed_tasks = sum(1 for row in tasks if (row.get("payload") or {}).get("status") == "done")
        task_cols = st.columns(3)
        task_cols[0].metric("Tasks", len(tasks))
        task_cols[1].metric("Completed", completed_tasks)
        task_cols[2].metric("Open", len(tasks) - completed_tasks)
        if tasks:
            st.progress(completed_tasks / len(tasks))
        forecast = progress_forecast(tasks)
        st.markdown("**Deadline and progress outlook**")
        forecast_cols = st.columns(4)
        forecast_cols[0].metric("Complete", f"{forecast['completion']:.0%}")
        forecast_cols[1].metric("Overdue", forecast["overdue"])
        forecast_cols[2].metric("Due in 7 days", forecast["due_within_7_days"])
        forecast_cols[3].metric("Undated open", forecast["undated_open"])
        st.caption(f"Risk: {forecast['risk']}. This is a descriptive warning based only on recorded statuses and due dates, not an AI completion-date prediction. {forecast['basis']}")
        with st.form("studio_add_task_form", clear_on_submit=True):
            task_title = st.text_input("Task")
            task_owner = st.text_input("Owner")
            task_sprint = st.text_input("Sprint / milestone", placeholder="e.g. Manuscript submission")
            task_due = st.date_input("Due date")
            task_priority = st.selectbox("Priority", ["Normal", "High", "Critical"])
            add_task = st.form_submit_button("Add research task", use_container_width=True)
        if add_task:
            if not task_title.strip():
                st.error("Enter a task title.")
            else:
                store.add_artifact(project_id, "research_task", task_title.strip(), {
                    "owner": task_owner.strip(), "sprint": task_sprint.strip(),
                    "due_date": task_due.isoformat(), "priority": task_priority,
                    "status": "todo",
                })
                st.success("Task added to the project.")
                st.rerun()
        for task in tasks:
            payload = task.get("payload") or {}
            with st.container(border=True):
                st.markdown("**" + str(task.get("title") or "Research task") + "**")
                st.caption(
                    f"{payload.get('sprint') or 'Unassigned sprint'} · "
                    f"{payload.get('owner') or 'Unassigned owner'} · "
                    f"Due {payload.get('due_date') or 'not set'} · "
                    f"{payload.get('priority') or 'Normal'}"
                )
                current_status = payload.get("status", "todo")
                status_options = ["todo", "in_progress", "blocked", "done"]
                new_status = st.selectbox(
                    "Task status", status_options,
                    index=status_options.index(current_status) if current_status in status_options else 0,
                    key="studio_task_status_" + task["id"],
                )
                if new_status != current_status and st.button("Update task", key="studio_task_update_" + task["id"]):
                    updated = {**payload, "status": new_status, "status_updated_at": _utc_now()}
                    store.update_artifact(project_id, task["id"], updated, event_type="research_task_status_updated")
                    st.rerun()

        st.divider()
        st.markdown("**Individual / collaborative research**")
        mode_key = "studio_mode_" + str(project_id)
        st.radio("Working mode", ["Individual", "Collaborative"], horizontal=True, key=mode_key)
        st.caption("Mode controls the contribution log shown below; it does not grant other users access or provide real-time co-editing.")
        with st.form("studio_contribution_form", clear_on_submit=True):
            contributor = st.text_input("Contributor")
            contribution_action = st.selectbox("Contribution type", ["Literature search", "Evidence extraction", "Analysis", "Writing", "Editing", "Reference verification", "Project coordination", "Other"])
            contribution_detail = st.text_area("Contribution details", height=70)
            contribution_submit = st.form_submit_button("Log contribution")
        if contribution_submit:
            try:
                record_contribution(store, project_id, contributor, contribution_action, contribution_detail)
                st.success("Contribution logged with a timestamp.")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
        if contributions:
            st.markdown("**Contribution history**")
            for contribution in reversed(contributions[-30:]):
                payload = contribution.get("payload") or {}
                st.caption(f"{payload.get('recorded_at', 'Time unavailable')} · {payload.get('contributor', 'Unknown')} · {payload.get('action', 'Contribution')}")
                if payload.get("detail"):
                    st.write(payload["detail"])

        st.divider()
        st.markdown("**Supervisor briefing**")
        if st.button("Generate project status briefing", key="studio_generate_brief", use_container_width=True):
            brief = _build_supervisor_brief(store.get_project(project_id))
            st.session_state["studio_supervisor_brief"] = brief
            store.add_artifact(project_id, "supervisor_brief", "Research project briefing", {
                "content": brief, "format": "markdown", "generated_at": _utc_now(),
            })
        if st.session_state.get("studio_supervisor_brief"):
            st.download_button(
                "Download supervisor briefing",
                st.session_state["studio_supervisor_brief"],
                file_name="research-project-briefing.md",
                mime="text/markdown",
                use_container_width=True,
            )

        if saved:
            st.divider()
            st.markdown("**Reference list**")
            references = [_apa7_reference(paper) for paper in saved]
            reference_text = "\\n\\n".join(reference for reference, _ in references)
            missing_count = sum(bool(missing) for _, missing in references)
            st.caption(f"{len(references)} references · {missing_count} require bibliographic completion")
            st.download_button(
                "Export APA 7 reference list (draft)",
                reference_text,
                file_name="research-references-draft.md",
                mime="text/markdown",
                use_container_width=True,
            )
            with st.expander("Metadata gaps to resolve"):
                for paper, (_, missing) in zip(saved, references):
                    if missing:
                        st.write(f"{paper.get('title') or 'Untitled'}: " + ", ".join(missing))

        if selected_paper:
            st.divider()
            st.markdown("**Selected source for citation**")
            st.write(selected_paper.get("title") or "Untitled paper")
            st.caption("DOI: " + str(selected_paper.get("doi") or "Not recorded"))
            if st.button("Prepare citation insertion", use_container_width=True):
                doi = selected_paper.get("doi")
                year = selected_paper.get("year")
                title = selected_paper.get("title") or "Untitled paper"
                citation, missing = _apa7_reference(selected_paper)
                if missing:
                    citation = "[VERIFY APA METADATA — missing " + ", ".join(missing) + "] " + citation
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
        st.markdown("**Explain selected text**")
        selected_text = st.text_area("Paste or type the passage to explain", key="studio_selected_text", height=100,
                                     placeholder="Select text in your manuscript or source, then paste it here.")
        selected_instruction = st.text_input("Explanation focus", key="studio_selected_text_focus",
                                             placeholder="e.g. explain the causal claim and its limitations")
        if st.button("Explain selected passage", key="studio_explain_selected", disabled=not selected_text.strip(), use_container_width=True):
            st.session_state["studio_assistant_question"] = (
                "Explain this selected passage using active project context. Separate the text's claims from interpretation, identify assumptions and limitations, and cite supporting project evidence where available.\n\n"
                + "Passage:\n" + selected_text.strip() + "\n\nFocus: " + (selected_instruction.strip() or "plain-language explanation")
            )
            st.rerun()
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
        st.markdown("**Insert source evidence citation**")
        if documents:
            evidence_docs = {str(row.get("id")): row for row in documents}
            evidence_doc_id = st.selectbox("Evidence document", list(evidence_docs),
                format_func=lambda key: evidence_docs[key].get("title", "Source document"), key="studio_evidence_doc")
            evidence_doc = evidence_docs[evidence_doc_id]
            evidence_chunks = (evidence_doc.get("payload") or {}).get("evidence_chunks") or []
            if evidence_chunks:
                evidence_labels = {str(index): f"p. {chunk.get('page') or chunk.get('page_start') or '?'} · {str(chunk.get('text') or chunk.get('quote') or '')[:100]}" for index, chunk in enumerate(evidence_chunks)}
                evidence_index = st.selectbox("Passage", list(evidence_labels), format_func=lambda key: evidence_labels[key], key="studio_evidence_chunk")
                if st.button("Insert evidence citation into manuscript", key="studio_insert_evidence"):
                    st.session_state["studio_pending_citation"] = evidence_citation(evidence_doc, evidence_chunks[int(evidence_index)])
                    st.rerun()
            else:
                st.caption("No evidence chunks are stored for this document yet.")
        else:
            st.caption("Upload and extract a source PDF to enable page-linked evidence citation insertion.")
        st.info("A saved PDF is not automatically proof of full-text extraction. Full-text passages, page references and indexing must be present before the assistant claims complete-paper coverage.")
