"""Streamlit pieces for reading access: ways to get a paywalled paper, and PDF collection."""
from __future__ import annotations

from typing import Any

from ..licence_lookup import enrich, has_full_text, library_url, request_text
from ..licensing.licence_model import read_statement
from ..local_chat_client import from_env
from ..pdf_collect import collect_pdf
from ..safe_links import safe_external_url
from .evidence_actions import open_step, paper_key

CACHE_KEY = "licence_lookup_cache"


def looked_up(st, papers: list[dict], *, by_title: bool = False) -> list[dict]:
    if not papers:
        return []
    with st.spinner("Checking licences and free copies..."):
        return enrich(papers, st.session_state.setdefault(CACHE_KEY, {}), by_title=by_title)


def ways_to_get(st, paper: dict[str, Any], *, key_prefix: str, origin: str) -> None:
    """Shown when no free full copy is known."""
    if has_full_text(paper):
        return
    st.warning("No free full copy found. Only the abstract or record is available here.")
    doi = str(paper.get("doi") or paper.get("found_doi") or "").removeprefix("https://doi.org/")
    publisher = "https://doi.org/" + doi if doi else safe_external_url(paper.get("url"))
    first, second, third = st.columns(3)
    first.link_button("1. Check your library", library_url(paper))
    if publisher:
        second.link_button("2. Buy or view at publisher", publisher,
                           help="Reuse permissions are usually linked from this page too")
    third.button("3. Upload your PDF", key=f"upload_{key_prefix}_{paper_key(paper)}",
                 on_click=open_step, args=(st, [paper], "Access & Evidence", origin))
    st.caption("4. Request a copy from the author. Use the contact details published with the paper:")
    st.code(request_text(paper), language=None)


def statement_checker(st, *, client=None) -> None:
    """Check licence wording copied from a website or a PDF footer."""
    with st.expander("Check a licence statement you found (website or PDF)"):
        statement = st.text_area("Licence statement", key="licence_statement")
        if not st.button("Check statement", key="check_licence_statement", disabled=not statement.strip()):
            return
        with st.spinner("Reading the statement..."):
            result = read_statement(statement, client=client or from_env())
        st.markdown(f"**Reuse: {result['label']}**")
        if result["suggestion"]:
            st.caption(f"Local model suggestion, not confirmed: the statement {result['suggestion']}. It quoted:")
            st.text(result["quote"])
        if result["note"]:
            st.caption(result["note"])


def collect_button(st, store, project_id: str | None, papers: list[dict]) -> None:
    """Download the free PDFs of every paper sent to Find & collect."""
    if not papers:
        return
    if st.button(f"Collect free PDFs ({len(papers)})", key="collect_pdfs", disabled=not project_id,
                 help="Saves arXiv copies to the active project" if project_id else "Choose a project first"):
        for paper in looked_up(st, papers, by_title=True):
            outcome = collect_pdf(store, project_id, paper)
            show = {"saved": st.success, "manual": st.info, "failed": st.error}[outcome["status"]]
            show(f"{paper.get('title') or 'Untitled'}: {outcome['message']}")
