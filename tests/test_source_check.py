"""Source check flags draft sentences that differ from their cited source."""
import pytest
from streamlit.testing.v1 import AppTest

from sycophancy_search import deliverables as dv
from sycophancy_search import source_check as sc
from sycophancy_search.workspace_store import WorkspaceStore
from test_paper_record_tabs import APP

SOURCE = "Accuracy was 62 percent in the test set. The filter did not detect the hidden messages."
PAPER = {"id": "a", "title": "A Study", "authors": "Lee", "year": 2020, "abstract": "An abstract."}
PDF = {"type": "source_document", "payload": {"file_name": "a.pdf", "pages": [
    {"page": 2, "text": "A Study of hidden messages today. " + SOURCE}]}}
PAPER_PDF = {**PAPER, "title": "A Study of hidden messages today"}
TAG = dv.paper_tag(PAPER)


def one(sentence, **kwargs):
    [result] = sc.check_draft(f"{sentence} {TAG}", [PAPER_PDF], {"artifacts": [PDF]}, **kwargs)
    return result


@pytest.mark.parametrize("sentence,status", [
    ("Accuracy was 62 percent in the test set.", sc.CLEAR),
    ("Accuracy was 82 percent in the test set.", sc.MISMATCH),
    ("The filter did detect the hidden messages.", sc.MISMATCH),
    ('The filter "detected every hidden message" in the test set.', sc.MISMATCH),
])
def test_sentence_is_compared_with_the_cited_page(sentence, status):
    result = one(sentence)
    assert result["status"] == status
    if status == sc.CLEAR:
        assert result["page"] == 2 and result["document"] == "a.pdf"


def test_spoken_numbers_are_checked_in_narration():
    assert one("Accuracy was sixty two percent in the test set.", spoken=True)["status"] == sc.CLEAR
    assert one("Accuracy was eighty two percent in the test set.", spoken=True)["status"] == sc.MISMATCH


def test_missing_and_unknown_citations_are_never_passed():
    results = sc.check_draft("The method works very well. It is quite fast too [Nobody 1999].", [PAPER], {})
    assert [r["status"] for r in results] == [sc.NO_SOURCE, sc.UNCHECKED]


def test_abstract_only_disagreement_is_for_review():
    paper = {**PAPER, "abstract": SOURCE}
    [result] = sc.check_draft(f"Accuracy was 82 percent in the test set. {TAG}", [paper], {})
    assert result["status"] == sc.REVIEW and "Only the abstract was available." in result["reasons"]


def test_flags_show_in_plan_and_write_only_when_switched_on(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    store = WorkspaceStore()
    pid = store.create_project("p")["id"]
    store.save_item(pid, {**PAPER, "abstract": SOURCE})
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["page"] = "Write"
    at.session_state["active_project"] = pid
    at.run()
    at.text_area[0].input(f"Accuracy was 82 percent in the test set. {TAG}").run()

    def shown():
        return " ".join(m.value for m in at.markdown)

    assert "Source check:" not in shown()
    at.toggle(key=f"write_source_check_{pid}").set_value(True).run()
    assert not at.exception
    assert "1 of 1 sentences to look at" in shown()
    assert any("1 sentences to check" in w.value for w in at.warning)


def test_a_quote_may_change_its_capital_letter():
    assert one('The test set shows "accuracy was 62 percent" for this filter.')["reasons"].count(
        "The quoted words are not in the source.") == 0
