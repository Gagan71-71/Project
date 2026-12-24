"""Research Workspace layout: stage grouping, plain-language labels and project progress.

This module is pure (standard library only) so that the navigation contract,
the honest capability notes and the project-progress summary can be unit
tested without Streamlit.

Page identifiers (the values stored in ``st.session_state.page`` and used in
the ``nav_<id>`` button keys and in role permissions) are deliberately kept
stable. Only the *display labels* change, so saved sessions, permissions and
automation that refer to page ids keep working.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable


@dataclass(frozen=True)
class WorkspacePage:
    page_id: str
    label: str
    group: str
    purpose: str
    answers: str
    limits: str
    needs: tuple[str, ...] = ()
    readiness: str = "offline_tested"
    former_name: str | None = None


# Readiness vocabulary. None of these is a claim of live or scientific validation.
READINESS = {
    "offline_tested": "Covered by offline tests; not live-validated",
    "early": "Early: covered by offline tests only",
}

GROUP_ORDER = ("Start", "Evidence workflow", "Plan & Write", "Workspace")
GROUP_HELP = {
    "Start": "Set up a project and find papers.",
    "Evidence workflow": "What do the studies say, and how strong is the evidence? Opened from each paper.",
    "Plan & Write": "What connects to my question, what should I investigate next, and how do I write it up?",
    "Workspace": "Discuss the project and manage the workspace.",
}

PAGES: tuple[WorkspacePage, ...] = (
    WorkspacePage("Projects", "Projects", "Start",
                  "Create or open the project that every step below reads from and saves to.",
                  "Which research effort am I working on, and what has been saved so far?",
                  "A project keeps your work; it does not check it."),
    WorkspacePage("New Research", "New Research", "Start",
                  "Search scholarly sources for a research question and save relevant papers.",
                  "Which papers might be relevant to my question?",
                  "Relevance scores rank search results; they do not show that a paper is correct or complete.",
                  needs=("internet sources",)),
    WorkspacePage("Research Facets", "Source Tools", "Start",
                  "Patent image search, dataset upload and per-provider searches of datasets, journals, patents and primary sources.",
                  "What other kinds of sources exist for this topic?",
                  "Results depend on what each provider returns.",
                  needs=("internet sources",), former_name="Research Facets"),
    WorkspacePage("Access & Evidence", "Find & Collect Sources", "Evidence workflow",
                  "Check whether full text is lawfully available and bring PDFs into the project.",
                  "Do I have the full paper, or only its abstract and metadata?",
                  "A listed access location is not proof that the full PDF was read or may be redistributed.",
                  needs=("internet sources for access checks",), former_name="Access & Evidence"),
    WorkspacePage("Evidence Lab", "Extract & Examine Evidence", "Evidence workflow",
                  "Pull study details, claims and page-linked quotations out of PDFs and test a claim against them.",
                  "What do these papers actually say, and does a passage support my claim?",
                  "An extracted passage still has to be checked against the original PDF.",
                  needs=("a configured AI model for extraction",), former_name="Evidence Lab"),
    WorkspacePage("Scientific Assurance", "Research Quality Check", "Evidence workflow",
                  "Record reproducibility, evidence integrity and independent reviewer decisions.",
                  "How reliable and consistent is this evidence?",
                  "Software checks are not independent scientific validation; qualified reviewers decide.",
                  former_name="Scientific Assurance"),
    WorkspacePage("Systematic Review", "Systematic Review", "Evidence workflow",
                  "Run a protocol-driven review for a project: deduplicate, screen, extract and account for every record.",
                  "Which studies belong in my review, and why were others excluded?",
                  "Eligibility decisions stay with human reviewers."),
    WorkspacePage("Saved Papers", "Saved Papers", "Workspace",
                  "Open saved source records and their linked evidence, causal and quality analyses.",
                  "What have I saved, what does each paper report, and what analysis is attached?",
                  "A saved paper or extracted record is not automatically verified scientific truth."),
    WorkspacePage("Plugins", "Plugins", "Workspace",
                  "Inspect the research-provider and local model integrations available to this workspace.",
                  "Which integrations can contribute to research discovery and analysis?",
                  "A listed provider is not proof that its network endpoint is currently reachable."),
    WorkspacePage("Trash", "Trash", "Workspace",
                  "Restore or permanently delete projects and conversations that were moved to Trash.",
                  "What has been deleted, and can it be restored?",
                  "Permanent deletion cannot be undone."),
    WorkspacePage("Plan & Write", "Plan & Write", "Plan & Write",
                  "Map research directions and write the output in one place: Research Map and Write.",
                  "What connects to my question, what should I investigate next, and how do I write it up?",
                  "A mapped link is not a causal relationship, and an outline is not a manuscript; check every claim against its source."),
    WorkspacePage("Research Map", "Research Map", "Plan & Write",
                  "Organise research directions, nested questions and linked papers as a saved map.",
                  "What topics connect to my question, and what should I investigate next?",
                  "A link between two topics is not a causal relationship, and a suggested direction is not a validated research gap."),
    WorkspacePage("Write", "Manuscript Workspace", "Plan & Write",
                  "Plan an output, write or generate its parts, and export it with the project's references.",
                  "How do I turn this project's evidence into a paper or other output?",
                  "Generated drafts come from a local model reading abstracts only; they are not checked, so verify every claim against its source.",
                  readiness="early"),
    WorkspacePage("Chats", "Project Chat", "Workspace",
                  "Ask questions about a project's saved material.",
                  "What does my saved project contain?",
                  "Chat answers come from a configured AI model and need checking.",
                  needs=("a configured AI model",), former_name="Chats"),
    WorkspacePage("Settings", "Settings", "Workspace",
                  "Back up and restore the workspace and check engineering status.",
                  "Is the workspace healthy and backed up?",
                  "Engineering checks are not scientific checks."),
    WorkspacePage("Access Admin", "Access Admin", "Workspace",
                  "Manage invitations, roles and the audit log.",
                  "Who can use this workspace, and what did they do?",
                  "Shown only to administrators."),
)

PAGE_BY_ID = {page.page_id: page for page in PAGES}

# Pages reached from the work itself rather than from the sidebar. The evidence tools
# open from each paper (search results and Saved Papers); Research Map and the
# Manuscript Workspace open as the two views of "Plan & Write". They stay routable
# page ids, so links, permissions and the guided flow keep working.
EVIDENCE_WORKFLOW: tuple[str, ...] = ("Access & Evidence", "Evidence Lab", "Scientific Assurance", "Systematic Review")
PLAN_WRITE_VIEWS: tuple[str, ...] = ("Research Map", "Write")
SIDEBAR_HIDDEN = frozenset(EVIDENCE_WORKFLOW + PLAN_WRITE_VIEWS + ("Research Facets",))


def sidebar_navigation(visible: Iterable[str]) -> list[tuple[str, list[str]]]:
    """Sidebar groups: :func:`grouped_navigation` without the pages opened from the work.

    "Plan & Write" appears when the user may open either of its views.
    """
    visible = list(visible)
    shown = [pid for pid in visible if pid not in SIDEBAR_HIDDEN]
    if "Plan & Write" not in shown and any(pid in visible for pid in PLAN_WRITE_VIEWS):
        shown.append("Plan & Write")
    return grouped_navigation(shown)

# The guided research flow, in order. Settings, chat and admin sit outside it.
FLOW: tuple[str, ...] = ("Projects", "New Research", "Access & Evidence", "Evidence Lab",
                         "Scientific Assurance", "Systematic Review", "Research Map", "Write")

# All pages in navigation order (Access Admin is appended by the access layer).
NAV_ORDER: tuple[str, ...] = tuple(page.page_id for page in PAGES if page.page_id != "Access Admin")


def label_for(page_id: str) -> str:
    page = PAGE_BY_ID.get(page_id)
    return page.label if page else page_id


def page_info(page_id: str) -> WorkspacePage | None:
    return PAGE_BY_ID.get(page_id)


def readiness_text(page_id: str) -> str:
    page = PAGE_BY_ID.get(page_id)
    return READINESS.get(page.readiness, "") if page else ""


def grouped_navigation(visible: Iterable[str]) -> list[tuple[str, list[str]]]:
    """Group the visible page ids by stage, preserving NAV_ORDER; unknown ids go last."""
    visible = list(visible)
    order = {page.page_id: i for i, page in enumerate(PAGES)}
    known = sorted((pid for pid in visible if pid in PAGE_BY_ID), key=order.__getitem__)
    groups: list[tuple[str, list[str]]] = []
    for group in GROUP_ORDER:
        members = [pid for pid in known if PAGE_BY_ID[pid].group == group]
        if members:
            groups.append((group, members))
    unknown = [pid for pid in visible if pid not in PAGE_BY_ID]
    if unknown:
        groups.append(("Other", unknown))
    return groups


def stage_position(page_id: str) -> tuple[int, int] | None:
    """1-based position of a page within its group, and the group size."""
    page = PAGE_BY_ID.get(page_id)
    if page is None:
        return None
    members = [p.page_id for p in PAGES if p.group == page.group]
    return members.index(page_id) + 1, len(members)


def next_step(page_id: str, visible: Iterable[str]) -> str | None:
    """The next page in the guided flow that this user can see, or None."""
    visible = set(visible)
    if page_id not in FLOW:
        return None
    for candidate in FLOW[FLOW.index(page_id) + 1:]:
        if candidate in visible:
            return candidate
    return None


# --------------------------------------------------------------------------- project progress

EVIDENCE_TYPES = frozenset({"scientific_extraction", "multi_document_evidence_report", "claim_assessment",
                            "contradiction_investigation", "study_level_synthesis", "causal_evidence_extraction",
                            "pdf_figure_analysis"})
QUALITY_TYPES = frozenset({"scientific_reproducibility_manifest"})
REVIEW_TYPES = frozenset({"systematic_review_protocol", "systematic_review_deduplication",
                          "systematic_review_screening", "systematic_review_extraction_validation",
                          "prisma_flow_audit"})
PLANNING_TYPES = frozenset({"approved_roadmap_assignments"})
REVIEWED_STATUSES = frozenset({"reviewed", "reviewer_confirmed", "confirmed", "approved", "human_reviewed"})


def _artifacts(project: dict[str, Any], types: frozenset[str]) -> list[dict[str, Any]]:
    return [a for a in project.get("artifacts", []) if a.get("type") in types]


def source_documents(project: dict[str, Any]) -> list[dict[str, Any]]:
    """PDFs saved in the project, newest first, as lightweight descriptors."""
    rows = []
    for artifact in project.get("artifacts", []):
        if artifact.get("type") != "source_document":
            continue
        payload = artifact.get("payload") or {}
        rows.append({"artifact_id": artifact.get("id"), "file_name": payload.get("file_name") or artifact.get("title"),
                     "sha256": payload.get("sha256"), "page_count": payload.get("page_count", 0),
                     "created_at": artifact.get("created_at", "")})
    rows.sort(key=lambda r: str(r["created_at"]), reverse=True)
    # The same PDF saved twice is one source.
    seen, unique = set(), []
    for row in rows:
        key = row["sha256"] or row["artifact_id"]
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


def project_progress(project: dict[str, Any] | None, research_map_count: int = 0) -> dict[str, Any]:
    """Counts of what a project already holds, per stage, and the suggested next page.

    The counts describe what was *saved*. They say nothing about whether the
    saved material is correct or has been reviewed.
    """
    if not project:
        return {"project": None, "counts": {}, "suggested_next": "Projects",
                "suggestion": "Create or choose a project so every step can save to it."}
    counts = {
        "searches": len(project.get("searches", [])),
        "saved_papers": len(project.get("saved_items", [])),
        "source_documents": len(source_documents(project)),
        "evidence_records": len(_artifacts(project, EVIDENCE_TYPES)),
        "quality_records": len(_artifacts(project, QUALITY_TYPES)),
        "review_records": len(_artifacts(project, REVIEW_TYPES)),
        "research_maps": int(research_map_count),
        "output_plans": len(_artifacts(project, PLANNING_TYPES)),
    }
    if not counts["searches"] and not counts["saved_papers"]:
        nxt, why = "New Research", "Search for papers and save the relevant ones."
    elif not counts["source_documents"]:
        nxt, why = "Access & Evidence", "Check access and bring full-text PDFs into the project."
    elif not counts["evidence_records"]:
        nxt, why = "Evidence Lab", "Extract claims and page-linked passages from the saved PDFs."
    elif not counts["quality_records"]:
        nxt, why = "Scientific Assurance", "Record how reliable the extracted evidence is."
    elif not counts["research_maps"]:
        nxt, why = "Research Map", "Map the directions your evidence points to."
    else:
        nxt, why = "Write", "Plan the output and export an outline with references."
    return {"project": project.get("name"), "counts": counts, "suggested_next": nxt, "suggestion": why}


def progress_line(progress: dict[str, Any]) -> str:
    counts = progress.get("counts") or {}
    if not counts:
        return "No project selected."
    parts = [(counts["saved_papers"], "saved paper"), (counts["source_documents"], "PDF"),
             (counts["evidence_records"], "evidence record"), (counts["research_maps"], "research map")]
    return " · ".join(f"{n} {word}{'' if n == 1 else 's'}" for n, word in parts)


# --------------------------------------------------------------------------- manuscript workspace

def evidence_inventory(project: dict[str, Any]) -> list[dict[str, Any]]:
    """Evidence and quality records a manuscript could draw on, with their review state.

    A record counts as reviewed only when its own payload records a reviewed
    status; anything else is reported as needing review.
    """
    rows = []
    for artifact in _artifacts(project, EVIDENCE_TYPES | QUALITY_TYPES | REVIEW_TYPES):
        payload = artifact.get("payload") or {}
        status = str(payload.get("review_status") or "").strip()
        rows.append({"type": artifact.get("type"), "title": artifact.get("title") or "Untitled",
                     "created_at": artifact.get("created_at", ""), "artifact_id": artifact.get("id"),
                     "review_status": status or "not recorded",
                     "reviewed": status.casefold() in REVIEWED_STATUSES})
    rows.sort(key=lambda r: str(r["created_at"]))
    return rows


def reference_list(project: dict[str, Any]) -> list[str]:
    """Plain reference strings for saved papers, deduplicated by DOI or title."""
    seen, refs = set(), []
    for item in project.get("saved_items", []):
        title = str(item.get("title") or "").strip()
        doi = str(item.get("doi") or "").strip()
        key = (doi or title).casefold()
        if not key or key in seen:
            continue
        seen.add(key)
        year = item.get("year")
        text = title or "Untitled"
        if year:
            text += f" ({year})"
        if doi:
            text += f". https://doi.org/{doi.removeprefix('https://doi.org/')}"
        refs.append(text)
    return refs


def manuscript_outline_markdown(project: dict[str, Any], roadmap: dict[str, Any]) -> str:
    """An outline document: sections from the roadmap, the evidence inventory and references.

    It contains no generated prose. The header says so, so the file cannot be
    mistaken for a draft manuscript.
    """
    lines = [f"# {project.get('name') or 'Project'}: {roadmap.get('mode', 'Outline')} outline", "",
             "> Outline only. No manuscript text has been written. Check every claim against its source before writing.",
             ""]
    lines.append("## Sections")
    for step in roadmap.get("steps", []):
        lines.append(f"### {step.get('order')}. {step.get('title')}")
        if step.get("purpose"):
            lines.append(step["purpose"])
        for src in step.get("suggested_sources", []):
            lines.append(f"- Source: {src.get('title')}")
        lines.append("")
    inventory = evidence_inventory(project)
    lines.append("## Evidence in this project")
    if not inventory:
        lines.append("No evidence records saved yet.")
    for row in inventory:
        state = "reviewed" if row["reviewed"] else f"needs review ({row['review_status']})"
        lines.append(f"- {row['title']} [{row['type']}, {state}]")
    lines.append("")
    lines.append("## References")
    refs = reference_list(project)
    if not refs:
        lines.append("No saved papers yet.")
    lines.extend(f"{i}. {ref}" for i, ref in enumerate(refs, 1))
    return "\n".join(lines) + "\n"
