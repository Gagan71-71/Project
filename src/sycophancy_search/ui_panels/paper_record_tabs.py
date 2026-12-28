"""Study facts for Evidence & claims, and the Dataset provenance and Study appraisal tabs."""
from __future__ import annotations

import json

from .. import assistant_context as ac, back_navigation, paper_checks as pc, paper_records as records
from ..scientific_assurance import APPRAISAL_DOMAINS, validate_study_appraisal
from .saved_paper_panel import latest_analysis, log

RISKS = {"Not rated": None, "Low": "low", "Some concerns": "some_concerns", "Moderate": "moderate",
         "Serious": "serious", "Critical": "critical"}
CONCERNS = {"comparator_validity": "Fair comparison", "missing_data": "Missing data",
            "selective_reporting": "Results left unreported"}


def concern_label(domain: str) -> str:
    return CONCERNS.get(domain) or domain.replace("_", " ").capitalize()


def _save_corrections(st, store, pid, item, corrections, summary) -> None:
    store.update_saved_item(pid, item["id"], {"integrity_corrections": corrections})
    log(store, pid, item, kind="Correction", status="final", tabs=["Evidence & claims"], summary=summary)
    st.rerun()


def _fact(st, store, pid, item, row, original) -> None:
    """One study fact with its quote, an edit control and, once edited, Undo."""
    left, right = st.columns([0.8, 0.2])
    value = row["value"] if row["value"] not in (None, "") else "Not reported"
    left.markdown(f"**{row['label']}**")
    left.text(str(value))
    key = f"{item['id']}_{row['field']}"
    corrections = item.get("integrity_corrections") or {}
    if row["corrected"]:
        left.caption("Corrected by you. Original answer:")
        left.text(str(original if original not in (None, "") else "Not reported"))
        if left.button("Undo", key="undo_correct_" + key):
            _save_corrections(st, store, pid, item, {k: v for k, v in corrections.items() if k != row["field"]},
                              f"{row['label']}: correction undone")
    elif row["quote"]:
        left.caption(f"Page {row['page']}:")
        left.text(f"“{row['quote']}”")
    with right.popover("Edit", icon=":material/edit:"):
        # the current value is part of the key, so the box never offers a value that was undone
        new = st.text_input(row["label"], value=str(row["value"] or ""), key=f"correct_{key}_{row['value']}")
        if st.button("Save correction", key="save_correct_" + key) and new.strip() != str(row["value"] or ""):
            _save_corrections(st, store, pid, item, {**corrections, row["field"]: new.strip()},
                              f"{row['label']}: {row['value'] or 'not reported'} → {new.strip() or 'blank'}")


def study_summary(st, store, pid, item) -> None:
    """Problems first, then the study facts, at the top of Evidence & claims."""
    entry = latest_analysis(item)
    if not entry:
        return
    report = records.health_report(item, entry["result"])
    if report["flags"]:
        st.markdown("#### Needs your attention")
        for flag in report["flags"]:
            st.warning(flag)
    st.markdown("#### About this study")
    if report["review_of_articles"]:
        st.info("This looks like a review of published articles, so checks about participants are hidden.")
    study = entry["result"].get("study") or {}
    known = [r for r in report["rows"] if r["corrected"] or r["value"] not in (None, "")]
    missing = [r for r in report["rows"] if r not in known]
    for row in known:
        _fact(st, store, pid, item, row, study.get(row["field"]))
    if missing and st.toggle(f"Show fields not reported ({len(missing)})", key="missing_" + item["id"]):
        for row in missing:
            _fact(st, store, pid, item, row, study.get(row["field"]))
    st.caption(pc.status_line(item))
    citations = item.get("cited_by_count")
    st.caption(f"Citations: {citations if citations is not None else 'not available'}. "
               "This shows attention, not quality.")
    st.caption("No overall score is given. Check each figure against its quote.")
    st.markdown("#### What the paper claims")


def dataset_provenance(st, store, pid, item) -> None:
    entry = latest_analysis(item)
    info = (entry or {}).get("provenance")
    if not info:
        st.info("Nothing recorded yet. Analyse full paper records which PDF was read.")
        return
    st.text(f"PDF file: {info['file_name']}")
    st.text(f"Added: {str(info['added_at'])[:16].replace('T', ' ')} UTC")
    st.text(f"File fingerprint: {str(info.get('sha256') or 'not recorded')[:20]}")
    st.text(f"Pages read: {info['pages_read']} of {info['pages_total']}")
    st.text(f"Source: {info['origin']}")
    st.caption("Where the file was first published and permission to reuse it are not established by this record.")
    quotes = [(c.get("quote"), c.get("page")) for c in entry["result"].get("claims", [])]
    quotes += [(c.get("exact_quote"), c.get("page")) for c in entry["result"].get("causal", [])]
    quotes = [q for q in quotes if q[0]]
    if quotes:
        pick = st.selectbox("Trace a quote", range(len(quotes)),
                            format_func=lambda i: f"Page {quotes[i][1]} · {quotes[i][0][:80]}", key="trace_" + item["id"])
        quote, page = quotes[pick]
        document = next((a for a in store.get_project(pid).get("artifacts", [])
                         if a.get("type") == "source_document"
                         and a.get("payload", {}).get("sha256") == info.get("sha256")), None)
        text = next((p.get("text") for p in ((document or {}).get("payload") or {}).get("pages", [])
                     if p.get("page") == page), None)
        if text:
            with st.expander(f"Page {page} of {info['file_name']}"):
                st.text(text)
        else:
            st.caption("The page text is not stored in this project.")
    st.download_button("Download record", json.dumps(info, ensure_ascii=False, indent=2),
                       file_name="pdf-record.json", mime="application/json", key="provenance_" + item["id"],
                       on_click=log, args=(store, pid, item),
                       kwargs={"kind": "PDF record downloaded", "status": "final", "tabs": ["Dataset provenance"],
                               "summary": f"{info['file_name']}, {info['pages_read']} of {info['pages_total']} pages."})


def study_appraisal(st, store, pid, item) -> None:
    saved = item.get("appraisal") or {}
    previous = saved.get("domains") or {}
    st.caption("You make these judgements. A rating needs a reason and a page. No overall score is given.")
    entry = latest_analysis(item)
    if entry:
        framework = records.health_report(item, entry["result"])["framework"]
        st.caption("Suggested checklist: " + (framework or "choose by hand"))
    key = item["id"]
    name = st.text_input("Your name", value=saved.get("reviewer_id", ""), key="appraiser_" + key)
    extra = st.multiselect("Add another concern", [d for d in APPRAISAL_DOMAINS if d not in CONCERNS],
                           default=[d for d in previous if d not in CONCERNS], format_func=concern_label,
                           key="concerns_" + key)
    domains = {}
    for domain in [*CONCERNS, *extra]:
        old = previous.get(domain) or {}
        risk_col, reason_col, page_col = st.columns([0.25, 0.6, 0.15])
        labels = list(RISKS)
        start = next((i for i, x in enumerate(labels) if RISKS[x] == old.get("risk")), 0)
        risk = risk_col.selectbox(concern_label(domain), labels, index=start, key=f"risk_{key}_{domain}")
        reason = reason_col.text_input("Reason", value=old.get("rationale", ""), key=f"reason_{key}_{domain}")
        page = page_col.text_input("Page", value=", ".join(e.removeprefix("page-") for e in old.get("evidence_ids", [])),
                                   key=f"page_{key}_{domain}")
        if RISKS[risk]:
            domains[domain] = {"risk": RISKS[risk], "rationale": reason.strip(),
                               "evidence_ids": [f"page-{p.strip()}" for p in page.split(",") if p.strip()]}
    if st.button("Save my appraisal", key="save_appraisal_" + key, type="primary"):
        entry = latest_analysis(item)
        framework = (records.health_report(item, entry["result"])["framework"] if entry else None)
        checked = validate_study_appraisal({"reviewer_id": name.strip(), "framework": framework or "Reviewer checklist",
                                            "domains": domains})
        if not name.strip() or not domains:
            st.error("Enter your name and rate at least one concern.")
        elif not checked["valid"]:
            st.error("Each rating needs both a reason and a page.")
        else:
            store.update_saved_item(pid, key, {"appraisal": checked})
            lines = "; ".join(f"{concern_label(d)}: {r['risk'].replace('_', ' ')}, {r['rationale']} "
                              f"({', '.join(r['evidence_ids'])})" for d, r in checked["domains"].items())
            log(store, pid, item, kind="Study appraisal", status="final", tabs=["Study appraisal"],
                summary=f"By {checked['reviewer_id']}. {lines}", appraisal=checked)
            st.success("Saved. It is in Review history.")


FOCUS_FIELDS = (("question", "What do you want from this paper?"), ("points", "Points to focus on"),
                ("careful", "Be careful about, or leave out"))


def focus(st, store, pid, item) -> None:
    """The researcher's own intent for this paper; drafting and the assistant read it."""
    saved = ac.focus_of(item)
    st.caption("Your intent for this paper. Plan & Write and the assistant use it to decide what to emphasise. "
               "It is never treated as a finding of the paper.")
    key = item["id"]
    values = {name: st.text_area(label, key=back_navigation.prefilled(st.session_state, f"focus_{name}_{key}",
                                                                      saved.get(name, "")), height=80)
              for name, label in FOCUS_FIELDS}
    values["uses"] = st.multiselect("How will you use it?", list(ac.USES), key=back_navigation.prefilled(
        st.session_state, f"focus_uses_{key}", saved.get("uses", [])))
    if st.button("Save focus", key="save_focus_" + key, type="primary"):
        new = ac.focus_of({"focus": values})
        if new == saved:
            st.caption("Nothing was changed.")
            return
        store.update_saved_item(pid, key, {"focus": new})
        log(store, pid, item, kind="Focus saved", status="final", tabs=["My focus"],
            summary=new.get("question") or "Focus updated." if new else "Focus cleared.")
        st.rerun()
