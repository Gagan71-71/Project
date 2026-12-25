"""Year matching, the search gate, warnings, history and full-paper analysis."""
from unittest.mock import patch

from test_app_neurosync_search import page  # noqa: F401  (fixture)

from sycophancy_search import figure_reading as fr
from sycophancy_search import full_paper_analysis as fpa, paper_checks as pc
from sycophancy_search.integrity import compare_crossref_metadata
from sycophancy_search.link_validation import verify_live_candidate
from sycophancy_search.workspace_store import WorkspaceStore

MESSAGE = {"title": ["A Study"], "published": {"date-parts": [[2023, 12]]},
           "published-online": {"date-parts": [[2023, 12]]}, "published-print": {"date-parts": [[2024, 1]]}}


def audit(**over):
    return {"verified_identifier_types": ["doi"], "mismatched_identifier_types": [],
            "transient_identifier_types": [], "identifier_checks": {"doi": {"status": "verified"}},
            "doi_metadata": {"registered_title_match": True, "registered_year": 2024}, "link_check": {}, **over}


def test_online_and_print_years_both_match():
    for year in (2023, 2024):
        assert compare_crossref_metadata({"title": "A Study", "year": year}, MESSAGE)["year_match"] is True
    assert compare_crossref_metadata({"title": "A Study", "year": 2019}, MESSAGE)["year_match"] is False


def gate(result):
    with patch("sycophancy_search.integrity.audit_record", return_value=result):
        paper = {"title": "A Study", "doi": "10.1/x"}
        return verify_live_candidate(paper), paper


def test_outage_keeps_the_paper_as_not_checked():
    kept, paper = gate(audit(verified_identifier_types=[], transient_identifier_types=["doi"], doi_metadata=None))
    assert kept and paper["paper_check"]["status"] == "not_checked"


def test_wrong_identifier_is_dropped_with_a_reason():
    kept, paper = gate(audit(verified_identifier_types=[], mismatched_identifier_types=["doi"],
                             identifier_checks={"doi": {"status": "title_mismatch"}}, doi_metadata=None))
    assert kept is None and "different title" in paper["paper_check"]["dropped_reason"]


def test_retraction_is_kept_and_flagged_and_blank_year_is_filled():
    result = audit()
    result["doi_metadata"]["update_notices"] = [{"type": "retraction"}]
    kept, paper = gate(result)
    assert kept and pc.is_retracted(paper) and paper["year"] == 2024
    assert paper["paper_check"]["auto_fixes"][0]["new"] == 2024


def test_resolved_warning_stays_hidden_and_a_retraction_survives_recheck():
    item = {"doi": "10.1/x", "title": "A Study",
            "paper_check": {"status": "warning", "warnings": [{"id": "retracted", "text": "r"}]}}
    assert pc.open_warnings({**item, "resolved_warnings": {"retracted": "r"}}) == []
    changes = pc.recheck(item, audit_fn=lambda *a, **k: audit(), currency_fn=lambda *_: {"signals": []})
    assert changes["paper_check"]["warnings"][0]["id"] == "retracted"


def test_saved_paper_without_any_identifier_is_warned_about():
    assert pc.open_warnings({"title": "A Study"})[0]["id"] == "unverified"
    assert pc.open_warnings({"title": "A Study", "doi": "10.1/x"}) == []


def test_history_keeps_final_entries(tmp_path):
    store = WorkspaceStore(tmp_path)
    pid = store.create_project("p")["id"]
    item = store.save_item(pid, {"title": "A Study"})["saved_items"][0]
    draft = store.record_history(pid, item["id"], {"kind": "x", "summary": "s"})
    final = store.record_history(pid, item["id"], {"kind": "y", "status": "final"})
    store.discard_history(pid, item["id"], draft["id"])
    store.discard_history(pid, item["id"], final["id"])
    assert [h["kind"] for h in store.get_project(pid)["saved_items"][0]["history"]] == ["y"]


class Fake:
    model = "haiku"

    def complete_json(self, system, payload):
        if "Extract only information" in system:
            page = payload["pages"][0]
            return {"claims": [{"statement": "Noise lowers detection", "claim_type": "finding",
                                "evidence": [{"evidence_id": page["evidence_id"], "quote": "noise lowered detection"}]},
                               {"statement": "Invented", "evidence": [{"evidence_id": page["evidence_id"],
                                                                      "quote": "not in the paper"}]}],
                    "study": {}}
        return {"causal_propositions": []}


def test_full_analysis_keeps_only_quoted_claims_and_flags_ocr_pages():
    pages = [{"page": 1, "text": "Adding noise lowered detection in tests.", "method": "ocr"}]
    result = fpa.analyse(Fake(), {"pages": pages, "page_count": 1}, "paper")
    assert [c["statement"] for c in result["claims"]] == ["Noise lowers detection"]
    assert result["claims"][0]["check"] == ["scanned page (OCR)"]


def test_saved_paper_has_no_quality_tab_and_resolve_asks_which_year(page):  # noqa: F811
    app, _ = page
    store = WorkspaceStore()
    pid = store.create_project("p")["id"]
    item = store.save_item(pid, {"title": "A Study", "doi": "10.1/x", "year": 2023, "paper_check": {
        "status": "warning", "checked_at": "2099-01-01T00:00:00+00:00",
        "warnings": [{"id": "year", "text": "Years differ.", "field": "year", "suggestion": 2025}]}})["saved_items"][0]
    app.session_state["page"] = "Saved Papers"
    app.session_state["active_project"] = pid
    app.run()
    assert "Quality & integrity" not in [t.label for t in app.tabs]
    app.button(key=f"open_{item['id']}_year").click().run()
    app.button(key=f"apply_{item['id']}_year").click().run()
    assert not app.exception
    saved = store.get_project(pid)["saved_items"][0]
    assert saved["year"] == 2025 and pc.open_warnings(saved) == []


def _figure_pdf():
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 80), "Detection fell with noise, as Figure 1 shows.")
    page.draw_rect(pymupdf.Rect(150, 150, 350, 320), fill=(0, 0, 1))
    page.insert_text((150, 350), "Figure 1. Detection with and without noise.")
    return doc.tobytes()


class Seeing:
    def __init__(self, answer):
        self.answer, self.sent = answer, []

    def complete_json_with_images(self, system, payload, images):
        self.sent.append((payload, images))
        return self.answer


def test_figure_is_sent_with_caption_and_mention_and_estimates_stay_apart():
    client = Seeing({"shows": "Bars.", "printed_values": [], "estimated_values": ["noise about 40%"]})
    result = fr.read_figures(client, _figure_pdf())
    payload, images = client.sent[0]
    assert payload["caption"].startswith("Figure 1.") and "as Figure 1 shows" in payload["mentioned_in_text"]
    assert images[0].startswith(b"\x89PNG")
    figure = result["figures"][0]
    assert figure["estimated_values"] == ["noise about 40%"] and figure["printed_values"] == []
    assert figure["region"][3] - figure["region"][1] < 400  # the figure, not the whole page


def test_unreadable_figure_is_listed_not_hidden():
    result = fr.read_figures(Seeing({}), _figure_pdf())
    assert result["figures"] == [] and result["figures_not_read"] == ["1"] and result["figure_errors"]


def test_pictures_are_sent_on_stdin_without_extra_tools(tmp_path):
    import json
    from sycophancy_search import claude_code_client as cc
    env = {"PATH": "/usr/bin", "CLAUDE_CODE_OAUTH_TOKEN": "test-token", "PUBLIC_EGRESS_PROXY": "http://proxy.example:3128"}
    client = cc.ClaudeCodeClient(environ=env, binary="claude")
    seen = {}

    def run(command, **kwargs):
        seen.update(command=command, stdin=kwargs["input"])
        out = '{"type":"system"}\n{"type":"result","result":"{\\"shows\\":\\"ok\\"}"}\n'
        return cc.subprocess.CompletedProcess(command, 0, out, "")

    with patch.object(cc.subprocess, "run", run):
        assert client.complete_json_with_images("s", {}, [b"png"]) == {"shows": "ok"}
    assert "--input-format" in seen["command"] and "--disallowedTools" in seen["command"]
    assert json.loads(seen["stdin"])["message"]["content"][0]["type"] == "image"
