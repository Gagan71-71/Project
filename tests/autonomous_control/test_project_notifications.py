"""Final notifications: only two kinds, deduplicated, safe to retry after failure."""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from urllib.error import HTTPError

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import notifications as n  # noqa: E402
from autonomous_control.engineering_pipeline import build_blocker  # noqa: E402


class FakeGitHub:
    """Stands in for urlopen: stores comments per issue; can fail on demand."""

    def __init__(self):
        self.comments: dict[int, list[str]] = {}
        self.fail_posts = 0
        self.fail_lists = 0
        self.calls = []

    def __call__(self, request, timeout=20):
        url, method = request.full_url, request.get_method()
        number = int(url.split("/issues/")[1].split("/")[0])
        self.calls.append((method, number))
        if method == "GET":
            if self.fail_lists:
                self.fail_lists -= 1
                raise HTTPError(url, 502, "bad gateway", {}, io.BytesIO(b""))
            body = [{"body": b} for b in self.comments.get(number, [])]
            return Resp(200, body)
        if self.fail_posts:
            self.fail_posts -= 1
            raise HTTPError(url, 500, "error", {}, io.BytesIO(b""))
        text = json.loads(request.data)["body"]
        self.comments.setdefault(number, []).append(text)
        return Resp(201, {"html_url": f"https://github.com/o/r/issues/{number}#c"})


class Resp:
    def __init__(self, status, data):
        self.status, self._data = status, data

    def read(self):
        return json.dumps(self._data).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


TASK = {"id": "ENG-0123456789ab", "title": "Docs page", "acceptance_criteria": ["c1", "c2"],
        "judge": {"accepted_verdict": "ready_for_merge", "confidence": "high", "reasons": "fine"},
        "evidence": {"change_summary": "1 file", "regression_summary": "passed", "limitations": ["none"]},
        "submission": {"issue_number": 7}, "pr_number": 42}


def client(fake):
    return n.GitHubComments("o/r", "token-value", opener=fake, sleep=lambda s: None)


def test_only_the_two_final_outcomes_have_keys():
    n.notification_key("T", n.READY, "sha"); n.notification_key("T", n.INTERVENTION, "x")
    with pytest.raises(ValueError):
        n.notification_key("T", "progress", "x")


def test_ready_message_has_every_required_part():
    key = n.notification_key(TASK["id"], n.READY, "b" * 40)
    body = n.render_ready(TASK, {"title": "Project task: Docs", "html_url": "https://github.com/o/r/pull/42"},
                          {"head_sha": "b" * 40}, [{"name": "Research Workspace CI", "conclusion": "success"}], key)
    for part in ("READY FOR MERGE", "https://github.com/o/r/pull/42", "b" * 40, "What changed",
                 "Acceptance criteria", "CI and regression", "Independent judge", "confidence high",
                 "Known limitations", "No merge or deployment occurred"):
        assert part in body
    assert n.MARKER.format(key=key) in body


def test_intervention_message_has_the_six_parts_and_no_secrets():
    blocker = build_blocker("claude_credential_invalid", error="token sk-ant-oat01-" + "Zz9" * 12 + " refused",
                            attempted=["engineering run 1"], evidence=["https://github.com/o/r/actions/runs/1"])
    key = n.notification_key(TASK["id"], n.INTERVENTION, n.blocker_anchor(blocker))
    body = n.render_intervention(TASK, blocker, key)
    for part in ("1. What is blocked", "2. What the agent attempted", "3. Evidence and exact error",
                 "4. Why it cannot proceed safely", "5. Minimum action needed", "6. Other work",
                 "claude setup-token", "Nothing was merged or deployed"):
        assert part in body
    assert "sk-ant-oat01-Zz9" not in body


def test_delivery_is_deduplicated_per_target():
    fake = FakeGitHub()
    key = "1" * 64
    body = n.MARKER.format(key=key) + "\nhello"
    first = n.deliver(client(fake), [7, 42, 7, None], body, key)
    assert first["ok"] and len(first["delivered"]) == 2
    second = n.deliver(client(fake), [7, 42], body, key)
    assert second["ok"] and second["delivered"] == [] and second["already"] == [7, 42]
    assert len(fake.comments[7]) == 1 and len(fake.comments[42]) == 1


def test_failed_post_is_not_blindly_repeated_and_recovers_on_retry():
    fake = FakeGitHub(); fake.fail_posts = 1
    key = "2" * 64
    body = n.MARKER.format(key=key) + "\nhello"
    first = n.deliver(client(fake), [7], body, key)
    assert not first["ok"] and first["failed"][0]["target"] == 7
    assert sum(1 for m, _ in fake.calls if m == "POST") == 1   # one attempt only
    second = n.deliver(client(fake), [7], body, key)
    assert second["ok"] and len(fake.comments[7]) == 1


def test_listing_failures_are_retried_and_never_cause_duplicates():
    fake = FakeGitHub(); fake.fail_lists = 2
    key = "3" * 64
    body = n.MARKER.format(key=key) + "\nx"
    assert n.deliver(client(fake), [7], body, key)["ok"]
    fake.fail_lists = 5
    r = n.deliver(client(fake), [7], body, key)
    assert not r["ok"] and len(fake.comments[7]) == 1           # unknown state: never post


def test_no_targets_is_not_success():
    assert n.deliver(client(FakeGitHub()), [], "x", "4" * 64)["ok"] is False
