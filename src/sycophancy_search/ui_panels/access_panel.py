"""Streamlit pieces for reading access: ways to get a paywalled paper, and PDF collection."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..licence_lookup import (enrich, has_full_text, library_url, load_cache, paper_id, remembered,
                              request_text, save_cache)
from ..licensing.licence_model import read_statement
from ..local_chat_client import from_env
from ..safe_links import safe_external_url
from .evidence_actions import paper_key

CACHE_KEY = "licence_lookup_cache"


def _cache_file(store) -> Path:
    return Path(store.root) / "licence_lookups.json"


def _cache(st, store) -> dict:
    if CACHE_KEY not in st.session_state:
        st.session_state[CACHE_KEY] = load_cache(_cache_file(store))
    return st.session_state[CACHE_KEY]


def _check(st, store, papers: list[dict], *, by_title: bool) -> list[dict]:
    cache = _cache(st, store)
    with st.spinner("Checking licences and free copies..."):
        checked = enrich(papers, cache, by_title=by_title)
    try:
        save_cache(_cache_file(store), cache)
    except OSError:
        st.caption("The results could not be saved and will last only for this session.")
    return checked


def looked_up(st, store, papers: list[dict], *, key: str, by_title: bool = False) -> list[dict]:
    """The papers with saved licence results. Goes online only when the button is pressed."""
    if not papers:
        return []
    cache = _cache(st, store)

    def unfinished(paper: dict) -> bool:
        row = cache.get((paper_id(paper), by_title))
        return row is None or bool(row["failed"])

    asked = f"licence_check_asked_{key}"
    if st.session_state.pop(asked, False):
        todo = [p for p in papers if unfinished(p)]
        if not todo:  # everything is checked: the button asks for a fresh check
            todo = papers
            for paper in todo:
                cache.pop((paper_id(paper), by_title), None)
        _check(st, store, todo, by_title=by_title)
    waiting = sum(1 for p in papers if unfinished(p))
    st.button(f"Run licence check ({waiting} unchecked)" if waiting else "Check licences again",
              key=f"run_licence_check_{key}", on_click=st.session_state.__setitem__, args=(asked, True))
    return remembered(papers, cache, by_title=by_title)


def ways_to_get(st, paper: dict[str, Any], *, key_prefix: str, upload_for: str | None = None) -> None:
    """Shown when no free full copy is known."""
    if has_full_text(paper):
        return
    if paper.get("licence_checked") is False:
        st.info("Not checked for a free full copy yet. Use Run licence check above the list.")
    else:
        st.warning("No free full copy found. Only the abstract or record is available here.")
    doi = str(paper.get("doi") or paper.get("found_doi") or "").removeprefix("https://doi.org/")
    publisher = "https://doi.org/" + doi if doi else safe_external_url(paper.get("url"))
    first, second, third = st.columns(3)
    first.link_button("1. Check your library", library_url(paper))
    if publisher:
        second.link_button("2. Buy or view at publisher", publisher,
                           help="Reuse permissions are usually linked from this page too")
    if upload_for:
        # Opens the upload box that Analyse full paper shows below.
        third.button("3. Upload your PDF", key=f"upload_{key_prefix}_{paper_key(paper)}",
                     on_click=st.session_state.__setitem__, args=("need_pdf_" + upload_for, True))
    else:
        third.caption("3. Have the PDF? Save this paper, then upload it from Saved Papers.")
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
