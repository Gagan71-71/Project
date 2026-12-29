"""Plan & Write's Markdown file for LLMs: under 250 words, one fixed layout, findings tied to sources."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from sycophancy_search import deliverables as dv
from sycophancy_search import llm_markdown as lm
from sycophancy_search import manuscript_assistant as ma
from sycophancy_search.research_sessions import load_draft
from sycophancy_search.workspace_store import WorkspaceStore

ROOT = Path(__file__).resolve().parents[1]
NAME = "Markdown file"
PAPER = {"title": "Paper A", "doi": "10.1/a", "year": 2024, "authors": "Ada Lovelace",
         "abstract": "Pressure was linked to stroke in 900 adults.",
         "focus": {"question": "Which adults are at risk?"},
         "appraisal": {"domains": {"missing_data": {"risk": "serious", "rationale": "lost"}}}}


class Stub:
    def __init__(self, reply):
        self.reply, self.requests = reply, []

    def complete_json(self, system, payload):
        self.requests.append(payload)
        return self.reply


def reply(**changes):
    return {"title": "Stroke risk", "task": "Check claims", "focus": ["Older adults"], "caveats": ["Observational"],
            "findings": [{"text": "Pressure was linked to stroke in 900 adults", "source": 1}], **changes}


def make(client, sources=(PAPER,), **kwargs):
    part = dv.default_plan(NAME)["parts"][0]
    return dv.draft_part(client, NAME, part, list(sources), brief={}, **kwargs)


def headings(text):
    return [line for line in text.splitlines() if line.startswith("#")]


def test_the_layout_is_fixed_whatever_the_model_sends():
    messy = reply(title="## **Stroke**\n\n# again", findings=[
        {"text": "- ## Pressure was linked\nto stroke", "source": 1}], focus="not a list")
    result = make(Stub(messy), key_points="Review my discussion")
    text = result["draft"]
    assert headings(text) == [f"# {lm._line(messy['title'], 10)}", "## Task", "## Key findings", "## Caveats",
                              "## Sources"]
    assert "- Pressure was linked to stroke [Ada Lovelace 2024]" in text
    assert "## Task\nReview my discussion" in text and "doi:10.1/a" in text
    assert "serious risk, missing data" in text and lm.UNCHECKED in text


def test_the_researchers_focus_and_review_are_sent_to_the_model():
    client = Stub(reply())
    make(client)
    source = client.requests[0]["sources"][0]
    assert source["researcher_focus"]["question"] == "Which adults are at risk?" and source["human_review"]


@pytest.mark.parametrize("count, words, extras", [(40, 20, 9), (200, 30, 9), (3, 5, 1)])
def test_the_file_is_always_under_250_words_and_says_what_was_left_out(count, words, extras):
    finding = {"text": " ".join(["stroke"] * words), "source": 1}
    result = make(Stub(reply(findings=[finding] * count, focus=["older adults " * 10] * extras,
                             caveats=["observational only " * 8] * extras)))
    assert lm.word_count(result["draft"]) < 250
    assert lm.UNCHECKED in result["draft"] and "serious risk" in result["draft"]
    assert bool([w for w in result["warnings"] if "stay under 250" in w]) == (count > 3)
    assert "…\n## " not in result["draft"]


def test_findings_without_a_source_or_with_invented_numbers_are_left_out():
    result = make(Stub(reply(findings=[
        {"text": "Risk rose 45 percent", "source": 1}, {"text": "No source", "source": 7},
        {"text": "Linked to stroke", "source": 1}])))
    assert "45" not in result["draft"] and "No source" not in result["draft"]
    assert len(result["warnings"]) == 2
    with pytest.raises(ValueError):
        make(Stub(reply(findings=[])))


def test_a_retracted_paper_is_never_a_source():
    retracted = {**PAPER, "paper_check": {"warnings": [{"id": "retracted", "text": "Retracted"}]}}
    client = Stub(reply())
    with pytest.raises(ValueError):
        make(client, sources=[retracted])
    assert client.requests == []


def test_export_is_the_box_and_nothing_else():
    plan = dv.default_plan(NAME)
    values = {dv.field(NAME, plan["parts"][0], "draft"): "# T\n\n## Key findings\n- a"}
    assert dv.export_markdown(NAME, plan, values, ["A ref"], model_drafted=True) == "# T\n\n## Key findings\n- a\n"


def test_generate_in_plan_and_write(tmp_path, monkeypatch):
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    shutil.copy2(ROOT / "app.py", tmp_path / "app.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    monkeypatch.delenv("FORMIDABLE_UI_ROLE", raising=False)
    monkeypatch.setattr(ma, "default_client", lambda root=None: Stub(reply()))
    store = WorkspaceStore(tmp_path / "data" / "workspace")
    pid = store.create_project("P")["id"]
    item = store.save_item(pid, PAPER)["saved_items"][0]["id"]
    store.assign_item_deliverable(pid, item, NAME)
    app = AppTest.from_file(str(tmp_path / "app.py"), default_timeout=60)
    app.session_state["page"] = "Write"
    app.session_state["active_project"] = pid
    app.run()
    app.selectbox(key=f"write_deliverable_{pid}").select(NAME).run()
    app.button(key=f"write_generate_{pid}_p0").click().run()
    assert not app.exception
    box = app.text_area(key=f"write_editor_{pid}_{NAME}_p0_draft")
    assert box.value.startswith("# Stroke risk") and lm.word_count(box.value) < 250
    assert any("words (limit: under 250)" in c.value for c in app.caption)
    assert not [b for b in app.button if b.key.startswith((f"write_add_part_{pid}", f"write_up_{pid}"))]
    assert load_draft(store, "local", pid, slot="manuscript")[f"d:{NAME}:p0:draft"].startswith("# Stroke risk")
