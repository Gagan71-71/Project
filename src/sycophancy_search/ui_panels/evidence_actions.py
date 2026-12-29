"""Saved-paper actions shared by the result lists and Saved Papers.

The Save bookmark, the selection boxes with their Compare findings bar, and the
rows the chat's duplicate check reads.
"""
from __future__ import annotations

import hashlib
from typing import Any

SELECTION_KEY = "workflow_selection"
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


def review_records(focus: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Rows for duplicate detection from ``{"papers": [...]}``."""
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


def bulk_bar(st, *, key_prefix: str, on_compare) -> None:
    """Compare the ticked papers. Drawn where the papers are listed."""
    chosen = selected(st, key_prefix)
    with st.container(border=True):
        cols = st.columns([0.7, 0.3])
        cols[0].markdown(f"**{len(chosen)} selected**" if chosen else "Select two or more papers to compare them")
        cols[1].button("Compare findings", key=f"bulk_{key_prefix}_compare", disabled=len(chosen) < 2,
                       help="Tick two or more papers to compare their findings", on_click=on_compare, args=(chosen,),
                       use_container_width=True)
