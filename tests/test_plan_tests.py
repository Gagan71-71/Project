"""The local test planner: advice from a model, never invented paths, works without one."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from plan_tests import plan  # noqa: E402


class Model:
    model = "stub"

    def __init__(self, reply=None, up=True):
        self.reply, self.up = reply, up

    def available(self):
        return self.up

    def complete_json(self, system, payload):
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def test_model_suggestions_are_limited_to_real_files():
    result = plan("x", Model({"files": ["app.py", "made/up.py"], "tests_to_add": ["check the menu"]}))
    assert result["files"] == ["app.py"]
    assert result["tests_to_add"] == ["check the menu"] and result["tests_to_run"]


def test_without_a_model_or_when_it_fails_files_are_matched_by_name():
    for model in (Model(up=False), Model(ValueError("bad reply"))):
        result = plan("fix the workspace sidebar", model)
        assert result["source"].startswith("file names only")
        assert "src/sycophancy_search/workspace_sidebar.py" in result["files"]
