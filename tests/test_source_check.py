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


class Judge:
    def __init__(self, verdict, quote="Accuracy was 62 percent in the test set."):
        self.reply, self.sent = {"verdict": verdict, "quote": quote, "reason": "r"}, []

    def complete_json(self, system, payload):
        self.sent.append(payload)
        return {"results": [{"id": s["id"], **self.reply} for s in payload["sentences"]]}


def judged(sentence, judge):
    readings, draft, project = {}, f"{sentence} {TAG}", {"artifacts": [PDF]}
    sc.ask_model(draft, [PAPER_PDF], project, judge, readings)
    sc.ask_model(draft, [PAPER_PDF], project, judge, readings)
    assert len(judge.sent) == 1  # a sentence already read is not sent again
    [result] = sc.check_draft(draft, [PAPER_PDF], project, readings=readings)
    return result


@pytest.mark.parametrize("verdict,sentence,status", [
    ("supported", "Accuracy was 62 percent in the test set.", sc.MATCH),
    ("contradicted", "Accuracy was 62 percent in the test set.", sc.MISMATCH),
    ("overstated", "Accuracy was 62 percent in the test set.", sc.REVIEW),
    ("cannot_tell", "Accuracy was 62 percent in the test set.", sc.UNCHECKED),
    ("supported", "Accuracy was 82 percent in the test set.", sc.MISMATCH),
])
def test_a_model_reading_adds_flags_but_never_removes_them(verdict, sentence, status):
    assert judged(sentence, Judge(verdict))["status"] == status


def test_a_verdict_without_words_from_the_source_is_not_used():
    result = judged("Accuracy was 62 percent in the test set.", Judge("supported", "words never written"))
    assert result["status"] == sc.UNCHECKED


@pytest.mark.parametrize("source,sentence", [
    ("Tool A was detected more often than Tool B.", "Tool B was detected more often than Tool A."),
    ("Precision was 90 percent and recall was 40 percent.", "Recall was 90 percent."),
    ("As of 2016 a dozen tools existed.", "Today a dozen tools exist."),
    ("The channel is robust to noise.", "The channel is fragile to noise."),
    ("The filter blocked the hidden messages.", "The filter always blocked the hidden messages."),
    ("Coffee was associated with alertness.", "Coffee makes alertness."),
])
def test_wording_rules_ask_for_a_second_look(source, sentence):
    paper = {**PAPER, "abstract": source}
    [result] = sc.check_draft(f"{sentence} {TAG}", [paper], {})
    assert result["status"] in (sc.REVIEW, sc.MISMATCH)


def test_partly_read_paper_is_named_and_claude_runs_only_on_request(tmp_path, monkeypatch):
    judge = Judge("contradicted", "Accuracy was 62 percent in the test set.")
    monkeypatch.setattr(sc, "model_client", lambda: judge)
    monkeypatch.chdir(tmp_path)
    store = WorkspaceStore()
    pid = store.create_project("p")["id"]
    item = store.save_item(pid, {**PAPER, "abstract": SOURCE})
    item_id = store.get_project(pid)["saved_items"][0]["id"]
    store.record_history(pid, item_id, {"kind": "Full paper analysis", "status": "draft", "result": {"claims": []},
                                        "provenance": {"pages_read": 8, "pages_total": 20}})
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["page"] = "Write"
    at.session_state["active_project"] = pid
    at.run()
    at.text_area[0].input(f"Accuracy was 62 percent in the test set. {TAG}").run()
    at.toggle(key=f"write_source_check_{pid}").set_value(True).run()
    assert any("Only 8 of 20 pages" in w.value for w in at.warning)
    assert not judge.sent
    next(b for b in at.button if b.label == "Check meaning with Claude").click().run()
    assert not at.exception
    assert len(judge.sent) == 1
    assert any("Doesn't match source" in m.value for m in at.markdown)


def test_one_call_per_paper_carries_the_whole_source_and_offers_a_rewrite():
    far = SOURCE + " filler." * 3000 + " The result held only for short messages."
    paper, judge = {**PAPER, "abstract": far}, Judge("overstated")
    judge.reply["suggestion"] = "Accuracy was 62 percent for short messages."
    readings, draft = {}, f"Accuracy was 62 percent in the test set. {TAG} The filter did not detect messages. {TAG}"
    assert sc.ask_model(draft, [paper], {}, judge, readings) == 2
    assert len(judge.sent) == 1 and "only for short messages" in judge.sent[0]["source_text"]
    first = sc.check_draft(draft, [paper], {}, readings=readings)[0]
    assert first["suggestion"].endswith("short messages.")


@pytest.mark.parametrize("source,sentence,status", [
    # only the narrow wording rule flags this one, so a supported reading may clear it
    ("The filter blocked the hidden messages.", "The filter always blocked the hidden messages.", sc.MATCH),
    # a shared claim check flags this one, so it stays flagged
    (SOURCE, "Accuracy was 82 percent in the test set.", sc.REVIEW),
])
def test_only_wording_rule_flags_can_be_cleared(source, sentence, status):
    paper, draft, readings = {**PAPER, "abstract": source}, f"{sentence} {TAG}", {}
    sc.ask_model(draft, [paper], {}, Judge("supported", source.split(".")[0]), readings)
    assert sc.check_draft(draft, [paper], {}, readings=readings)[0]["status"] == status


def test_the_strong_model_is_the_default(monkeypatch):
    from sycophancy_search import claude_code_client as cc
    seen = {}
    monkeypatch.setattr(cc, "ClaudeCodeClient", lambda **kw: seen.update(kw))
    monkeypatch.delenv("SOURCE_CHECK_CLAUDE_MODEL", raising=False)
    sc.model_client()
    assert seen["model"] == "opus"
