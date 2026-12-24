"""Plan & Write by deliverable: one outline with its drafts, and drafting from saved abstracts."""
import shutil
from pathlib import Path

import pytest

from sycophancy_search import deliverables as dv
from sycophancy_search import manuscript_assistant as ma
from sycophancy_search.research_sessions import load_draft, save_draft
from sycophancy_search.workspace_store import WorkspaceStore

ROOT = Path(__file__).resolve().parents[1]
PAPER = {"title": "Paper A", "doi": "10.1/a", "year": 2024, "authors": "Ada Lovelace, Bo",
         "abstract": "Abstract A."}


class Stub:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def chat(self, messages):
        self.calls.append(messages)
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


def _part(title="Background"):
    return {"id": "p1", "title": title, "purpose": "", "papers": []}


def test_minutes_become_words_and_split_across_parts():
    assert dv.target_words("Audiobook", "20", 4) == 750
    assert dv.target_words("Journal article", "3,000 words", 6) == 500
    assert dv.target_words("Journal article", "", 6) is None


def test_nothing_is_drafted_without_an_abstract():
    client = Stub("text")
    with pytest.raises(ValueError):
        dv.draft_part(client, "Article", _part(), dv.sources_for(_part(), [{"id": "x", "title": "T"}], "Article"),
                      brief={})
    assert not client.calls


def test_citations_become_stable_tags_and_unknown_numbers_are_flagged():
    result = dv.draft_part(Stub("One [1]. Two [7]."), "Article", _part(), [PAPER], brief={})
    assert result["draft"] == "One [Ada Lovelace 2024]. Two [unknown source]."
    assert any("not supplied" in w for w in result["warnings"])
    assert any("unsupported" in w for w in dv.draft_part(Stub("No citation."), "Article", _part(), [PAPER],
                                                         brief={})["warnings"])


def test_a_draft_off_length_is_revised_once_then_reported():
    client = Stub("short [1]", "still short [1]")
    result = dv.draft_part(client, "Article", _part(), [PAPER], brief={}, words=100)
    assert len(client.calls) == 2
    assert any("about 100 words" in w for w in result["warnings"])


def test_export_marks_model_drafts_and_is_empty_without_text():
    plan = dv.default_plan("Article")
    assert dv.export_markdown("Article", plan, {}, ["A ref"]) == ""
    values = {dv.field("Article", plan["parts"][0], "draft"): "Body"}
    text = dv.export_markdown("Article", plan, values, ["A ref"], model_drafted=True)
    assert "drafted by a model" in text and "Body" in text and "1. A ref" in text


@pytest.fixture
def page(tmp_path, monkeypatch):
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    shutil.copy2(ROOT / "app.py", tmp_path / "app.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    monkeypatch.delenv("FORMIDABLE_UI_ROLE", raising=False)
    client = Stub("Generated [1].")
    monkeypatch.setattr(ma, "default_client", lambda root=None: client)
    store = WorkspaceStore(tmp_path / "data" / "workspace")
    pid = store.create_project("P")["id"]
    store.save_item(pid, PAPER)
    # A draft written before deliverables existed.
    save_draft(store, "local", pid, {"section:Research question and scope": "My own text"}, slot="manuscript")
    app = AppTest.from_file(str(tmp_path / "app.py"), default_timeout=60)
    app.session_state["active_project"] = pid
    app.session_state["page"] = "Write"
    app.run()
    return app, store, pid


def _drafts(app):
    return {t.label: t.value for t in app.text_area if t.label.startswith(("Draft:", "Narration script:"))}


def test_earlier_drafts_show_and_generate_never_overwrites_them(page):
    app, store, pid = page
    assert _drafts(app) == {"Draft: Research question and scope": "My own text"}
    item_id = store.get_project(pid)["saved_items"][0]["id"]
    app.button(key=f"write_add_{item_id}").click().run()
    assert store.get_project(pid)["saved_items"][0]["deliverables"] == ["Journal article"]
    app.button(key=f"write_generate_{pid}_p0").click().run()
    assert not app.exception
    assert _drafts(app)["Draft: Research question and scope"] == "My own text"
    app.button(key=f"write_suggestion_{pid}_Journal article_p0_append").click().run()
    assert _drafts(app)["Draft: Research question and scope"] == "My own text\n\nGenerated [Ada Lovelace 2024]."


def test_choosing_a_deliverable_changes_the_outline_and_is_remembered(page):
    app, store, pid = page
    app.selectbox(key=f"write_deliverable_{pid}").select("Audiobook").run()
    assert not app.exception
    assert list(_drafts(app)) == ["Narration script: Opening and promise"]
    assert store.get_project(pid)["writing"]["current"] == "Audiobook"


def test_generate_fills_an_empty_part_and_saves_it(page):
    app, store, pid = page
    item_id = store.get_project(pid)["saved_items"][0]["id"]
    app.selectbox(key=f"write_deliverable_{pid}").select("Audiobook").run()
    app.button(key=f"write_add_{item_id}").click().run()
    app.button(key=f"write_generate_{pid}_p0").click().run()
    assert not app.exception
    assert _drafts(app)["Narration script: Opening and promise"] == "Generated [Ada Lovelace 2024]."
    assert load_draft(store, "local", pid, "manuscript")["d:Audiobook:p0:draft"] == "Generated [Ada Lovelace 2024]."


def test_removed_parts_keep_their_text_and_can_be_restored(page):
    app, store, pid = page
    app.button(key=f"write_remove_{pid}_p0").click().run()
    assert "Draft: Research question and scope" not in _drafts(app)
    app.button(key=f"write_restore_{pid}_p0").click().run()
    app.button(key=f"write_part_{pid}_p0").click().run()
    assert not app.exception
    assert _drafts(app)["Draft: Research question and scope"] == "My own text"
