"""Safe, provenance-preserving exports for projects and research chats."""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape


def _json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, indent=2, default=str, allow_nan=False).encode("utf-8")


def _safe_name(value: str, fallback: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "")).strip("._")
    return (name or fallback)[:100]


def chat_markdown(chat: dict[str, Any], project: dict[str, Any] | None = None) -> str:
    lines = [f"# {chat.get('title') or 'Research chat'}", ""]
    if project:
        lines += [f"**Project:** {project.get('name', 'Untitled project')}", ""]
    lines += ["## Conversation", ""]
    for message in chat.get("messages", []):
        role = str(message.get("role") or "assistant").title()
        lines += [f"### {role}", str(message.get("content") or ""), ""]
    notes = chat.get("notes") or []
    if notes:
        lines += ["## Notes", ""]
        for note in notes:
            lines += [f"### {note.get('title') or 'Note'}", str(note.get("content") or ""), ""]
    lines += ["## Provenance", "", f"- Chat ID: {chat.get('id', 'unavailable')}"]
    if project:
        lines += [f"- Project ID: {project.get('id', 'unavailable')}"]
    lines += ["- Export contains the stored conversation and notes; it does not independently validate their contents.", ""]
    return "\n".join(lines)


def _docx_bytes(markdown: str) -> bytes:
    """Build a minimal, valid editable DOCX without an extra runtime dependency."""
    paragraphs = []
    for line in markdown.splitlines():
        if not line.strip():
            paragraphs.append("<w:p/>")
            continue
        text = line.strip()
        style = "Title" if text.startswith("# ") else ("Heading1" if text.startswith("## ") else ("Heading2" if text.startswith("### ") else "Normal"))
        text = re.sub(r"^#{1,3}\s+", "", text)
        text = text.replace("**", "")
        paragraphs.append(f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr><w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>')
    document = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + "".join(paragraphs) + '<w:sectPr/></w:body></w:document>'
    content_types = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'
    rels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("word/document.xml", document)
    return out.getvalue()


def _pdf_bytes(markdown: str) -> bytes:
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    from reportlab.lib.enums import TA_LEFT

    output = io.BytesIO()
    styles = getSampleStyleSheet()
    styles["Normal"].alignment = TA_LEFT
    story = []
    for line in markdown.splitlines():
        text = line.strip()
        if not text:
            story.append(Spacer(1, 0.08 * inch))
            continue
        if text.startswith("# "):
            style = styles["Title"]; text = text[2:]
        elif text.startswith("## "):
            style = styles["Heading1"]; text = text[3:]
        elif text.startswith("### "):
            style = styles["Heading2"]; text = text[4:]
        else:
            style = styles["BodyText"]
        text = text.replace("**", "")
        story.append(Paragraph(escape(text), style))
    SimpleDocTemplate(output, pagesize=letter, title="Research chat export").build(story)
    return output.getvalue()


def _project_chat_rows(store, project_id: str) -> list[dict[str, Any]]:
    return store.list_chats(project_id=project_id)


def project_export_bytes(store, project_id: str, export_format: str) -> tuple[bytes, str, str]:
    project = store.get_project(project_id)
    fmt = export_format.casefold()
    if fmt == "json":
        return _json_bytes(project), "application/json", _safe_name(project["name"], "project") + ".json"
    if fmt == "markdown":
        lines = [f"# {project.get('name', 'Project')}", "", project.get("description", ""), "", "## Saved papers", ""]
        for paper in project.get("saved_items", []):
            lines += [f"### {paper.get('title') or 'Untitled'}", f"- DOI: {paper.get('doi') or 'unavailable'}",
                      f"- Year: {paper.get('year') or 'unavailable'}", f"- URL: {paper.get('url') or 'unavailable'}", ""]
        lines += ["## Project notes", ""]
        for artifact in project.get("artifacts", []):
            if artifact.get("type") == "project_note":
                payload = artifact.get("payload") or {}
                lines += [f"### {artifact.get('title') or 'Note'}", str(payload.get("content") or ""), ""]
        return "\n".join(lines).encode("utf-8"), "text/markdown", _safe_name(project["name"], "project") + ".md"
    if fmt == "csv":
        output = io.StringIO()
        fields = ["title", "doi", "year", "url", "abstract", "access_level", "relevance_band", "sources"]
        writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for paper in project.get("saved_items", []):
            row = dict(paper); row["sources"] = "; ".join(map(str, row.get("sources") or []))
            writer.writerow(row)
        return output.getvalue().encode("utf-8"), "text/csv", _safe_name(project["name"], "project") + "-metadata.csv"
    if fmt in {"ris", "bibtex"}:
        rows = []
        for index, paper in enumerate(project.get("saved_items", []), 1):
            title = str(paper.get("title") or "Untitled")
            doi = str(paper.get("doi") or "")
            year = str(paper.get("year") or "")
            url = str(paper.get("url") or "")
            if fmt == "ris":
                rows += ["TY  - JOUR", f"TI  - {title}"]
                for author in paper.get("authors") or []:
                    rows.append(f"AU  - {author}")
                if year: rows.append(f"PY  - {year}")
                if doi: rows.append(f"DO  - {doi}")
                if url: rows.append(f"UR  - {url}")
                rows.append("ER  - ")
            else:
                key = re.sub(r"[^A-Za-z0-9]", "", (title.split()[-1] if title.split() else "paper") + year + str(index)) or f"paper{index}"
                rows += [f"@article{{{key},", f"  title = {{{title}}},"]
                if year: rows.append(f"  year = {{{year}}},")
                if doi: rows.append(f"  doi = {{{doi}}},")
                if url: rows.append(f"  url = {{{url}}},")
                rows.append("}")
                rows.append("")
        suffix = ".ris" if fmt == "ris" else ".bib"
        mime = "application/x-research-info-systems" if fmt == "ris" else "application/x-bibtex"
        return "\n".join(rows).encode("utf-8"), mime, _safe_name(project["name"], "project") + suffix
    if fmt != "zip":
        raise ValueError("Unsupported project export format.")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("project.json", _json_bytes(project))
        for chat in _project_chat_rows(store, project_id):
            archive.writestr(f"chats/{chat['id']}.json", _json_bytes(chat))
        for root_name in ("documents", "research_maps"):
            root = store.root / root_name / project_id
            if not root.exists():
                continue
            if root.is_symlink() or any(path.is_symlink() for path in root.rglob("*")):
                raise ValueError("Project export refused because project assets contain a symlink.")
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    relative = path.relative_to(store.root).as_posix()
                    resolved = path.resolve()
                    if root.resolve() not in resolved.parents:
                        raise ValueError("Project export refused an asset outside the project.")
                    archive.write(path, relative)
    return output.getvalue(), "application/zip", _safe_name(project["name"], "project") + ".zip"


def chat_export_bytes(store, chat_id: str, export_format: str) -> tuple[bytes, str, str]:
    chat = store.get_chat(chat_id)
    project = store.get_project(chat["project_id"]) if chat.get("project_id") else None
    markdown = chat_markdown(chat, project)
    fmt = export_format.casefold()
    stem = _safe_name(chat.get("title"), "research-chat")
    if fmt in {"md", "markdown"}:
        return markdown.encode("utf-8"), "text/markdown", stem + ".md"
    if fmt == "txt":
        return markdown.encode("utf-8"), "text/plain", stem + ".txt"
    if fmt == "docx":
        return _docx_bytes(markdown), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", stem + ".docx"
    if fmt == "pdf":
        return _pdf_bytes(markdown), "application/pdf", stem + ".pdf"
    if fmt != "sources_zip":
        raise ValueError("Unsupported chat export format.")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("chat.md", markdown.encode("utf-8"))
        if project:
            archive.writestr("project/saved-papers.json", _json_bytes(project.get("saved_items", [])))
            archive.writestr("project/artifacts.json", _json_bytes(project.get("artifacts", [])))
            for artifact in project.get("artifacts", []):
                if artifact.get("type") != "source_document":
                    continue
                try:
                    name, data = store.read_document_bytes(project["id"], artifact["id"])
                except (KeyError, OSError, ValueError):
                    continue
                archive.writestr(f"project/source-documents/{_safe_name(name, 'source.pdf')}", data)
    return output.getvalue(), "application/zip", stem + "-sources.zip"
