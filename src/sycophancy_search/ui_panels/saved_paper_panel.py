"""Warnings with Resolve, full-paper analysis and review history for one saved paper."""
from __future__ import annotations

import hashlib
import json

from .. import accuracy_log, draft_autosave, figure_reading as fr, full_paper_analysis as fpa, paper_checks as pc, paper_records as records
from .. import link_validation, paper_sections as ps, section_analysis as sa
from ..causal_graph import build_causal_graph, find_causal_paths
from ..data_skew import profile_skew
from ..dataset_upload import DatasetUploadError, process_upload_table
from . import evidence_actions as ev
from .. import back_navigation

ADVICE = {
    "retracted": "A retraction cannot be fixed. You can hide this message; the Retracted label stays.",
    "concern": "Open the paper and read the published notice before relying on it.",
    "corrected": "Open the paper and use the corrected version.",
    "unverified": "Add or correct the DOI under “Edit the details”, and the paper is checked again.",
}


def log(store, pid, item, **entry):
    """One Review history entry for a saved paper."""
    return store.record_history(pid, item["id"], entry)


ANALYSIS_TABS = ["Evidence & claims", "Causal analysis", "Dataset analysis", "Methodology", "Experiments"]


def _check_again(store, pid, item, changes=None):
    updated = {**item, **(changes or {})}
    result = pc.recheck(updated)
    fixes = result["paper_check"]["auto_fixes"]
    store.update_saved_item(pid, item["id"], {**(changes or {}), **result})
    for fix in fixes:
        log(store, pid, item, kind="Automatic fix", status="final", tabs=["Paper warnings"],
             summary=f"Filled {fix['field']} with {fix['new']} from {fix['source']} (was blank).")


def recheck_stale(st, store, pid, items, limit=3) -> bool:
    """Recheck saved papers whose last check is old. Returns True when something was updated."""
    stale = [x for x in items if pc.is_stale(x)][:limit]
    for item in stale:
        with st.spinner(f"Rechecking {item.get('title', 'a saved paper')}…"):
            try:
                _check_again(store, pid, item)
            except Exception as exc:
                st.caption(f"Recheck could not run ({type(exc).__name__}).")
    return bool(stale)


def _resolved(st, store, pid, item, warning, summary):
    resolved = {**(item.get("resolved_warnings") or {}), warning["id"]: warning["text"]}
    store.update_saved_item(pid, item["id"], {"resolved_warnings": resolved})
    log(store, pid, item, kind="Warning resolved", status="final", why=warning["text"], tabs=["Paper warnings"], summary=summary)
    st.rerun()


def _use_suggestion(st, store, pid, item, warning):
    field = warning["field"]
    check = dict(item["paper_check"])
    check["warnings"] = [w for w in check["warnings"] if w["id"] != warning["id"]]
    if not check["warnings"] and check["status"] == "warning":
        check["status"] = "verified"
    store.update_saved_item(pid, item["id"], {field: warning["suggestion"], "paper_check": check})
    log(store, pid, item, kind="Warning resolved", status="final", why=warning["text"], tabs=["Paper warnings"],
         summary=f"Changed {field} from {item.get(field) or 'blank'} to {warning['suggestion']}.")
    st.rerun()


def _edit_details(st, store, pid, item, warning, key):
    values = {name: st.text_input(label, key=back_navigation.prefilled(st.session_state, f"fix_{name}_{key}", str(item.get(name) or "")))
              for name, label in (("title", "Title"), ("year", "Year"), ("doi", "DOI"))}
    if st.button("Save and check again", key="manual_" + key):
        changed = {k: v.strip() for k, v in values.items() if v.strip() != str(item.get(k) or "")}
        if not changed:
            st.caption("Nothing was changed.")
            return
        _check_again(store, pid, item, changed)
        log(store, pid, item, kind="Manual edit", status="final", why=warning["text"], tabs=["Paper warnings"],
             summary="; ".join(f"{k}: {item.get(k) or 'blank'} → {v or 'blank'}" for k, v in changed.items()))
        st.rerun()


def _resolve_choices(st, store, pid, item, warning, key):
    """One question, then the choices that answer it."""
    field, suggestion = warning.get("field"), warning.get("suggestion")
    if field and suggestion:
        saved = item.get(field) or "blank"
        st.markdown(f"**Which {'year is' if field == 'year' else 'authors are'} right?**")
        use, keep = st.columns(2)
        if use.button(f"Use Crossref's: {suggestion}", key="apply_" + key, type="primary", width="stretch"):
            _use_suggestion(st, store, pid, item, warning)
        if keep.button(f"Keep mine: {saved}", key="resolve_" + key, width="stretch"):
            _resolved(st, store, pid, item, warning, f"Kept the saved {field}: {saved}.")
    else:
        st.markdown("**What would you like to do?**")
        st.caption(ADVICE.get(warning["id"], "Open the paper and compare it with the saved details."))
        if item.get("doi"):
            st.link_button("Open the paper", "https://doi.org/" + str(item["doi"]))
        if st.button("Hide this warning", key="resolve_" + key):
            _resolved(st, store, pid, item, warning, "Marked as resolved.")
    if st.toggle("Edit the details", key="edit_" + key):
        _edit_details(st, store, pid, item, warning, key)


def warnings(st, store, pid, item):
    if pc.is_retracted(item):
        st.markdown(":red[**Retracted**]")
    found = pc.open_warnings(item)
    for warning in found:
        key = f"{item['id']}_{warning['id']}"
        with st.container(border=True):
            message, action = st.columns([0.8, 0.2])
            message.markdown("⚠️ " + warning["text"])
            opened = "resolving_" + key
            if action.button("Close" if st.session_state.get(opened) else "Resolve", key="open_" + key, width="stretch"):
                st.session_state[opened] = not st.session_state.get(opened)
                st.rerun()
            if st.session_state.get(opened):
                _resolve_choices(st, store, pid, item, warning, key)
    status = (item.get("paper_check") or {}).get("status")
    if not found and status in (None, "not_checked"):
        message, action = st.columns([0.8, 0.2])
        message.caption("Not checked yet.")
        if action.button("Check now", key="recheck_" + item["id"], width="stretch"):
            check_again(store, pid, item)
            st.rerun()


def check_again(store, pid, item):
    """The reader asked for a new record check: run it and note it in Review history."""
    _check_again(store, pid, item)
    current = next(x for x in store.get_project(pid)["saved_items"] if x["id"] == item["id"])
    log(store, pid, item, kind="Record check", status="final", tabs=["Paper warnings"],
        summary=pc.status_line(current))


def _run(st, store, pid, item, extraction, why, source, document_id, content, *, rerun=True):
    """Analyse and keep a draft in Review history from the first batch onwards."""
    bar = st.progress(0.0, text="Reading the paper…")
    try:
        client = records.RecordingClient(fpa.model_client())
        entry = log(store, pid, item, kind="Full paper analysis", why=why, status="draft",
                     summary="Started, not finished yet.", result={},
                     tabs=ANALYSIS_TABS)
    except Exception as exc:
        log(store, pid, item, kind="Full paper analysis", why=why, status="failed",
             summary=f"{type(exc).__name__}: {exc}")
        st.error(f"Claude is not available: {exc}")
        return

    def save(result, share, *, summary=None, status="draft"):
        store.record_history(pid, item["id"], {**entry, "status": status, "result": result,
            "provenance": records.provenance(extraction, source, result.get("unread_pages", [])),
            "receipt": records.receipt(item, extraction, source, model=str(result.get("model") or ""),
                                       prompts=client.prompts, why=why), "summary": summary or (
            f"Partly done: {len(result['claims'])} evidence claims, {len(result['causal'])} causal claims.")})
        bar.progress(share, text="Reading the paper…")

    try:
        result = fpa.analyse(client, extraction, str(item.get("doi") or item["id"]), progress=save, question=why)
        result["document_id"] = document_id
        try:
            result.update(fr.read_figures(client, content, progress=lambda share: bar.progress(
                share, text="Reading the figures…")))
        except Exception as exc:  # the text claims are kept even if figures cannot be read
            result["figure_errors"] = [f"{type(exc).__name__}: {exc}"]
        try:
            result.update(ps.read_sections(client, extraction, str(item.get("doi") or item["id"]),
                                           bookmarks=sa.pdf_bookmarks(content), progress=lambda share: bar.progress(
                share, text="Reading the datasets, methodology and experiments…")))
        except Exception as exc:  # the claims are kept even if these tabs cannot be filled
            result["sections_errors"] = [f"{type(exc).__name__}: {exc}"]
    except Exception as exc:
        store.record_history(pid, item["id"], {**entry, "status": "failed", "summary": f"{type(exc).__name__}: {exc}"})
        st.error(f"Analysis failed: {exc}")
        return
    unread = f" Pages not fully read: {result['unread_pages']}." if result["unread_pages"] else ""
    if result.get("figures_not_read") or result.get("figure_errors"):
        unread += f" Figures not read: {', '.join(result.get('figures_not_read') or []) or 'all'}."
    if result.get("sections_errors"):
        unread += " Dataset, methodology and experiment reading was not complete."
    save(result, 1.0, summary=f"{len(result['claims'])} evidence claims and {len(result['causal'])} causal claims "
                              f"and {len(result.get('figures', []))} figures from {result['pages_total']} pages.{unread}")
    accuracy_log.start(store.root, pid, item, result["causal"])
    if rerun:
        st.rerun()


def section_analysis_entry(item):
    """The analysis the section tabs show: one with placement and checks beats an older one without,
    even if the older one was saved as final."""
    for needed in ("section_context", "sections"):
        entry = latest_analysis({"history": [h for h in item.get("history") or []
                                             if needed in (h.get("result") or {})]})
        if entry:
            return entry
    return None


def outdated(items):
    """Analysed papers whose analysis predates placement, gaps and checks."""
    return [x for x in items if latest_analysis(x)
            and "section_context" not in (section_analysis_entry(x) or {}).get("result", {})]


def update_outdated(st, store, pid, items, *, allowed) -> None:
    """One button that runs the full analysis again on every older one with a stored PDF."""
    old = outdated(items)
    if not old or not st.button(f"Update {len(old)} older analysis(es)", key="update_outdated",
                                help="Runs Analyse full paper again on each, which uses model calls"):
        return
    if not allowed():
        return
    skipped = []
    for item in old:
        try:
            document = fpa.saved_document(store.get_project(pid), item)
            if document is None:
                skipped.append(item.get("title") or "Untitled paper")
                continue
            name, content = store.read_document_bytes(pid, document["id"])
            st.caption(f"Updating {item.get('title') or 'Untitled paper'}")
            _run(st, store, pid, item, fpa.extract_bytes(content, store.root.parent / "extraction_cache"),
                 latest_analysis(item).get("why", ""), {"file_name": name, "origin": "PDF already saved in this project",
                 "sha256": hashlib.sha256(content).hexdigest()}, document["id"], content, rerun=False)
        except Exception as exc:
            st.error(f"Could not update {item.get('title') or 'a paper'}: {type(exc).__name__}: {exc}")
    if skipped:
        st.warning("No saved PDF, so use Analyse full paper on each of these: " + "; ".join(skipped))
    st.caption("Updated analyses are drafts. Earlier ones stay in Review history.")


def analyse_button(st, store, pid, item, *, draft_scope, uploader, allowed):
    key = item["id"]
    field = "why_" + key
    binding = draft_autosave.restore(store, draft_scope, pid, "manuscript", {field: f"why:{key}"}, name=f"analysis-{key}")
    why = st.text_input("What do you want to find out? (optional)", key=field)
    draft_autosave.indicator(store, draft_scope, binding, [field])
    project = store.get_project(pid)
    need = "need_pdf_" + key
    if st.button("Analyse full paper", key="analyse_" + key, type="primary") and allowed():
        try:
            document = fpa.saved_document(project, item)
            origin = "PDF already saved in this project"
            if document is None:
                origin = "free copy found by the app"
                from ..pdf_collect import collect_pdf
                with st.spinner("Looking for a free copy…"):
                    if collect_pdf(store, pid, item)["status"] == "saved":
                        document = fpa.saved_document(store.get_project(pid), item)
            if document is None:
                st.session_state[need] = True
            else:
                name, content = store.read_document_bytes(pid, document["id"])
                _run(st, store, pid, item, fpa.extract_bytes(content, store.root.parent / "extraction_cache"), why,
                     {"file_name": name, "sha256": hashlib.sha256(content).hexdigest(), "origin": origin}, document["id"], content)
        except Exception as exc:
            log(store, pid, item, kind="Full paper analysis", why=why, status="failed",
                 summary=f"{type(exc).__name__}: {exc}")
            st.error(f"Could not analyse: {exc}")
    if not st.session_state.get(need):
        return
    st.info("No free copy could be downloaded (it may be paywalled). Upload a PDF you are allowed to use.")
    upload = uploader("Upload this paper's PDF", type=["pdf"], key="upload_" + key)
    if upload is None:
        return
    try:
        extraction = fpa.extract_bytes(upload.getvalue(), store.root.parent / "extraction_cache")
    except Exception as exc:
        st.error(f"Could not read that PDF: {exc}")
        return
    matches = fpa.title_matches(extraction, item.get("title", ""))
    if not matches:
        st.warning("The first pages do not show this paper's title.")
    confirmed = matches or st.checkbox("This is the right paper", key="confirm_" + key)
    if st.button("Analyse this PDF", key="run_upload_" + key, disabled=not confirmed) and allowed():
        saved = store.save_document(pid, upload.name, upload.getvalue(), extraction)
        store.update_saved_item(pid, key, {"full_text_artifact_id": saved["id"]})
        st.session_state.pop(need, None)
        _run(st, store, pid, item, extraction, why,
             {"file_name": upload.name, "sha256": hashlib.sha256(upload.getvalue()).hexdigest(),
              "origin": "uploaded by you"}, saved["id"], upload.getvalue())


def latest_analysis(item):
    rows = [h for h in item.get("history") or []
            if h.get("kind") == "Full paper analysis" and h.get("status") != "failed" and h.get("result")]
    return max(rows, key=lambda h: (h.get("status") == "final", h.get("at", ""))) if rows else None


def paper_section(st, item, name, *, uploader) -> None:
    """The Dataset analysis, Methodology or Experiments tab: findings, fit, gaps, balance and checks."""
    title, fields = ps.SECTIONS[name]
    if name == "dataset":
        title = "Dataset analysis"
    # A final analysis made before these tabs existed must not hide a newer one that has them.
    entry = section_analysis_entry(item)
    if not entry:
        previous = latest_analysis(item)
        errors = (previous or {}).get("result", {}).get("sections_errors")
        if errors:
            st.warning("This part could not be read: " + "; ".join(errors))
        st.info(f"Use Analyse full paper{' again' if previous else ''} to fill in the {title} tab.")
        return
    result = entry["result"]
    rows = result["sections"].get(name, [])
    st.caption(("Saved as final" if entry["status"] == "final" else "Draft, not reviewed yet")
               + ". Each quote was found in the paper. The summaries are Claude's reading of it.")
    if result.get("sections_unread_pages"):
        st.warning(f"Pages not read for this tab: {result['sections_unread_pages']}")
    if result.get("sections_rejected"):
        st.caption(f"{result['sections_rejected']} finding(s) across these three tabs were left out because "
                   "they could not be matched to the paper's text.")
    pages = sorted({r["page"] for r in rows if r["page"] is not None})
    applies = len(fields) - len(sa.strengths_and_gaps(name, rows, result)["not_applicable"])
    covered = [f for f in fields if any(r["field"] == f for r in rows)]
    st.caption(f"Found {len(covered)} of {applies} items that apply."
               + (f" Discussed on page(s) {', '.join(map(str, pages))}." if pages else ""))
    _fit(st, rows, fields)
    _strengths_and_gaps(st, name, rows, fields, result)
    _balance(st, name, result)
    if name == "dataset":
        _data_file_skew(st, item, uploader)
    _authenticity(st, item, name, result)
    if rows:
        st.markdown("#### Findings")
    for field, label in fields.items():
        if field not in covered:
            continue
        st.markdown(f"**{label}**")
        for row in (r for r in rows if r["field"] == field):
            st.text(row["summary"])
            st.text(f"Page {row['page']}: “{row['quote']}”")
            with st.popover("Show where it sits"):
                st.caption(f"Page {row['page']}, with the text either side of the quote")
                st.text(f"…{row['before']}»» {row['quote']} «« {row['after']}…")
    _coverage(st, item, name, result)
    _summary(st, name, rows, fields, result)


def _fit(st, rows, fields) -> None:
    """Each finding under the paper's own section heading."""
    if not rows:
        return
    st.markdown("#### Where it fits")
    if not any("section" in r for r in rows):
        st.caption("This analysis is older. Use Analyse full paper again to place the findings.")
        return
    st.dataframe([{"Section of the paper": r.get("section") or "Heading not detected", "Page": r["page"],
                   "Item": fields[r["field"]], "What it is used for": r.get("used_for") or "Not stated"}
                  for r in sorted(rows, key=lambda r: r["page"] or 0)], hide_index=True)


def _strengths_and_gaps(st, name, rows, fields, result) -> None:
    report = sa.strengths_and_gaps(name, rows, result)
    if not report["judged"]:
        st.caption("This analysis is older and has no judged strengths or weaknesses. "
                   "Use Analyse full paper again to add them.")
    else:
        strong, weak = st.columns(2)
        for column, title, key in ((strong, "Strengths", "strengths"), (weak, "Weaknesses", "weaknesses")):
            column.markdown(f"#### {title}")
            for note in report[key]:
                column.markdown(f"**{fields[note['field']]}**")
                column.text(f"{note['reason']}\nPage {note['page']}: “{note['quote']}”")
            if not report[key]:
                column.caption("None identified.")
        st.caption("Strengths and weaknesses are Claude's judgement. Each quote was found in the paper.")
    st.markdown("#### Gaps")
    for field, why in report["gaps"]:
        st.markdown(f"- **{fields[field]}** not found. It is needed so that {why}.")
    if not report["gaps"]:
        st.caption("Nothing that applies is missing.")
    if report["gaps"]:
        st.caption(("Every page was read. " if report["complete_read"] else "Some pages were not read. ")
                   + "Check the paper before concluding it leaves these out.")
    if report["not_applicable"]:
        st.markdown("#### Not applicable to this paper")
        for field, why in report["not_applicable"]:
            st.text(f"{fields[field]}: {why}")


def _summary(st, name, rows, fields, result) -> None:
    """The bottom line of the tab: a synopsis and one table row per item."""
    st.markdown("#### In short")
    table = sa.summary_table(name, fields, rows, result)
    st.text(sa.synopsis(table, not result.get("sections_unread_pages")))
    st.dataframe(table, hide_index=True)


def _balance(st, name, result) -> None:
    if name == "methodology":
        return
    st.markdown("#### Data skew" if name == "dataset" else "#### Balance between groups")
    counts = sa.sample_counts(result, name)
    if not counts:
        st.caption("Cannot be assessed: no group counts were found with a quote that prints all of them. "
                   "This does not mean the data are balanced.")
    for row in counts:
        ratio = "one group is empty" if row["imbalance_ratio"] is None else f"largest is {row['imbalance_ratio']}× the smallest"
        st.markdown(f"**{row['group_by']}** · page {row['page']} · {row['level']} imbalance ({ratio})")
        st.dataframe([{"Group": g["label"], "Count": g["count"], "Share %": g["share_percent"]}
                      for g in row["groups"]], hide_index=True)
        st.text(f"“{row['quote']}”")


def _data_file_skew(st, item, uploader) -> None:
    """Skew measured from the data itself, for papers that print no group counts."""
    if not st.toggle("Measure skew from the data file", key="data_skew_" + item["id"]):
        return
    upload = uploader("The paper's data file", type=["csv", "tsv", "json", "jsonl", "xlsx", "parquet"],
                              key="data_file_" + item["id"])
    st.caption("Read for this view only and not saved. The app cannot tell whether it is the file the paper used.")
    if upload is None:
        return
    try:
        table = process_upload_table(upload.getvalue(), upload.name)
    except DatasetUploadError as exc:
        st.error(str(exc))
        return
    st.caption(f"{len(table['rows']):,} rows read" + (" (the file was cut off at the limit)."
               if table["profile"]["truncated"] else "."))
    st.dataframe(profile_skew(table["columns"], table["rows"]), hide_index=True)


def _authenticity(st, item, name, result) -> None:
    st.markdown("#### Authenticity report")
    marks = {"ok": "✅ OK", "concern": "⚠️ Concern", "unknown": "➖ Not established"}
    st.dataframe([{"Check": c["check"], "Result": marks[c["status"]], "Detail": c["detail"]}
                  for c in sa.authenticity(name, result, item.get("paper_check"))], hide_index=True)
    links = (result.get("section_context") or {}).get("identifiers") or []
    if name != "methodology" and links:
        for link in links:
            st.text(f"Page {link['page']}: {link['value']}")
        web = [x["value"] for x in links if "/" in x["value"]][:10]
        if web and st.button("Check that these links open", key=f"links_{name}_{item['id']}"):
            for value in web:
                url = value if value.startswith("http") else (
                    "https://doi.org/" + value if value.startswith("10.") else "https://" + value)
                st.text(f"{value}: {link_validation.request_status(url, timeout=8, retries=0)['status']}")
    st.caption("These checks show traceability and consistency. They cannot show that data are genuine "
               "or that results were not selected.")


def _coverage(st, item, name, result) -> None:
    """Sentences about this topic anywhere in the paper that no finding quotes."""
    mentions = ((result.get("section_context") or {}).get("mentions") or {}).get(name)
    if not mentions or not mentions["total"]:
        return
    left = mentions["uncovered"]
    st.markdown("#### Coverage check")
    st.caption(f"The whole text was searched sentence by sentence: {mentions['total']} mention this topic, "
               f"{mentions['total'] - len(left)} are quoted above, {len(left)} are not.")
    if left and st.toggle(f"Show the {len(left)} not quoted", key=f"uncovered_{name}_{item['id']}"):
        for row in left:
            st.caption(f"Page {row['page']} · {row['section'] or 'heading not detected'}")
            st.text(row["text"])


def _checks(st, row):
    if row.get("check"):
        st.caption("Check by eye: " + ", ".join(row["check"]))


def figure_readings(st, store, pid, result):
    """Each figure's picture beside what Claude read from it."""
    content = None
    if result.get("figures"):
        st.markdown("#### Figures")
        st.caption("Claude's reading of each picture. Unlike the quotes above, nothing here is verified against the text.")
        try:
            _, content = store.read_document_bytes(pid, result.get("document_id"))
        except Exception:
            st.caption("The PDF is no longer stored, so the pictures cannot be shown.")
    for figure in result.get("figures", []):
        shown, read = st.columns(2)
        if content:
            shown.image(fr.picture(content, figure["page"], figure["region"]))
        read.markdown(f"**Figure {figure['label']}** · page {figure['page']}")
        read.write(figure["shows"])
        for label, key in (("Axes", "axes"), ("Printed on the figure", "printed_values"),
                           ("Approximate, estimated from the shapes", "estimated_values"), ("Unclear", "unclear")):
            if figure[key]:
                read.caption(f"{label}: " + "; ".join(figure[key]))
        if figure["authors_say"]:
            read.caption("The authors say: " + figure["authors_say"])
    if result.get("figures_not_read") or result.get("figure_errors"):
        st.warning("Some figures were not read: "
                   + (", ".join(result.get("figures_not_read") or []) or "; ".join(result.get("figure_errors") or [])))


def evidence_claims(st, item, store=None, pid=None) -> bool:
    entry = latest_analysis(item)
    if not entry:
        return False
    st.caption(("Saved as final" if entry["status"] == "final" else "Draft, not reviewed yet")
               + ". Each quote was found in the paper; the interpretation still needs your judgement.")
    for claim in entry["result"].get("claims", []):
        st.markdown("**" + claim["statement"] + "**")
        st.text(f"Page {claim['page']}: “{claim['quote']}”")
        _checks(st, claim)
    if not entry["result"].get("claims"):
        st.caption("No evidence claims were found.")
    if entry["result"].get("unread_pages"):
        st.warning(f"Pages not fully read: {entry['result']['unread_pages']}")
    if store is not None:
        figure_readings(st, store, pid, entry["result"])
    return True


def causal_claims(st, item) -> bool:
    entry = latest_analysis(item)
    if not entry:
        return False
    st.caption("Saved as final" if entry["status"] == "final" else "Draft, not reviewed yet")
    for row in entry["result"].get("causal", []):
        st.markdown(f"**{row.get('cause', '?')} → {row.get('effect', '?')}** ({row.get('relationship_type', 'unclassified')})")
        st.text(f"Page {row.get('page')}: “{row.get('exact_quote', '')}”")
        st.caption("Second check: " + str(row.get("gatekeeper_status", "not run")))
        _checks(st, row)
    if not entry["result"].get("causal"):
        st.caption("No causal claims were found.")
    return True


def causal_graph_view(st, item) -> None:
    """The same causal claims drawn as a graph, with a path search between two entities."""
    entry = latest_analysis(item)
    rows = (entry or {}).get("result", {}).get("causal", [])
    key = str(item["id"])
    if not rows or not st.toggle("Show as graph", key="graph_" + key):
        return
    graph = build_causal_graph(rows, paper_id=str(item.get("doi") or item["id"]),
                               source_sha256=(entry.get("provenance") or {}).get("sha256"))
    labels = {n["id"]: n["label"] for n in graph["nodes"]}
    if not graph["edges"]:
        st.info(f"No claim passed the second check, so there is nothing to draw ({len(graph['rejected_claims'])} left out).")
        return
    quoted = lambda text: '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'
    st.graphviz_chart("digraph { rankdir=LR; node [shape=box]; " + " ".join(
        f"{quoted(labels[e['source']])} -> {quoted(labels[e['target']])} [label={quoted(e['relationship_type'])}"
        + ("" if e["edge_class"] == "causal" else ", style=dashed") + "];" for e in graph["edges"]) + " }")
    st.caption("Solid lines are causal claims, dashed lines are not. These are readings of the paper, not proof of causality. "
               f"{len(graph['rejected_claims'])} claim(s) left out.")
    st.dataframe([{"Cause": labels[e["source"]], "Relationship": e["relationship_type"], "Effect": labels[e["target"]],
                   "Page": e["page"], "Exact quote": e["exact_quote"]} for e in graph["edges"]], hide_index=True)
    start_col, end_col = st.columns(2)
    start = start_col.text_input("Path from", key="graph_start_" + key)
    end = end_col.text_input("Path to", key="graph_end_" + key)
    if start.strip() and end.strip():
        paths = find_causal_paths(graph, start, end, max_hops=8)
        st.write(f"Evidence paths found: {len(paths)}")
        for path in paths:
            for edge in path["edges"]:
                st.text(f"Page {edge.get('page')}: “{edge['exact_quote']}”")


def history(st, store, pid, item, linked_artifacts):
    rows = sorted(item.get("history") or [], key=lambda h: h.get("at", ""), reverse=True)
    for row in rows:
        analysis = row.get("kind") in ("Full paper analysis", "NeuroSync")
        status = f" · {row.get('status', '').title()}" if analysis else ""
        st.markdown(f"**{row.get('at', '')[:16].replace('T', ' ')} UTC · {row.get('kind')}{status}**")
        if row.get("tabs"):
            st.caption("From: " + ", ".join(row["tabs"]))
        if row.get("why"):
            st.caption("Why: " + row["why"])
        st.text(row.get("summary", ""))
        if row.get("seal"):
            st.caption(f"Saved as final on {row['seal']['sealed_at'][:10]}")
        if row.get("receipt"):
            st.download_button("Download receipt", json.dumps(records.receipt_file(row), ensure_ascii=False, indent=2),
                               file_name=f"receipt-{row['id']}.json", mime="application/json",
                               key="receipt_" + row["id"])
        elif row.get("kind") == "Full paper analysis" and row.get("status") != "failed":
            st.caption("No receipt: what was used was not recorded for this run.")
        if row.get("status") == "final":
            continue
        save, discard = st.columns(2)
        if row.get("status") == "draft" and row.get("result") and save.button("Save as final", key="final_" + row["id"]):
            finalise(store, pid, item, row)
            st.rerun()
        if discard.button("Discard", key="discard_" + row["id"]):
            store.discard_history(pid, item["id"], row["id"])
            st.rerun()
    for artifact in sorted(linked_artifacts, key=lambda x: str(x.get("created_at", "")), reverse=True):
        st.caption(f"{artifact.get('created_at', 'Date unavailable')} · {artifact.get('type', 'analysis')} · {artifact.get('title', 'Untitled')}")
    if not rows and not linked_artifacts:
        st.caption("Nothing has been run on this paper yet.")


def all_receipts(st, items) -> None:
    """One file with every receipt in the project."""
    rows = [{"paper": item.get("title"), **records.receipt_file(entry)}
            for item in items for entry in item.get("history") or [] if entry.get("receipt")]
    if rows:
        st.download_button(f"Download all receipts ({len(rows)})", json.dumps(rows, ensure_ascii=False, indent=2),
                           file_name="all-receipts.json", mime="application/json", key="all_receipts")


def finalise(store, pid, item, row):
    """Mark a draft final and publish it as project artifacts for the other tools."""
    refs = [str(item[k]) for k in ("doi", "url", "title") if item.get(k)]
    result = row.get("result") or {}
    title = str(item.get("title") or "Untitled")[:120]
    if result.get("claims") or result.get("figures") or any((result.get("sections") or {}).values()):
        store.add_artifact(pid, "scientific_extraction", title,
                           {"history_id": row["id"], "claims": result.get("claims", []), "study": result.get("study", {}),
                            "figures": result.get("figures", []),
                            **{k: result[k] for k in ("sections", "breakdowns", "section_context", "assessments",
                                                     "not_applicable") if k in result}}, refs)
    if result.get("causal"):
        store.add_artifact(pid, "causal_evidence_extraction", title,
                           {"history_id": row["id"], "causal_propositions": result["causal"]}, refs)
    sealed = {"seal": records.seal(row)} if row.get("receipt") else {}
    store.record_history(pid, item["id"], {**row, "status": "final", **sealed})
