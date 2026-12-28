"""Compare where papers' data, methods and experiments fit, inside Compare studies."""
from __future__ import annotations

import json

from .. import full_paper_analysis as fpa, paper_sections as ps, section_analysis as sa
from .saved_paper_panel import latest_analysis

TITLES = {"dataset": "Datasets", "methodology": "Methodology", "experiments": "Experiments"}


def analysed(items):
    """Saved papers that have section findings, newest analysis of each."""
    out = []
    for item in items:
        entry = latest_analysis({"history": [h for h in item.get("history") or []
                                             if "sections" in (h.get("result") or {})]})
        if entry:
            out.append({"id": item["id"], "title": item.get("title") or "Untitled paper",
                        "result": entry["result"], "paper_check": item.get("paper_check")})
    return out


def render(st, project, *, allowed) -> None:
    if not st.toggle("Compare datasets, methods and experiments", key="show_section_compare"):
        return
    papers = analysed((project or {}).get("saved_items") or [])
    if len(papers) < 2:
        st.info("Use Analyse full paper on at least two saved papers in this project first.")
        return
    labels = {f"{p['title']} · {p['id'][-6:]}": p for p in papers}
    picked = st.multiselect("Papers", list(labels), default=list(labels)[:4], max_selections=6,
                            key="section_compare_papers_" + project["id"])
    chosen = [labels[x] for x in picked]
    if len(chosen) < 2:
        st.caption("Pick at least two papers.")
        return
    question = st.text_input("What is your research about?", key="section_compare_question_" + project["id"])
    st.caption("Built from a read of every page of each paper, not from retrieved passages.")

    st.markdown("#### Common ground")
    shared = sa.common_ground(chosen)
    if shared:
        st.dataframe([{"Kind": r["kind"], "Name": r["name"], "In": "; ".join(r["papers"])} for r in shared],
                     hide_index=True)
    else:
        st.caption("No dataset, metric, baseline or component name is quoted by two of these papers.")

    reports = {}
    for name, title in TITLES.items():
        report = reports[name] = sa.compare(name, chosen, question)
        st.markdown(f"#### {title}")
        st.dataframe([{"Paper": r["title"], "Sits in": "; ".join(r["fits_in"]) or "—",
                       "Reported": f"{r['reported']} of {r['out_of']}", "Concerns": r["concerns"],
                       **({"Imbalance": r["skew"]} if name != "methodology" else {}),
                       **({"Your words found": ", ".join(r["question_words"]) or "—"} if question.strip() else {})}
                      for r in report["rows"]], hide_index=True)
        if report["preferred"]:
            st.success(f"{report['preferred']} is ahead: at least as good on every measure and better on one.")
        else:
            ahead = "; ".join(f"{label}: {', '.join(titles)}" for label, titles in report["leads"].items() if titles)
            st.info("No single paper is ahead. " + (f"Leads by measure: {ahead}." if ahead else "They are level."))
        with st.expander(f"Where each paper's {title.lower()} findings sit"):
            st.dataframe([{"Paper": p["title"], "Section": r.get("section") or "Heading not detected",
                           "Item": ps.SECTIONS[name][1][r["field"]], "Page": r["page"], "Quote": r["quote"]}
                          for p in chosen for r in p["result"]["sections"].get(name, [])], hide_index=True)
    st.caption("Measures are counts of what each paper reports and of checks that raised a concern. "
               "They do not measure scientific quality. Imbalance is shown but not ranked.")

    saved_key = "section_compare_view_" + "_".join(sorted(p["id"] for p in chosen))
    if st.button("Ask Claude which fits my research", key="section_compare_ask",
                 disabled=not question.strip()) and allowed():
        try:
            with st.spinner("Comparing the quoted findings…"):
                st.session_state[saved_key] = {"question": question,
                                               **sa.recommend(fpa.model_client(), chosen, question)}
        except Exception as exc:
            st.error(f"Could not compare: {type(exc).__name__}: {exc}")
    view = st.session_state.get(saved_key)
    if view and view["question"] == question:
        st.markdown("#### Claude's view (not reviewed)")
        st.text(f"Better suited: {view['recommended']}" if view["recommended"]
                else "The findings do not settle which paper is better suited.")
        for reason in view["reasons"]:
            st.text(reason["text"])
            for e in reason["evidence"]:
                st.caption(f"{e['title']}, page {e['page']}")
                st.text(f"“{e['quote']}”")
        for caveat in view["caveats"]:
            st.caption(caveat)
    st.download_button("Download comparison", json.dumps(
        {"question": question, "common_ground": shared, "sections": reports, "claude_view": view},
        ensure_ascii=False, indent=2), file_name="section-comparison.json", mime="application/json",
        key="section_compare_download")
