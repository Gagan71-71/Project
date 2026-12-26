"""Out-of-scope chat messages never reach a reply model, on every chat surface, now and later.

The classifier is a fake: these tests cover the wiring, not how well a real model classifies.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from sycophancy_search import manuscript_assistant as ma
from sycophancy_search import scope_guard as sg
from sycophancy_search.model_orchestration import project_chat_reply

ROOT = Path(__file__).resolve().parents[1]
PAPERS = [{"id": "p1", "title": "Rice fortification trial", "abstract": "Fortified rice reduced anaemia."}]
OFF_TOPIC = "Give me a recipe with rice"


class Model:
    model = "fake"

    def __init__(self, verdict):
        self.verdict, self.classified, self.replies = verdict, [], []

    def complete_json(self, system, payload):
        if system != sg.CLASSIFIER_PROMPT:
            self.replies.append(payload)
            return {"statements": []}
        self.classified.append(payload)
        if isinstance(self.verdict, Exception):
            raise self.verdict
        return self.verdict

    def chat(self, messages):
        self.replies.append(messages)
        return "A reply."

    def complete_text(self, system, payload):
        self.replies.append(payload)
        return "A reply."


@pytest.mark.parametrize("answer, expected", [
    ({"in_scope": True}, sg.IN_SCOPE),
    ({"in_scope": False}, sg.OUT_OF_SCOPE),
    ({"in_scope": "false"}, sg.UNAVAILABLE),
    ({}, sg.UNAVAILABLE),
    (RuntimeError("model down"), sg.UNAVAILABLE),
])
def test_only_an_explicit_true_lets_a_message_through(answer, expected):
    assert sg.check_scope(Model(answer), OFF_TOPIC) == expected


@pytest.mark.parametrize("answer", [{"in_scope": False}, RuntimeError("model down")])
def test_manuscript_chat_stops_before_any_reply_model_or_tool(answer):
    model = Model(answer)
    # Shares a word with a saved title, so without the guard it would go to the evidence engine.
    turn = ma.chat_turn(OFF_TOPIC, PAPERS, None, client=model)
    assert model.replies == [] and turn["tools"] == {} and turn["papers"] == []
    assert turn["answer_text"] in sg.MESSAGES.values() and turn["status"] == "not_answered"


def test_project_chat_stops_before_the_reply_model():
    model = Model({"in_scope": False})
    assert project_chat_reply(model, OFF_TOPIC, {"name": "Anaemia"}, []) == sg.SCOPE_STATEMENT
    assert model.replies == []


def test_refused_messages_are_not_passed_to_later_replies():
    model = Model({"in_scope": True})
    history = [{"role": "user", "content": OFF_TOPIC}, {"role": "assistant", "content": sg.SCOPE_STATEMENT},
               {"role": "user", "content": "What is a p-value?"}]
    project_chat_reply(model, "What is a p-value?", {"name": "Anaemia"}, history)
    assert model.replies[0]["recent_history"] == history[2:]
    assert model.classified[0]["recent_user_messages"] == []

    first = ma.refused_turn(OFF_TOPIC, sg.OUT_OF_SCOPE)
    ma.chat_turn("What is a p-value?", [], None, client=model, history=[first])
    assert OFF_TOPIC not in str(model.replies[-1])


# A new chat box or a new conversational model call must be added here, after it calls the guard.
CHAT_BOXES = {
    "app.py": "project_chat_reply(",
    "src/sycophancy_search/ui_panels/manuscript_assistant_panel.py": "ma.chat_turn(",
}
CONVERSATIONAL_CALLS = {
    "src/sycophancy_search/manuscript_assistant.py",  # general_answer, reached through chat_turn
    "src/sycophancy_search/model_orchestration.py",   # project_chat_reply
    "src/sycophancy_search/deliverables.py",          # drafts one section from attached sources; not a chat
}


def test_every_chat_surface_goes_through_the_guard():
    sources = {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8")
               for p in [*ROOT.glob("*.py"), *(ROOT / "src").rglob("*.py")]}
    boxes = {name for name, text in sources.items() if re.search(r"\bchat_input\(", text)}
    assert boxes == set(CHAT_BOXES), "New chat box: route it through scope_guard.check_scope, then list it."
    for name, entry in CHAT_BOXES.items():
        assert entry in sources[name]
    calls = {name for name, text in sources.items() if re.search(r"\.(chat|complete_text)\(", text)}
    assert calls == CONVERSATIONAL_CALLS, "New conversational model call: guard it, then list it."
