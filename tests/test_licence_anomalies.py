import sys
from pathlib import Path

from streamlit.testing.v1 import AppTest

from sycophancy_search.licensing.licence_model import read_statement

from sycophancy_search.workspace_store import WorkspaceStore

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmark"))
import reuse_licence_synthetic as synthetic  # noqa: E402

STATEMENT = "Readers may copy this article for teaching. Selling copies is forbidden."


class _Model:
    def __init__(self, reply=None, up=True, error=None):
        self.reply, self.up, self.error, self.calls = reply, up, error, 0

    def available(self):
        return self.up

    def complete_json(self, system, payload):
        self.calls += 1
        if self.error:
            raise self.error
        return self.reply


def test_synthetic_scorecard_has_no_false_permission():
    result = synthetic.score()
    assert result["failures"] == []
    assert result["false_permission"] == 0


def test_model_suggestion_needs_a_real_quote_and_never_changes_the_verdict():
    good = read_statement(STATEMENT, client=_Model({"reading": "limited", "quote": "Selling copies is forbidden."}))
    assert (good["code"], good["suggestion"]) == ("READ_TERMS", "allows reuse with limits")
    for reply in ({"reading": "may_reuse", "quote": "You may do anything you like."},
                  {"reading": "definitely", "quote": "Selling copies is forbidden."}, {}):
        out = read_statement(STATEMENT, client=_Model(reply))
        assert (out["code"], out["suggestion"]) == ("READ_TERMS", None)
        assert out["note"]


def test_model_is_not_asked_when_the_rules_already_know():
    model = _Model({"reading": "may_reuse", "quote": "anything at all"})
    assert read_statement("cc-by", client=model)["code"] == "YES"
    assert read_statement("All rights reserved", client=model)["code"] == "ASK_FIRST"
    assert model.calls == 0


def test_model_off_or_failing_leaves_the_rule_verdict():
    for model in (_Model(up=False), _Model(error=ValueError("bad json"))):
        out = read_statement(STATEMENT, client=model)
        assert (out["code"], out["suggestion"]) == ("READ_TERMS", None) and out["note"]


def test_saved_papers_checks_a_pasted_statement(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    monkeypatch.setenv("DISABLE_RERANKER", "1")
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    store = WorkspaceStore()
    at.session_state["active_project"] = store.create_project("p")["id"]
    store.save_item(at.session_state["active_project"], {"title": "A Study"})
    at.session_state["page"] = "Saved Papers"
    at.run()
    at.text_area(key="licence_statement").input("All rights reserved").run()
    at.button(key="check_licence_statement").click().run()
    assert not at.exception
    assert any("rights are reserved" in m.value for m in at.markdown)
