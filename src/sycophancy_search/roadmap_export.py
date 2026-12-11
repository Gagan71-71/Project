"""Portable, source-preserving roadmap exports."""
from __future__ import annotations
from io import BytesIO
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, ListFlowable, ListItem
from xml.sax.saxutils import escape


def roadmap_markdown(roadmap: dict) -> str:
    lines = [f"# {roadmap.get('mode', 'Research roadmap')}", "",
             f"Project: {roadmap.get('project_name') or 'Unspecified'}", "",
             "## Source basis", "",
             f"- Saved searches: {roadmap.get('generated_from', {}).get('search_count', 0)}",
             f"- Saved sources: {roadmap.get('generated_from', {}).get('saved_item_count', 0)}",
             f"- PRI runs: {roadmap.get('generated_from', {}).get('pri_run_count', 0)}",
             f"- IASR runs: {roadmap.get('generated_from', {}).get('iasr_run_count', 0)}", ""]
    for step in roadmap.get("steps", []):
        lines.extend([f"## {step.get('order')}. {step.get('title')}", "", step.get("purpose", ""), ""])
        for search in step.get("suggested_searches", []):
            lines.append(f"- Search: {search.get('query', '')}")
        for source in step.get("suggested_sources", []):
            lines.append(f"- Source: {source.get('title') or 'Untitled'} ({source.get('doi') or source.get('url') or source.get('id') or 'no identifier'})")
        for direction in step.get("pri_directions", []):
            lines.append(f"- Candidate direction: {direction.get('label')}: {direction.get('description', '')}")
        for interpretation in step.get("iasr_interpretations", []):
            lines.append(f"- Interpretation: {interpretation.get('title')} (model/heuristic score: {interpretation.get('alignment_score')})")
        lines.append("")
    lines.extend(["## Limitations", ""])
    lines.extend([f"- {note}" for note in roadmap.get("limitations", [])])
    return "\n".join(lines).rstrip() + "\n"


def roadmap_pdf(roadmap: dict) -> bytes:
    styles = getSampleStyleSheet()
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=0.7*inch, leftMargin=0.7*inch,
                            topMargin=0.65*inch, bottomMargin=0.65*inch, title="Research Roadmap")
    story = [Paragraph(escape(str(roadmap.get("mode", "Research roadmap"))), styles["Title"]),
             Paragraph("Project: " + escape(str(roadmap.get("project_name") or "Unspecified")), styles["Normal"]), Spacer(1, 12)]
    for step in roadmap.get("steps", []):
        story.append(Paragraph(f"{step.get('order')}. {escape(str(step.get('title', '')))}", styles["Heading2"]))
        story.append(Paragraph(escape(str(step.get("purpose", ""))), styles["BodyText"]))
        bullets = []
        for row in step.get("suggested_searches", []): bullets.append(Paragraph("Search: " + escape(str(row.get("query", ""))), styles["BodyText"]))
        for row in step.get("suggested_sources", []): bullets.append(Paragraph("Source: " + escape(str(row.get("title") or "Untitled")) + " — " + escape(str(row.get("doi") or row.get("url") or "no identifier")), styles["BodyText"]))
        for row in step.get("pri_directions", []): bullets.append(Paragraph("Candidate direction: " + escape(str(row.get("label", ""))) + " — " + escape(str(row.get("description", ""))), styles["BodyText"]))
        if bullets: story.append(ListFlowable([ListItem(x) for x in bullets], bulletType="bullet"))
        story.append(Spacer(1, 8))
    story.append(Paragraph("Limitations", styles["Heading2"]))
    for note in roadmap.get("limitations", []): story.append(Paragraph("• " + escape(str(note)), styles["BodyText"]))
    doc.build(story)
    return buffer.getvalue()
