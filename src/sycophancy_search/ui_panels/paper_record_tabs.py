"""Evidence integrity, Dataset provenance and Study appraisal tabs for one saved paper."""
from __future__ import annotations

import json

from .. import paper_checks as pc, paper_records as records
from ..scientific_assurance import APPRAISAL_DOMAINS, validate_study_appraisal
from .saved_paper_panel import latest_analysis, log

RISKS = {"Not rated": None, "Low": "low", "Some concerns": "some_concerns", "Moderate": "moderate",
         "Serious": "serious", "Critical": "critical"}
CONCERNS = {"comparator_validity": "Fair comparison", "missing_data": "Missing data",
            "selective_reporting": "Results left unreported"}


def concern_label(domain: str) -> str:
    return CONCERNS.get(domain) or domain.replace("_", " ").capitalize()


def evidence_integrity(st, store, pid, item) -> None:
    entry = latest_analysis(item)
    if not entry:
        st.info("Full paper needed. Use Analyse full paper to fill in this report.")
        return
    report = records.health_report(item, entry["result"])
    if entry["result"].get("unread_pages"):
        st.warning(f"Pages not fully read: {entry['result']['unread_pages']}. Details on them are missing.")
    if report["review_of_articles"]:
        st.info("This looks like a review of published articles, so checks about participants are hidden.")
    for flag in report["flags"]:
        st.warning(flag)
    for row in report["rows"]:
        left, right = st.columns([0.8, 0.2])
        value = row["value"] if row["value"] not in (None, "") else "Not reported"
        left.markdown(f"**{row['label']}**")
        left.text(str(value))
        if row["corrected"]:
            left.caption("Corrected by you")
        elif row["quote"]:
            left.caption(f"Page {row['page']}:")
            left.text(f"“{row['quote']}”")
        key = f"{item['id']}_{row['field']}"
        with right.popover("Correct"):
            new = st.text_input(row["label"], value=str(row["value"] or ""), key="correct_" + key)
            if st.button("Save correction", key="save_correct_" + key) and new.strip() != str(row["value"] or ""):
                store.update_saved_item(pid, item["id"], {"integrity_corrections": {
                    **(item.get("integrity_corrections") or {}), row["field"]: new.strip()}})
                log(store, pid, item, kind="Correction", status="final", tabs=["Evidence integrity"],
                    summary=f"{row['label']}: {row['value'] or 'not reported'} → {new.strip() or 'blank'}")
                st.rerun()
    st.markdown("**Record check**")
    st.caption(pc.status_line(item))
    citations = item.get("cited_by_count")
    st.caption(f"Citations: {citations if citations is not None else 'not available'}. "
               "This shows attention, not quality.")
    st.caption("Suggested checklist: " + (report["framework"] or "choose by hand"))
    st.caption("No overall score is given. Check each figure against its quote.")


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
