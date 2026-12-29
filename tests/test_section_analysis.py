"""Dataset analysis, its methodology and experiment counterparts, and the comparison."""
import importlib.util
from pathlib import Path

from test_paper_record_tabs import saved_page

from sycophancy_search import paper_sections as ps, section_analysis as sa
from sycophancy_search.ui_panels import saved_paper_panel as spp

TEXT = ("1 Introduction\nWe study noise in images.\n3.1 Datasets\n"
        "We use ImageNet with 900 cat and 100 dog images, 1,000 in total.\n"
        "The test set was annotated by two people. Code is available at https://github.com/a/b.\n"
        "References\nSomeone, a dataset paper, https://zenodo.org/record/1.\n")
QUOTE = "We use ImageNet with 900 cat and 100 dog images, 1,000 in total."


class Fake:
    def __init__(self, groups=(("cat", 900), ("dog", 100)), total=1000):
        self.groups, self.total = groups, total

    def complete_json(self, system, payload):
        eid = payload["pages"][0]["evidence_id"]
        return {"items": [{"section": "dataset", "field": "name", "summary": "ImageNet", "used_for": "training",
                           "evidence_id": eid, "quote": QUOTE}],
                "breakdowns": [{"section": "dataset", "group_by": "class", "total": self.total, "evidence_id": eid,
                                "quote": QUOTE, "groups": [{"label": a, "count": b} for a, b in self.groups]}]}


def read(**kw):
    return ps.read_sections(Fake(**kw), {"pages": [{"page": 2, "text": TEXT}]}, "p")


def test_findings_are_placed_under_their_heading_and_every_other_mention_is_listed():
    result = read()
    [row] = result["sections"]["dataset"]
    assert row["section"] == "3.1 Datasets" and row["used_for"] == "training"
    mentions = result["section_context"]["mentions"]["dataset"]
    assert [m["text"] for m in mentions["uncovered"]] == ["The test set was annotated by two people."]
    assert mentions["total"] == 2
    assert [x["value"] for x in result["section_context"]["identifiers"]] == ["https://github.com/a/b"]


def test_shares_come_from_code_and_unprinted_counts_are_refused():
    [row] = read()["breakdowns"]
    assert [g["share_percent"] for g in row["groups"]] == [90.0, 10.0]
    assert (row["imbalance_ratio"], row["level"], row["sum"], row["stated_total"]) == (9.0, "moderate", 1000, 1000)
    invented = read(groups=(("cat", 900), ("dog", 10)))  # "10" is only part of the printed 100
    assert invented["breakdowns"] == [] and invented["sections_rejected"] == 1


def test_counts_that_disagree_with_the_printed_total_are_a_concern():
    result = read(groups=(("cat", 900), ("in total", 1000)))
    checks = {c["check"]: c["status"] for c in sa.authenticity("dataset", result, {"status": "retracted"})}
    assert checks["Counts add up"] == checks["Publisher record"] == "concern"
    assert checks["Availability and licence stated"] == "unknown"


def paper(title, fields, quote="We use ImageNet.", check="verified"):
    rows = [{"field": f, "summary": "", "quote": quote, "page": 1} for f in fields]
    return {"title": title, "result": {"sections": {"dataset": rows}}, "paper_check": {"status": check}}


def test_a_winner_needs_to_lead_without_trailing_anywhere():
    full, thin = paper("A", ["name", "size"]), paper("B", ["name"])
    assert sa.compare("dataset", [full, thin])["preferred"] == "A"
    flawed = paper("A", ["name", "size"], check="retracted")
    mixed = sa.compare("dataset", [flawed, thin])
    assert mixed["preferred"] is None and mixed["leads"]["fewer concerns"] == ["B"]
    assert sa.compare("dataset", [thin, paper("C", ["name"])])["preferred"] is None
    assert sa.common_ground([full, thin]) == [{"kind": "Datasets", "name": "ImageNet", "papers": ["A", "B"]}]


def test_reasons_without_a_real_finding_are_dropped():
    class Judge:
        def complete_json(self, system, payload):
            return {"recommended": "P2", "reasons": [{"text": "invented", "finding_ids": ["P9-1"]},
                                                     {"text": "uses it", "finding_ids": ["P2-1"]}]}

    class Unsupported:
        def complete_json(self, system, payload):
            return {"recommended": "P1", "reasons": []}
    papers = [paper("A", ["name"]), paper("B", ["name"])]
    view = sa.recommend(Judge(), papers, "images")
    assert view["recommended"] == "B" and [r["text"] for r in view["reasons"]] == ["uses it"]
    assert sa.recommend(Unsupported(), papers, "images")["recommended"] is None


def test_the_tab_and_the_comparison_render(monkeypatch, tmp_path):
    at, store, pid = saved_page(monkeypatch, tmp_path)
    store.save_item(pid, {"title": "Second Study", "abstract": "y"})
    for saved in store.get_project(pid)["saved_items"]:
        store.record_history(pid, saved["id"], {"kind": "Full paper analysis", "status": "final", "result": read()})
    at.run()
    assert not at.exception
    at.toggle(key="data_skew_" + store.get_project(pid)["saved_items"][0]["id"]).set_value(True).run()
    assert not at.exception and any("not saved" in c.value for c in at.caption)
    headings = [m.value for m in at.markdown]
    for wanted in ("#### Where it fits", "#### Strengths", "#### Weaknesses", "#### Gaps", "#### Data skew",
                   "#### Authenticity report", "#### Coverage check", "#### In short"):
        assert wanted in headings, wanted
    at.toggle(key="show_compare_studies").set_value(True).run()
    at.toggle(key="show_section_compare").set_value(True).run()
    at.text_input(key="section_compare_question_" + pid).input("ImageNet noise").run()
    assert not at.exception
    assert "#### Common ground" in [m.value for m in at.markdown]
    assert any("No single paper is ahead" in i.value for i in at.info)


def test_a_heading_number_on_its_own_line_is_read_and_a_numbered_sentence_is_not():
    text = "3\nModel Architecture\nWe use attention.\n2 participants were later removed from\n"
    assert [h["title"] for h in sa.headings([{"page": 1, "text": text}])] == ["3 Model Architecture"]


def test_a_link_broken_over_two_lines_is_rejoined_and_a_bare_site_is_ignored():
    text = "Code is available at https://github.com/\ntensorflow/tensor2tensor. Data: https://kaggle.com/"
    assert [x["value"] for x in sa.identifiers([{"page": 1, "text": text}], [])] == [
        "https://github.com/tensorflow/tensor2tensor"]


def pages(*texts):
    return [{"page": n, "text": text} for n, text in enumerate(texts, 1)]


def test_table_rows_and_chart_labels_are_not_headings():
    found = sa.headings(pages("1 Introduction\n71.0 OpenAI GPT\n2 Method\n0 ImageNet\n6.01 PPO\n",
                              "data\n2.1 Training Data\n6 Likert Score\n3 Results\n0.43 Wikipedia\n"))
    assert [h["title"] for h in found] == ["1 Introduction", "2 Method", "2.1 Training Data", "3 Results"]


def test_an_appendix_after_the_references_is_still_searched():
    years = "Author 2019. Author 2020. Author 2021. Author 2018. Author 2017."
    paper = pages("Abstract\n", "References\n" + years, years,
                  "A Extra details\nThe corpus was cleaned by hand before use.")
    outline = sa.headings(paper)
    assert outline[-1] == {"title": "After the references", "page": 4, "start": 0}
    assert sa.uncovered_mentions(paper, outline, {})["dataset"]["total"] == 1


def test_bookmarks_are_used_when_the_pdf_has_them():
    paper = pages("Abstract\n3 Our Approach\nText.", "Data we used\nMore.\nLimits\n")
    marks = [("Our Approach", 1), ("Data we used", 2), ("Limits", 2)]
    assert [h["title"] for h in sa.headings(paper, marks)] == ["Abstract", "3 Our Approach", "Data we used", "Limits"]


def test_one_click_updates_an_old_analysis_even_when_it_was_saved_as_final(monkeypatch, tmp_path):
    at, store, pid = saved_page(monkeypatch, tmp_path)
    [saved] = store.get_project(pid)["saved_items"]
    old = {name: [] for name in ps.SECTIONS}
    store.record_history(pid, saved["id"], {"kind": "Full paper analysis", "status": "final",
                                           "result": {"claims": [], "sections": old}})
    item = store.get_project(pid)["saved_items"][0]
    assert spp.outdated([item]) == [item]
    store.record_history(pid, saved["id"], {"kind": "Full paper analysis", "status": "draft", "result": read()})
    item = store.get_project(pid)["saved_items"][0]
    assert spp.outdated([item]) == [] and "section_context" in spp.section_analysis_entry(item)["result"]


def test_the_update_button_appears_and_names_papers_without_a_pdf(monkeypatch, tmp_path):
    at, store, pid = saved_page(monkeypatch, tmp_path)
    [saved] = store.get_project(pid)["saved_items"]
    store.record_history(pid, saved["id"], {"kind": "Full paper analysis", "status": "final",
                                           "result": {"claims": []}})
    at.run()
    at.button(key="update_outdated").click().run()
    assert not at.exception and any("No saved PDF" in w.value and "A Study" in w.value for w in at.warning)


def test_the_live_check_report_lists_quotes_counts_and_what_was_missed():
    spec = importlib.util.spec_from_file_location(
        "check_paper_analysis", Path(__file__).resolve().parents[1] / "scripts" / "check_paper_analysis.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    text = script.report(read())
    assert "p2 3.1 Datasets" in text and "cat=900, dog=100" in text and "Mentions not quoted: 1 of 2" in text


# The shape of a real report that went wrong: six demo images, file sizes read as class counts.
IMAGES = ("Table 3 lists six representative images. Size in Kbytes: Peppers 768 Baboon 768 Diamond 65. "
          "No model is trained.")


class Images:
    def complete_json(self, system, payload):
        eid = payload["pages"][0]["evidence_id"]
        at = {"section": "dataset", "evidence_id": eid, "quote": "Table 3 lists six representative images."}
        return {"items": [{**at, "field": "name", "summary": "Six example images"},
                          {**at, "field": "size", "summary": "Six images"}],
                "breakdowns": [{**at, "quote": IMAGES, "group_by": "image (size in Kbytes as printed)",
                                "groups": [{"label": "Peppers", "count": 768}, {"label": "Diamond", "count": 65}]}],
                "assessments": [{**at, "field": "size", "verdict": "weakness",
                                 "reason": "Six hand-picked images; nothing general follows."},
                                {**at, "field": "name", "verdict": "strength", "reason": "no quote", "quote": "absent"}],
                "not_applicable": [{"section": "dataset", "field": "split", "why": "No model is trained."},
                                   {"section": "dataset", "field": "name", "why": "found, so it applies"}]}


def test_measurements_are_not_skew_and_reporting_something_is_not_a_strength():
    result = ps.read_sections(Images(), {"pages": [{"page": 17, "text": IMAGES}]}, "p")
    assert result["breakdowns"] == []
    rows = result["sections"]["dataset"]
    report = sa.strengths_and_gaps("dataset", rows, result)
    assert report["strengths"] == [] and [w["field"] for w in report["weaknesses"]] == ["size"]
    assert [f for f, _ in report["not_applicable"]] == ["split"]
    assert not {"split", "name", "size"} & {f for f, _ in report["gaps"]}
    fields = ps.SECTIONS["dataset"][1]
    table = sa.summary_table("dataset", fields, rows, result)
    status = {row["Item"]: row["Status"] for row in table}
    assert (status["Size"], status["Datasets used"], status["How it was split"]) \
        == ("⚠️ Weak", "Reported", "Not applicable")
    assert sa.synopsis(table, True).startswith("The paper reports 2 of the 7 items that apply to it. Weak: Size.")


def test_bad_counts_saved_by_an_older_analysis_are_not_shown():
    saved = {"breakdowns": [{"section": "dataset", "group_by": "image (LSB embedding capacity as printed)"},
                            {"section": "dataset", "group_by": "sample size by arm"},
                            {"section": "dataset", "group_by": "class"}]}
    assert [b["group_by"] for b in sa.sample_counts(saved, "dataset")] == ["sample size by arm", "class"]
    old = sa.strengths_and_gaps("dataset", [{"field": "size"}], {})
    assert not old["judged"] and old["strengths"] == []
