"""What one saved paper says about the reader's question, under its Causal analysis tab.

NeuroSync reads this paper alone: the abstract, plus selected full-text passages when an
open-access copy is found. Nothing runs without a button press.
"""
from __future__ import annotations

from typing import Any, Callable

from .. import back_navigation
from .saved_paper_panel import log


def render(st, store: Any, project_id: str, item: dict[str, Any], *, question: str, verify: bool,
           allowed: Callable[[], bool], render_verdict: Callable[..., None]) -> None:
    key = str(item["id"])
    check = item.get("question_check") or {}
    st.markdown("**What does this paper say about my question?**")
    asked = st.text_input("Your question", key=back_navigation.prefilled(
        st.session_state, f"pa_question_{key}", check.get("question") or question))
    abstract = str(item.get("abstract") or "").strip()
    if not abstract:
        st.caption("This paper has no saved abstract, so this check cannot run. Use Analyse full paper.")
    if st.button("Check this paper", key=f"pa_run_{key}", disabled=not (abstract and asked.strip())) and allowed():
        with st.spinner("Reading this paper…"):
            try:
                from ..causal_engine_service import answer_causal_question
                out = answer_causal_question(asked.strip(), papers=[dict(item)], verify=verify, harms=0)
                done = {"question": asked.strip(), "summary": out.get("summary") or {},
                        "pool_size": out.get("pool_size", 0), "error": out.get("error")}
            except Exception as exc:
                done = {"question": asked.strip(), "summary": {}, "error": f"{type(exc).__name__}: {exc}"}
        verdict = done["summary"].get("verdict")
        failed = bool(done["error"]) and verdict != "NOT_CAUSAL"
        if failed:  # an earlier answer stays as it was
            st.error(f"NeuroSync could not answer: {done['error']}")
        else:
            check = item["question_check"] = done
            store.update_saved_item(project_id, item["id"], {"question_check": done})
        log(store, project_id, item, kind="NeuroSync", why=asked.strip(), tabs=["Causal analysis"],
            status="failed" if failed else "final",
            summary=done["error"] if failed else f"Verdict: {verdict}")
    if check.get("summary"):
        st.caption(f"Answer for: {check['question']}")
        render_verdict(check, single=True)
