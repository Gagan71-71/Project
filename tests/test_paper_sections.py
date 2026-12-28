"""The Dataset, Methodology and Experiments tabs."""
from test_paper_record_tabs import saved_page

from sycophancy_search import paper_records as records, paper_sections as ps
from sycophancy_search.ui_panels import saved_paper_panel as spp
from sycophancy_search.workspace_store import WorkspaceStore

TEXT = "Intro. We trained on 1,200 images\nfrom the ImageNet set. Accuracy reached 91 percent."
EXTRACTION = {"pages": [{"page": 4, "text": TEXT}], "page_count": 1}


def item(section, field, quote, eid, summary="S"):
    return {"section": section, "field": field, "summary": summary, "evidence_id": eid, "quote": quote}


class Fake:
    model = "haiku"

    def complete_json(self, system, payload):
        eid = payload["pages"][0]["evidence_id"]
        good = item("dataset", "size", "1,200 images from the ImageNet set", eid, "1,200 ImageNet images")
        return {"items": [good, good,
                          item("experiments", "results", "Accuracy reached 91 percent", eid),
                          item("experiments", "results", "Accuracy reached 99 percent", eid),
                          item("dataset", "made_up", "Intro", eid),
                          item("methodology", "approach", "Intro", "no-such-page"), "junk"]}


def test_only_quoted_known_fields_are_kept_with_the_text_around_them():
    result = ps.read_sections(Fake(), EXTRACTION, "p")
    [size] = result["sections"]["dataset"]
    assert size["page"] == 4 and size["quote"] == "1,200 images\nfrom the ImageNet set"
    assert size["before"] + size["quote"] + size["after"] == TEXT
    assert [r["quote"] for r in result["sections"]["experiments"]] == ["Accuracy reached 91 percent"]
    assert result["sections"]["methodology"] == [] and result["sections_rejected"] == 4


def test_a_failed_read_names_its_pages():
    class Down:
        def complete_json(self, system, payload):
            raise TimeoutError("no reply")
    result = ps.read_sections(Down(), EXTRACTION, "p")
    assert result["sections_unread_pages"] == [4] and "no reply" in result["sections_errors"][0]


def test_seal_and_receipt_cover_the_sections_only_when_present():
    sections = ps.read_sections(Fake(), EXTRACTION, "p")["sections"]
    old, new = {"result": {"claims": []}}, {"result": {"claims": [], "sections": sections}}
    assert "sections" not in records.receipt_file(old)["findings"]
    assert records.receipt_file(new)["findings"]["sections"] == sections
    assert records.seal(old)["approved_sha256"] != records.seal(new)["approved_sha256"]


def test_tabs_show_findings_even_behind_an_older_final_analysis(monkeypatch, tmp_path):
    at, store, pid = saved_page(monkeypatch, tmp_path)
    assert [t.label for t in at.tabs][-9:-3] == ["Evidence & claims", "My focus", "Causal analysis", "Dataset analysis",
                                                 "Methodology", "Experiments"]
    assert any("fill in the Dataset analysis tab" in i.value for i in at.info)
    saved = store.get_project(pid)["saved_items"][0]
    store.record_history(pid, saved["id"], {"kind": "Full paper analysis", "status": "final", "result": {"claims": []}})
    store.record_history(pid, saved["id"], {"kind": "Full paper analysis", "status": "draft",
                                           "result": ps.read_sections(Fake(), EXTRACTION, "p")})
    at.run()
    assert not at.exception
    shown = [t.value for t in at.text]
    assert "1,200 ImageNet images" in shown and any(v.startswith("Page 4:") for v in shown)
    assert any("Found 1 of 8 items" in c.value for c in at.caption)


def test_finalising_publishes_the_sections(tmp_path):
    store = WorkspaceStore(tmp_path)
    pid = store.create_project("p")["id"]
    saved = store.save_item(pid, {"title": "A"})["saved_items"][0]
    sections = ps.read_sections(Fake(), EXTRACTION, "p")["sections"]
    row = store.record_history(pid, saved["id"], {"kind": "Full paper analysis", "result": {"sections": sections}})
    spp.finalise(store, pid, saved, row)
    [artifact] = [a for a in store.get_project(pid)["artifacts"] if a["type"] == "scientific_extraction"]
    assert artifact["payload"]["sections"] == sections
