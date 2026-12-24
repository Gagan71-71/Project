"""Analysis tabs inside one paper's expansion in the search results.

NeuroSync runs here, on this paper alone. The other tabs open the existing tool
with the paper attached. Nothing runs without a button press, and the tabs hold
no expanders because they are drawn inside one.
"""
from __future__ import annotations

from typing import Any, Callable

from . import evidence_actions as ev
from .. import back_navigation


def _open_datasets(st, paper: dict[str, Any]) -> None:
    st.session_state["dataset_focus"] = paper.get("title") or "Untitled paper"
    st.session_state["page"] = "Research Facets"


def _neurosync(st, paper, key, *, question, store, project_id, verify, allowed, render_verdict, render_reading) -> None:
    render_reading(paper.get("causal_reading"))
    abstract = str(paper.get("abstract") or "").strip()
    asked = st.text_input("Causal question", key=back_navigation.prefilled(st.session_state, f"pa_question_{key}", question))
    state_key = f"pa_neurosync_{key}"
    if not abstract:
        st.caption("No abstract was supplied, so NeuroSync has nothing to read. Use Evidence with the PDF.")
    if st.button("Run NeuroSync on this paper", key=f"pa_run_{key}", disabled=not (abstract and asked.strip())):
        if allowed():
            with st.spinner("NeuroSync is reading this paper…"):
                try:
                    from ..causal_engine_service import answer_causal_question
                    out = answer_causal_question(asked.strip(), papers=[dict(paper)], verify=verify, harms=0)
                    st.session_state[state_key] = {"question": asked.strip(), "summary": out.get("summary") or {},
                                                   "pool_size": out.get("pool_size", 0), "error": out.get("error")}
                except Exception as exc:
                    st.session_state[state_key] = {"error": f"{type(exc).__name__}: {exc}"}
            done = st.session_state[state_key]
            from .saved_paper_panel import log_for_paper
            log_for_paper(store, project_id, paper, kind="NeuroSync", why=asked.strip(),
                          status="failed" if done.get("error") else "draft",
                          summary=done.get("error") or f"Verdict: {(done.get('summary') or {}).get('verdict')}",
                          result={})
    reading = st.session_state.get(state_key)
    if not reading:
        return
    not_causal = (reading.get("summary") or {}).get("verdict") == "NOT_CAUSAL"
    if reading.get("error") and not not_causal:
        st.error(f"NeuroSync could not answer: {reading['error']}")
    if reading.get("summary"):
        if not not_causal:
            st.caption(f"Reading of this one paper's abstract for: {reading['question']}")
        render_verdict(reading)
        if not not_causal and st.button("Save to project", key=f"pa_save_{key}", disabled=not project_id):
            refs = [str(paper[k]) for k in ("doi", "url", "title") if paper.get(k)]
            store.add_artifact(project_id, "causal_evidence_extraction",
                               "NeuroSync: " + str(paper.get("title") or "Untitled")[:120], reading, source_refs=refs)
            st.success("Saved. It shows under this paper in Saved Papers, Causal analysis.")


def render(st, paper: dict[str, Any], *, question: str, store: Any, project_id: str | None, verify: bool,
           pages: set[str], allowed: Callable[[], bool], render_verdict: Callable[..., None],
           render_reading: Callable[..., None]) -> None:
    key = ev.paper_key(paper)
    st.markdown("**Analyses for this paper**")
    neuro, evidence, data, quality, review = back_navigation.tabs(
        st, ["NeuroSync", "Evidence", "Datasets", "Quality", "Systematic review"], f"tabs_paper_{key}")
    with neuro:
        _neurosync(st, paper, key, question=question, store=store, project_id=project_id, verify=verify,
                   allowed=allowed, render_verdict=render_verdict, render_reading=render_reading)
    for tab, step in ((evidence, "Access & Evidence"), (evidence, "Evidence Lab"),
                      (quality, "Scientific Assurance"), (review, "Systematic Review")):
        with tab:
            if step not in pages:
                continue
            _, label, purpose = next(s for s in ev.STEPS if s[0] == step)
            st.caption(purpose)
            st.button(label, key=f"pa_{step}_{key}", on_click=ev.open_step, args=(st, [paper], step, "Search results"))
    with data:
        if "Research Facets" in pages:
            st.caption("Upload a dataset and profile it. The dataset is not linked to this paper automatically.")
            st.button("Open dataset upload", key=f"pa_data_{key}", on_click=_open_datasets, args=(st, paper))
