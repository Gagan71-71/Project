"""Durable outbox: three kinds only, dedup, backoff retries, confirmed delivery only."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import notification_outbox as ob  # noqa: E402
from autonomous_control import notifications  # noqa: E402

PR_READY = {"pr_url": "https://github.com/Gagan71-71/Project/pull/12", "objective": "Add docs section",
            "summary": "Adds one section.", "source_sha": "a" * 40, "tests": ["regression: 3748 passed"],
            "security": "patch guard passed; no credentials", "rca": "not applicable (feature task)",
            "limits": ["Browser E2E verified only in CI"], "merge_recommendation": "human_review_recommended"}
HELP = {"what": "Claude review unavailable", "why": "subscription credential refused",
        "exact_need": "Regenerate CLAUDE_CODE_OAUTH_TOKEN", "can_continue": True,
        "after": "Re-run the engineering workflow; the task resumes from its checkpoint."}
DEAD = {"what": "Task failed", "error": "tests failed twice", "attempted": ["attempt 1", "attempt 2"],
        "final_state": "failed"}


def confirmed(item, body):
    return {"confirmed": True, "receipt": "https://github.com/Gagan71-71/Project/issues/7#issuecomment-1"}


def test_only_three_kinds_with_their_required_fields():
    box = ob.new_outbox()
    for kind, payload in (("pr_ready", PR_READY), ("human_intervention", HELP), ("terminal_failure", DEAD)):
        assert not ob.enqueue(box, kind, task_id="ENG-1", payload=payload, targets=[7], anchor="x", now=0)["duplicate"]
    with pytest.raises(ob.OutboxError, match="only"):
        ob.enqueue(box, "progress_update", task_id="ENG-1", payload={}, targets=[7], anchor="x", now=0)
    incomplete = dict(PR_READY)
    del incomplete["rca"]
    with pytest.raises(ob.OutboxError, match="needs exactly"):
        ob.enqueue(box, "pr_ready", task_id="ENG-2", payload=incomplete, targets=[7], anchor="y", now=0)


@pytest.mark.parametrize("field, value, message", [
    ("merge_recommendation", "merge_now", "human review"),
    ("source_sha", "main", "40-character"),
    ("pr_url", "https://evil.example/pull/1", "pull request URL"),
])
def test_pr_ready_cannot_carry_a_merge_order_or_a_moving_ref(field, value, message):
    with pytest.raises(ob.OutboxError, match=message):
        ob.enqueue(ob.new_outbox(), "pr_ready", task_id="ENG-1", payload={**PR_READY, field: value},
                   targets=[7], anchor="z", now=0)


def test_dedup_key_suppresses_duplicates_and_persists(tmp_path):
    path = tmp_path / "outbox.json"
    box = ob.new_outbox()
    ob.enqueue(box, "pr_ready", task_id="ENG-1", payload=PR_READY, targets=[7, 12], anchor="a" * 40, now=0)
    ob.save(path, box)
    box = ob.load(path)
    again = ob.enqueue(box, "pr_ready", task_id="ENG-1", payload=PR_READY, targets=[7], anchor="a" * 40, now=5)
    assert again["duplicate"] and len(box["items"]) == 1


def test_failed_deliveries_retry_with_backoff_then_park_as_dead():
    box = ob.new_outbox()
    ob.enqueue(box, "human_intervention", task_id="ENG-1", payload=HELP, targets=[7], anchor="b", now=0)
    seen = []

    def flaky(item, body):
        seen.append(item["attempts"])
        raise TimeoutError("GitHub API timed out")

    item = box["items"][0]
    ob.dispatch(box, flaky, now=0, max_attempts=3, base_delay=60)
    assert item["status"] == "pending" and item["next_attempt_at"] == 60
    assert ob.dispatch(box, flaky, now=59, max_attempts=3) == []          # not due yet
    ob.dispatch(box, flaky, now=60, max_attempts=3, base_delay=60)
    assert item["next_attempt_at"] == 180                                   # 60 -> 120 backoff
    report = ob.dispatch(box, flaky, now=180, max_attempts=3, base_delay=60)
    assert seen == [1, 2, 3] and item["status"] == "dead" and item["delivered_at"] is None
    assert "TimeoutError" in report[0]["error"]
    assert ob.dispatch(box, flaky, now=10_000) == []                        # dead items are parked


@pytest.mark.parametrize("result", [None, {"confirmed": False, "receipt": "x"}, {"confirmed": True},
                                    {"confirmed": True, "receipt": "  "}, {"confirmed": "yes", "receipt": "x"},
                                    "ok"])
def test_unconfirmed_delivery_is_never_recorded_as_delivered(result):
    box = ob.new_outbox()
    ob.enqueue(box, "terminal_failure", task_id="ENG-1", payload=DEAD, targets=[7], anchor="c", now=0)
    ob.dispatch(box, lambda item, body: result, now=0)
    item = box["items"][0]
    assert item["status"] == "pending" and item["delivered_at"] is None and item["receipt"] is None


def test_confirmed_delivery_records_the_receipt():
    box = ob.new_outbox()
    ob.enqueue(box, "pr_ready", task_id="ENG-1", payload=PR_READY, targets=[7], anchor="d", now=0)
    ob.dispatch(box, confirmed, now=10)
    item = box["items"][0]
    assert item["status"] == "delivered" and item["delivered_at"] == 10 and "issuecomment" in item["receipt"]
    assert ob.dispatch(box, confirmed, now=20) == []


def test_rendered_bodies_carry_the_marker_and_required_content_and_redact_secrets():
    box = ob.new_outbox()
    secret = "ghp_" + "Z" * 36
    ob.enqueue(box, "human_intervention", task_id="ENG-1", payload={**HELP, "why": f"token {secret} refused"},
               targets=[7], anchor="e", now=0)
    ob.enqueue(box, "pr_ready", task_id="ENG-1", payload=PR_READY, targets=[7], anchor="f", now=0)
    help_body, ready_body = (ob.render(i) for i in box["items"])
    assert notifications.MARKER.format(key=box["items"][0]["dedup_key"]) in help_body
    assert secret not in help_body and "REDACTED" in help_body
    for text in ("https://github.com/Gagan71-71/Project/pull/12", "a" * 40, "regression: 3748 passed",
                 "patch guard passed", "not applicable", "Browser E2E", "human review recommended", "draft"):
        assert text in ready_body


class FakeClient:
    """Stands in for notifications.GitHubComments (no network)."""

    def __init__(self, fail_post=False):
        self.comments: dict[int, list[str]] = {}
        self.fail_post = fail_post

    def has_marker(self, number, key):
        return any(notifications.MARKER.format(key=key) in c for c in self.comments.get(number, []))

    def post(self, number, body):
        if self.fail_post:
            raise RuntimeError("comment failed (HTTP 502)")
        self.comments.setdefault(number, []).append(body)
        return f"https://github.com/o/r/issues/{number}#issuecomment-{len(self.comments[number])}"


def test_github_transport_uses_the_existing_marker_dedup():
    box = ob.new_outbox()
    ob.enqueue(box, "pr_ready", task_id="ENG-1", payload=PR_READY, targets=[7, 12], anchor="g", now=0)
    broken = FakeClient(fail_post=True)
    ob.dispatch(box, ob.github_transport(broken), now=0)
    assert box["items"][0]["status"] == "pending"
    client = FakeClient()
    client.comments[7] = [ob.render(box["items"][0])]          # first target got it before a crash
    ob.dispatch(box, ob.github_transport(client), now=10_000)
    item = box["items"][0]
    assert item["status"] == "delivered" and "already:#7" in item["receipt"]
    assert len(client.comments[7]) == 1 and len(client.comments[12]) == 1
