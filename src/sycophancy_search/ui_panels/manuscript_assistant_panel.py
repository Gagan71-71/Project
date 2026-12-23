"""Right-hand bar of the Manuscript view: a chat whose answers run through the evidence engine."""
from __future__ import annotations

from typing import Any

import streamlit as st

from .. import draft_autosave
from .. import manuscript_assistant as ma
from .. import manuscript_tools as mt
from ..local_chat_client import DEFAULT_MODEL
from . import evidence_actions as ev

READING_LABEL = {
    "direct_causal_assertion": "causal claim", "causal_evidence": "causal evidence",
    "temporal_association": "temporal association", "observational_association": "association",
    "predictive_relationship": "predictive", "mechanistic_hypothesis": "hypothesis", "null_finding": "null finding",
    "equivalence_finding": "equivalence", "insufficient_context": "insufficient context",
}
FLAG_LABEL = {
    "uncited_source_claim": "No evidence cited for this finding",
    "causal_wording_not_supported_by_design": "Causal wording, but the cited evidence is not causal by design",
}
MODE_LABEL = {
    "model_with_evidence_gatekeeper": "Model answer, checked by the evidence gatekeeper",
    "evidence_only": "Evidence only (local model not running)",
    "evidence_only_model_failed": "Evidence only (the model call failed)",
    "no_evidence": "No saved paper addresses this",
}


def _render_turn(turn: dict[str, Any], key: str) -> None:
    with st.chat_message("user"):
        st.markdown(turn["question"])
    with st.chat_message("assistant", avatar=":material/science:"):
        for s in turn["answer"]["statements"]:
            cites = " ".join(f"`{i}`" for i in s["evidence_ids"])
            prefix = "*Inference:* " if s["kind"] == "inference" else ("*Gap:* " if s["kind"] == "gap" else "")
            st.markdown(f"{prefix}{s['text']} {cites}")
            for flag in s.get("flags") or []:
                st.caption(f"⚠ {FLAG_LABEL.get(flag, flag.replace('_', ' '))}")
        if turn["answer"].get("dropped"):
            st.caption(f"⚠ {len(turn['answer']['dropped'])} statement(s) removed: they cited evidence that "
                       "was not in the analysed passages.")
        if turn["answer"].get("insufficient_evidence"):
            st.caption("The analysed evidence does not fully answer this question.")
        model = turn.get("model") or {}
        st.caption(f"{MODE_LABEL.get(turn['mode'], turn['mode'])}"
                   + (f" · {model['backend']}" if model.get("used") else "")
                   + (f" · model error: {model['error']}" if model.get("error") else "")
                   + " · not expert-validated")
        with st.expander(f"Evidence analysis · {len(turn['papers'])} paper(s)", expanded=False):
            for paper in turn["papers"]:
                st.markdown(f"**{paper['title']}** ({paper.get('year') or 'year n/a'})")
                st.caption(f"Chosen: {paper['why_selected'].replace('_', ' ')} · Read: {paper['basis'].replace('_', ' ').lower()}"
                           + (f" from {paper['document']} (matched by {paper['document_matched_by']})" if paper.get("document") else "")
                           + f" · Design: {paper['study_design'].replace('_', ' ')} · Role: {paper['evidence_role']}"
                           + f" · Coverage: {paper['coverage'].replace('_', ' ')}")
                details = []
                if paper.get("population"):
                    details.append(f"Population: {paper['population']}")
                if paper.get("sample_size"):
                    details.append(f"n: {paper['sample_size']}")
                for e in paper.get("effects") or []:
                    ci = e.get("confidence_interval") or {}
                    details.append(f"{e.get('measure') or 'effect'} {e.get('estimate')}"
                                   + (f" (CI {ci.get('low')}–{ci.get('high')})" if ci else ""))
                if paper.get("limitations"):
                    details.append(f"Limitations: {paper['limitations']}")
                if details:
                    st.caption(" · ".join(str(d) for d in details))
                if paper.get("missing_information"):
                    st.caption("Not reported: " + ", ".join(str(m).replace("_", " ") for m in paper["missing_information"]))
                for x in paper["passages"]:
                    reading = x["claim_reading"].get("classification") or "insufficient_context"
                    st.markdown(f"`{x['evidence_id']}` {'p. ' + str(x['page']) + ' · ' if x.get('page') else ''}"
                                f"{READING_LABEL.get(reading, reading)} · causal strength: "
                                f"{x['causal_strength'].replace('_', ' ')}")
                    st.caption(f"\u201c{x['quote']}\u201d")
                if paper["passage_basis"] == "no_sentence_matched_question":
                    st.caption("No sentence matched the question; the opening sentences are shown.")
                for c in paper.get("gatekeeper_reviewed_claims") or []:
                    st.caption(f"Reviewed claim: {c['cause']} → {c['effect']} ({c['relationship_type']}, "
                               f"causal strength {c['causal_strength'].replace('_', ' ')})")
                st.divider()
            for row in turn.get("cross_paper") or []:
                st.caption(f"Across papers: {row['reading'].replace('_', ' ')} (scope: {row['scope'].replace('_', ' ')})")
            st.download_button("Download this analysis (JSON)", ma.turn_to_json(turn), mime="application/json",
                               file_name="evidence-assistant-turn.json", key=f"assistant_dl_{key}")


def _render_tools(turn: dict[str, Any], saved_items: list[dict[str, Any]], key: str) -> None:
    tools = turn.get("tools") or {}
    neuro = tools.get("neurosync")
    if neuro:
        if neuro.get("error"):
            st.caption(f"NeuroSync could not answer: {neuro['error']}")
        summary = neuro.get("summary") or {}
        if summary.get("verdict"):
            st.markdown(f"**NeuroSync:** {summary['verdict']} · direction {summary.get('direction')} · "
                        f"strength {summary.get('strength')} · {neuro.get('papers')} abstract(s) read")
            for reason in summary.get("reasons") or []:
                st.caption(f"Why not stronger: {reason}")
    review = tools.get("systematic_review")
    if review:
        st.markdown(f"**Systematic review:** {review.get('error') or ''}" if review.get("error") else
                    f"**Systematic review:** {review['records']} record(s), {review['retained']} kept, "
                    f"{review['duplicates']} duplicate(s). Screening decisions are still yours.")
    data = tools.get("datasets")
    if data:
        if data.get("error"):
            st.caption(f"Datasets could not be read: {data['error']}")
        else:
            st.markdown(f"**Datasets in this project:** {len(data['records'])}")
            for row in data["records"]:
                st.caption(f"{row.get('file') or row['id']} · validation: {row.get('validation') or 'not validated'}")
    used = {p["paper_id"] for p in turn.get("papers", [])}
    papers = [x for x in saved_items if ma.paper_ref(x) in used]
    if "systematic_review" in tools:
        papers = mt.scope(turn["question"], saved_items, papers)
    if papers:
        with st.popover("Open these papers in…"):
            for step, label, _ in ev.STEPS:
                st.button(label, key=f"assistant_open_{step}_{key}", on_click=ev.open_step,
                          args=(st, papers, step, "Manuscript assistant"))


def render_assistant(store, project: dict[str, Any], saved_items: list[dict[str, Any]],
                     selected_paper: dict[str, Any] | None, *, draft_scope: str = "local") -> None:
    pid = project["id"]
    history_key = f"assistant_history_{pid}"
    history: list[dict[str, Any]] = st.session_state.setdefault(history_key, [])
    head = st.columns([0.72, 0.28], vertical_alignment="center")
    head[0].markdown("#### Evidence assistant")
    if history and head[1].button("Clear", key=f"assistant_clear_{pid}", type="tertiary", icon=":material/delete_sweep:"):
        st.session_state[history_key] = []
        st.rerun()
    st.caption("Ask about your saved papers. Each answer runs the evidence engine first (context, passages, "
               "claim reading, causal strength, cross-paper checks) and cites the passages it used. Causal questions "
               "also run NeuroSync; ask about duplicates, screening or datasets to run those.")
    client = ma.default_client(getattr(store, "root", None))
    if client is None:
        st.caption(f"Local model not running, so answers quote the evidence only. Free setup: install Ollama, "
                   f"then run `ollama pull {DEFAULT_MODEL}`.")
    else:
        st.caption(f"Model: {client.model} (free, on this computer)")
    titles = {ma.paper_ref(x): (x.get("title") or "Untitled")[:80] for x in saved_items}
    pinned = st.multiselect("Refer to papers", list(titles), format_func=titles.get, key=f"assistant_refs_{pid}",
                            placeholder="Optional: or name a paper in your question")
    with st.container(height=560, border=False):
        if not history:
            st.caption("Try: “What did the cohort study find about stroke?” or “Compare the trials on blood "
                       "pressure lowering.” Say “this paper” to ask about the paper selected on the left.")
        for i, turn in enumerate(history):
            _render_turn(turn, f"{pid}_{i}")
            _render_tools(turn, saved_items, f"{pid}_{i}")
    composer_key = f"assistant_input_{pid}"
    binding = draft_autosave.restore(store, draft_scope, pid, "assistant", {composer_key: "composer"},
                                     name="assistant", committed=False)
    question = st.chat_input("Ask about your papers…", key=composer_key)
    draft_autosave.indicator(store, draft_scope, binding, [composer_key])
    if question:
        with st.spinner("Analysing the evidence…"):
            turn = ma.answer(question, saved_items, project, client=client, pinned=pinned,
                             selected_id=(selected_paper or {}).get("id"), history=history)
            used = {p["paper_id"] for p in turn["papers"]}
            turn["tools"] = mt.run(question, saved_items, [x for x in saved_items if ma.paper_ref(x) in used],
                                   client=client, store_root=getattr(store, "root", None), project_id=pid)
        history.append(turn)
        draft_autosave.clear(store, draft_scope, binding, "composer")
        st.rerun()
