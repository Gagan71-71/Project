"""Evidence workflow on the papers themselves.

The evidence tools (Find & Collect Sources, Extract & Examine Evidence,
Systematic Review) left the sidebar. They open from any
paper in search results, Worth looking, Source Tools and Saved Papers, one
paper at a time or for a selection. The papers travel in
``st.session_state["workflow_focus"]``; each tool shows them in a banner and
reads what it can use (the access resolver is pre-filled, the systematic review
can deduplicate them). Nothing here runs an analysis by itself.
"""
from __future__ import annotations

import hashlib
from typing import Any, Iterable

FOCUS_KEY = "workflow_focus"
SELECTION_KEY = "workflow_selection"
# (page id, button label, what the step does with the papers)
STEPS: tuple[tuple[str, str, str], ...] = (
    ("Access & Evidence", "Find & collect", "Check lawful full-text access and bring PDFs into the project."),
    ("Systematic Review", "Add to systematic review", "Deduplicate and screen the papers in a review."),
)
STEP_LABEL = {page: label for page, label, _ in STEPS}
PAPER_FIELDS = ("id", "title", "doi", "url", "year", "abstract", "authors", "venue", "pmid",
                "access_status", "access_level", "relevance_band", "sources")
SAVE_FIELDS = (
    "title", "doi", "url", "year", "abstract", "authors", "venue", "pmid", "relevance_score", "relevance_band",
    "sources", "tags", "access_level", "access_status", "license_status", "source_access", "integrity_audit",
    "evidence_completeness_status", "methodological_assessment_status", "discovery_assessment_basis",
    "discovery_assessment_confidence", "causal_reading", "causal_propositions", "causal_global_anchor",
    "causal_gatekeeper_summary", "causal_extraction_status", "causal_extraction_context", "paper_check", "arxiv_id", "reuse_evidence",
    "arxiv_id", "full_text_found", "causal_alignment_status", "causal_alignment_score",
)
from ..facets.schema import ACCESS_EMBARGOED, ACCESS_PAYWALLED, ACCESS_RESTRICTED_LOGIN  # noqa: E402

ACCESS_BADGES = {ACCESS_RESTRICTED_LOGIN: "License required", ACCESS_PAYWALLED: "Purchase required",
                 ACCESS_EMBARGOED: "Embargoed"}


# --------------------------------------------------------------------------- pure helpers
def paper_key(paper: dict[str, Any]) -> str:
    """Stable short key for widget ids: DOI, else URL, else title."""
    ident = str(paper.get("doi") or paper.get("url") or paper.get("title") or paper.get("id") or "")
    return hashlib.sha256(ident.casefold().encode("utf-8")).hexdigest()[:14]


def slim(paper: dict[str, Any]) -> dict[str, Any]:
    return {k: paper.get(k) for k in PAPER_FIELDS if paper.get(k) not in (None, "", [], {})}


def build_focus(papers: Iterable[dict[str, Any]], step: str, origin: str) -> dict[str, Any]:
    """What a tool receives: the papers (deduplicated by key), the step and where they came from."""
    if step not in STEP_LABEL:
        raise ValueError(f"unknown evidence step: {step}")
    seen, rows = set(), []
    for paper in papers:
        key = paper_key(paper)
        if key in seen:
            continue
        seen.add(key)
        rows.append({**slim(paper), "_key": key})
    return {"step": step, "origin": origin, "papers": rows}


def next_step(step: str) -> str | None:
    pages = [p for p, _, _ in STEPS]
    i = pages.index(step) if step in pages else -1
    return pages[i + 1] if 0 <= i < len(pages) - 1 else None


def access_prefill(paper: dict[str, Any]) -> dict[str, str]:
    """Values for the access resolver's inputs; only what the record supplies."""
    return {"access_title": str(paper.get("title") or ""),
            "access_doi": str(paper.get("doi") or "").removeprefix("https://doi.org/"),
            "access_abstract": str(paper.get("abstract") or "")}


def review_records(focus: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Rows for systematic-review deduplication from the papers sent to the review."""
    rows = []
    for paper in (focus or {}).get("papers", []):
        authors = paper.get("authors")
        rows.append({"title": paper.get("title") or "", "doi": paper.get("doi") or "",
                     "year": paper.get("year") or "", "pmid": paper.get("pmid") or "",
                     "authors": "; ".join(authors) if isinstance(authors, (list, tuple)) else (authors or ""),
                     "source": ", ".join(paper.get("sources") or []) if isinstance(paper.get("sources"), list)
                     else (paper.get("sources") or "")})
    return rows


def access_badge(status: str | None) -> str:
    return ACCESS_BADGES.get(str(status or "").casefold(), "Restricted access")


def saved_item(paper: dict[str, Any]) -> dict[str, Any]:
    """The project's saved-paper row for a paper, search record, facet record or map node paper."""
    row = dict(paper)
    ids = row.get("identifiers") or {}
    for field, value in (("doi", ids.get("doi")), ("pmid", ids.get("pmid")),
                         ("url", row.get("source_url") or ids.get("url")), ("abstract", row.get("summary")),
                         ("authors", row.get("people")),
                         ("year", str((row.get("dates") or {}).get("published") or "")[:4])):
        if not row.get(field) and value:
            row[field] = value
    if isinstance(row.get("authors"), (list, tuple)):
        # The Manuscript view reads authors as one string.
        names = (a.get("name") if isinstance(a, dict) else a for a in row["authors"])
        row["authors"] = "; ".join(str(n) for n in names if n)
    return {k: row[k] for k in SAVE_FIELDS if row.get(k) not in (None, "", [], {})}


def saved_identity(paper: dict[str, Any]) -> str:
    """The identity WorkspaceStore.save_item deduplicates on."""
    return str(paper.get("doi") or paper.get("url") or paper.get("title") or "").strip().casefold()


def saved_identities(project: dict[str, Any] | None) -> set[str]:
    return {saved_identity(x) for x in (project or {}).get("saved_items", [])} - {""}


def remember_licences(store, project_id: str | None, asked: dict[str, Any], resolved: dict[str, Any]) -> bool:
    """Keep the licences Find & collect found on the saved paper it was asked about."""
    records = resolved.get("licence_records")
    if not project_id or not records:
        return False
    bare = lambda value: str(value or "").strip().casefold().removeprefix("https://doi.org/")
    title = bare(asked.get("title"))
    doi = bare(asked.get("doi"))
    for item in store.get_project(project_id).get("saved_items", []):
        same = bare(item.get("doi")) == doi if doi and item.get("doi") else bool(title) and bare(item.get("title")) == title
        if same:
            identity = {k: item[k] for k in ("doi", "url", "title") if item.get(k)}
            store.save_item(project_id, {**identity, "reuse_evidence": records})
            return True
    return False


# --------------------------------------------------------------------------- Streamlit
def save_button(st, paper: dict[str, Any], *, key: str, saved: set[str], on_save, on_unsave) -> None:
    """The bookmark next to a paper: a toggle between "Save" and "Saved"."""
    item = saved_item(paper)
    identity = saved_identity(item)
    done = identity in saved
    def toggle() -> None:
        (on_unsave if done else on_save)(item)
        st.toast("Removed from your project" if done else "Saved to your project")

    st.button("Saved" if done else "Save", key="bookmark_" + key,
              icon=":material/bookmark_added:" if done else ":material/bookmark:",
              help="Remove from your project" if done else "Save to your project for Plan & Write",
              disabled=not identity, on_click=toggle)


def save_picker(st, paper: dict[str, Any], *, key: str, projects: list[tuple[str, str, set[str]]],
                on_save, on_unsave, on_create, on_open) -> None:
    """Save from outside a project: the reader picks which project (name, id, saved identities) gets the paper."""
    item = saved_item(paper)
    identity = saved_identity(item)
    done = any(identity in saved for _, _, saved in projects)
    with st.popover("Saved" if done else "Save", disabled=not identity, use_container_width=True,
                    icon=":material/bookmark_added:" if done else ":material/bookmark:"):
        for pid, name, saved in projects:
            if identity in saved:
                st.button(f"Remove from {name}", key=f"bookmark_{key}_{pid}", on_click=on_unsave,
                          args=(pid, item), use_container_width=True)
                st.button(f"Open in {name}", key=f"open_saved_{key}_{pid}", on_click=on_open,
                          args=(pid, item), use_container_width=True)
            else:
                st.button(f"Save to {name}", key=f"bookmark_{key}_{pid}", on_click=on_save,
                          args=(pid, item), use_container_width=True)
        new_name = st.text_input("New project name", key=f"newproject_{key}")
        st.button("Create project and save", key=f"newsave_{key}", on_click=on_create,
                  args=(f"newproject_{key}", item), use_container_width=True)


def open_step(st, papers: list[dict[str, Any]], step: str, origin: str) -> None:
    focus = build_focus(papers, step, origin)
    st.session_state[FOCUS_KEY] = focus
    if step == "Access & Evidence" and focus["papers"]:
        for key, value in access_prefill(focus["papers"][0]).items():
            st.session_state[key] = value
    st.session_state["page"] = step


def paper_menu(st, paper: dict[str, Any], *, origin: str, key_prefix: str) -> None:
    """One "More" menu per paper with the workflow steps in order."""
    key = f"{key_prefix}_{paper_key(paper)}"
    with st.popover("More ▾", help="Find the full text or add this paper to a review"):
        for page, label, purpose in STEPS:
            st.button(label, key=f"ev_{page}_{key}", help=purpose,
                      on_click=open_step, args=(st, [paper], page, origin), use_container_width=True)


def select_box(st, paper: dict[str, Any], *, key_prefix: str) -> bool:
    """A checkbox that marks the paper for the bulk bar of the same list."""
    key = paper_key(paper)
    # Every listed paper is registered, so a bar drawn above the list can read the
    # checkbox states on the very run in which a box was ticked.
    st.session_state.setdefault(SELECTION_KEY, {}).setdefault(key_prefix, {})[key] = slim(paper)
    return bool(st.checkbox("Select", key=f"sel_{key_prefix}_{key}", label_visibility="collapsed",
                            help="Select for the evidence workflow"))


def selected(st, key_prefix: str) -> list[dict[str, Any]]:
    """Papers of one list whose checkbox is ticked."""
    listed = (st.session_state.get(SELECTION_KEY) or {}).get(key_prefix) or {}
    return [paper for key, paper in listed.items() if st.session_state.get(f"sel_{key_prefix}_{key}")]


def bulk_bar(st, *, origin: str, key_prefix: str, on_compare=None) -> None:
    """Run a step on every selected paper. Drawn where the papers are listed."""
    chosen = selected(st, key_prefix)
    with st.container(border=True):
        cols = st.columns([0.22] + [0.26] * len(STEPS))
        cols[0].markdown(f"**{len(chosen)} selected**" if chosen else "Select papers to run a step on several")
        for col, (page, label, purpose) in zip(cols[1:], STEPS):
            col.button(label, key=f"bulk_{key_prefix}_{page}", help=purpose, disabled=not chosen,
                       on_click=open_step, args=(st, chosen, page, origin), use_container_width=True)
        if on_compare:
            st.button("Compare findings", key=f"bulk_{key_prefix}_compare", disabled=len(chosen) < 2,
                      help="Tick two or more papers to compare their findings", on_click=on_compare, args=(chosen,))


def focus_banner(st, page: str) -> dict[str, Any] | None:
    """On an evidence tool: which papers were sent here, and the next step for the same papers."""
    focus = st.session_state.get(FOCUS_KEY)
    if not focus or focus.get("step") != page or not focus.get("papers"):
        return None
    papers = focus["papers"]
    with st.container(border=True):
        st.markdown(f"**{len(papers)} paper{'s' if len(papers) != 1 else ''} sent from "
                    f"{focus.get('origin', 'your papers')}**")
        for paper in papers[:8]:
            st.caption(f"• {paper.get('title') or 'Untitled'} ({paper.get('year') or 'year n/a'})"
                       + (f" · DOI {paper['doi']}" if paper.get("doi") else ""))
        if len(papers) > 8:
            st.caption(f"… and {len(papers) - 8} more")
        if page == "Access & Evidence" and len(papers) > 1:
            titles = [p.get("title") or "Untitled" for p in papers]
            pick = st.selectbox("Resolve access for", range(len(papers)), format_func=lambda i: titles[i][:90],
                                key="focus_access_pick")
            st.button("Use this paper", key="focus_access_use",
                      on_click=lambda: st.session_state.update(access_prefill(papers[pick])))
        a, b = st.columns(2)
        nxt = next_step(page)
        if nxt:
            a.button(f"{STEP_LABEL[nxt]} ›", key=f"focus_next_{page}",
                     on_click=open_step, args=(st, papers, nxt, focus.get("origin", "your papers")))
        b.button("Clear", key=f"focus_clear_{page}", on_click=lambda: st.session_state.pop(FOCUS_KEY, None))
    return focus
