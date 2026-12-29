"""Right-hand bar of the Manuscript view: a chat whose answers run through the evidence engine."""
from __future__ import annotations

from typing import Any

import streamlit as st

from .. import draft_autosave
from .. import manuscript_assistant as ma
from .. import manuscript_tools as mt
from ..data_skew import profile_skew
from ..dataset_upload import DatasetUploadError, process_upload_table
from ..local_chat_client import DEFAULT_MODEL
from ..research_sessions import load_draft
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
    "general": "General model answer: not from your saved papers",
    "general_unavailable": "No model answer",
    "out_of_scope": "Outside this workspace's scope",
    "unavailable": "Scope check failed",
}
KIND_PREFIX = {"inference": "*Inference:* ", "gap": "*Gap:* ", "context": "*From your project record:* "}


def _render_turn(turn: dict[str, Any], key: str) -> None:
    with st.chat_message("user"):
        st.markdown(turn["question"])
    with st.chat_message("assistant", avatar=":material/science:"):
        for s in turn["answer"]["statements"]:
            cites = " ".join(f"`{i}`" for i in s["evidence_ids"])
            prefix = KIND_PREFIX.get(s["kind"], "")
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
        if not turn["papers"]:
            return
        with st.expander(f"Evidence analysis · {len(turn['papers'])} paper(s)", expanded=False):
            for paper in turn["papers"]:
                st.markdown(f"**{paper['title']}** ({paper.get('year') or 'year n/a'})"
                            + (f" · from {paper['from_project']}" if paper.get("from_project") else ""))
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
    if turn.get("left_out_attachments"):
        st.caption(f"{turn['left_out_attachments']} attached paper(s) were not analysed: "
                   f"one answer reads at most {ma.MAX_ATTACHED}.")
    record = tools.get("record")
    if record:
        if record.get("lines"):
            with st.expander("From your project record", expanded=not turn.get("model", {}).get("used")):
                for line in record["lines"]:
                    st.text(line)
        else:
            st.caption("No focus, review or earlier analysis is saved for these papers yet.")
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
    clash = tools.get("contradiction")
    if clash:
        if clash.get("error"):
            st.caption(f"Contradiction check: {clash['error']}")
        else:
            st.markdown(f"**Contradiction check:** {clash['compared']} paper(s) compared, "
                        f"{len(clash['differing'])} pair(s) with differing findings.")
            for row in clash["differing"]:
                st.caption(f"{row['papers'][0]} vs {row['papers'][1]}: {row['reading'].replace('_', ' ')}")
    skew = tools.get("skew")
    if skew:
        if skew.get("error"):
            st.caption(f"Data skew: {skew['error']}")
        else:
            st.markdown(f"**Data skew:** {skew['file']} · {skew['rows']} row(s)"
                        + (" (file cut at the row limit)" if skew.get("truncated") else ""))
            st.dataframe([{"column": c["column"], "skew / imbalance": c.get("level"),
                           "skewness": c.get("skewness"), "class ratio": c.get("imbalance_ratio"),
                           "missing %": c.get("missing_percent")} for c in skew["columns"]], hide_index=True)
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


def _read_table(upload) -> dict[str, Any]:
    """Profile an attached file in memory; only the computed summary is kept, for this session."""
    try:
        table = process_upload_table(upload.getvalue(), upload.name)
    except DatasetUploadError as exc:
        return {"error": str(exc)}
    return {"file": table["profile"]["file_name"], "rows": len(table["rows"]),
            "truncated": table["profile"]["truncated"], "columns": profile_skew(table["columns"], table["rows"])}


def chat_papers(saved_items: list[dict[str, Any]], result: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Saved papers first, then the search results not already among them."""
    def key(paper):
        return str(paper.get("doi") or paper.get("title") or "").strip().casefold()
    seen = {key(p) for p in saved_items}
    extra = []
    for paper in (result or {}).get("papers", []):
        if key(paper) and key(paper) not in seen:
            seen.add(key(paper))
            extra.append(paper)
    return [*saved_items, *extra]


def render_research_chat(store, project_id: str | None, result: dict[str, Any] | None, *,
                         draft_scope: str = "local") -> None:
    """The Plan & Write chat on New Research, which can also answer from the results on the page."""
    try:
        project = store.get_project(project_id) if project_id else None
    except FileNotFoundError:
        project = None
    if project is None:
        st.markdown("#### Chat")
        st.caption("Choose or create a project in the sidebar to chat.")
        return
    render_assistant(store, project, chat_papers(list(project.get("saved_items", [])), result), None,
                     draft_scope=draft_scope, height=360, composer="research_chat_input",
                     intro="Ask about these results or your saved papers, or attach a data file.")


def render_assistant(store, project: dict[str, Any], saved_items: list[dict[str, Any]],
                     selected_paper: dict[str, Any] | None, *, draft_scope: str = "local",
                     intro: str = "How can I help? Ask a question, or attach a data file.",
                     height: int = 560, composer: str = "assistant_input",
                     attached: list[tuple[dict[str, Any], dict[str, Any]]] | None = None) -> None:
    pid = project["id"]
    history_key, data_key = f"assistant_history_{pid}", f"assistant_data_{pid}"
    history: list[dict[str, Any]] = st.session_state.setdefault(history_key, [])

    def clear() -> None:
        st.session_state[history_key] = []
        st.session_state.pop(data_key, None)

    if attached is None:  # the floating drawer has its own title
        st.markdown("#### Chat")
    client = ma.default_client(getattr(store, "root", None))
    if client is None:
        st.caption(f"Local model not running, so answers are quotes and computed results only. "
                   f"Install Ollama, then run `ollama pull {DEFAULT_MODEL}`.")
    # The message list is drawn above the box but filled after it, so a new turn needs no rerun.
    log = st.container(height=height, border=False)
    composer_key = f"{composer}_{pid}"
    binding = draft_autosave.restore(store, draft_scope, pid, "assistant", {composer_key: "composer"},
                                     name="assistant", committed=False)
    sent = st.chat_input("Ask anything…", key=composer_key, accept_file=True,
                         file_type=["csv", "tsv", "xlsx", "json", "jsonl"])
    status = st.container()  # the save status, filled after a sent message so it is up to date
    if sent:
        question = sent if isinstance(sent, str) else sent.text
        files = [] if isinstance(sent, str) else sent.files
        with log, st.spinner("Thinking…"):
            table = st.session_state.get(data_key)
            if files:
                table = st.session_state[data_key] = _read_table(files[0])
                if not question.strip():
                    question = f"Check {files[0].name} for data skew."
            written = load_draft(store, draft_scope, pid, "manuscript")
            notes = {key[5:]: value for key, value in written.items() if key.startswith("note:")}
            turn = ma.chat_turn(question, saved_items, project, client=client, history=history,
                                selected_id=(selected_paper or {}).get("id"),
                                store_root=getattr(store, "root", None), project_id=pid, table=table,
                                attached=attached or (), notes=notes)
        history.append(turn)
        draft_autosave.clear(store, draft_scope, binding, "composer")
    with status:
        draft_autosave.indicator(store, draft_scope, binding, [composer_key])
    with log:
        if not history:
            st.caption(intro)
        for i, turn in enumerate(history):
            _render_turn(turn, f"{pid}_{i}")
            _render_tools(turn, saved_items, f"{pid}_{i}")
    if history:
        st.button("Clear chat", key=f"assistant_clear_{pid}", type="tertiary", icon=":material/delete_sweep:",
                  on_click=clear)
