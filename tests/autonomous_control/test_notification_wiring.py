"""Roadmap 4.7: notification payloads, one notification per state transition, and
recorded delivery failure and retry, through the pipeline's ``notify`` wiring.

GitHub is replaced by an in-memory comment store; nothing leaves the process.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import engineering_pipeline as ep  # noqa: E402
from autonomous_control import notification_outbox as ob  # noqa: E402
from autonomous_control import notifications  # noqa: E402

HEAD = "2" * 40
WORKFLOWS = ROOT / ".github/workflows"
# Built at runtime so the repository credential scan does not flag a fake token.
SECRET = "ghp_" + "abcdefghijklmnopqrstuvwxyz0123456789"


def task():
    return {"id": "ENG-0123456789ab", "title": "Docs page", "objective": "Add a docs page",
            "head_sha": HEAD, "pr_number": 31, "acceptance_criteria": ["page exists"],
            "submission": {"issue_number": 7},
            "evidence": {"gates": {"E-patch_guard": "passed", "E-regression_tests": "passed"},
                         "change_summary": "Adds docs/search-cli.md"},
            "judge": {"accepted_verdict": "ready_for_merge", "confidence": "high",
                      "review_chain": {"status": "ok"}}}


def pr():
    return {"number": 31, "html_url": "https://github.com/Gagan71-71/Project/pull/31", "title": "Docs page"}


def runs():
    return [{"name": "Research Workspace CI", "head_sha": HEAD, "conclusion": "success",
             "created_at": "2026-12-16T03:30:00Z"},
            {"name": "Old run", "head_sha": "9" * 40, "conclusion": "failure", "created_at": "2026-12-15T00:00:00Z"}]


# ---------------------------------------------------------------- payloads (4.7)
def test_pr_ready_payload_has_every_required_part_and_no_merge_order():
    kind, payload = ep.outbox_notification(task(), outcome="ready", pr=pr(), readiness={"head_sha": HEAD},
                                           runs=runs())
    assert kind == "pr_ready" and set(payload) == set(ob.REQUIRED["pr_ready"])
    clean = ob.validate_payload(kind, payload)
    assert clean["source_sha"] == HEAD and clean["merge_recommendation"] == "human_review_recommended"
    assert "CI Research Workspace CI: success" in clean["tests"]
    assert not any("Old run" in t for t in clean["tests"])               # only runs on the exact head
    assert any("review chain ok" in limit for limit in clean["limits"])


@pytest.mark.parametrize("blocker_kind,label,can_continue", [
    ("claude_credential_missing", "access required", False),
    ("protected_paths", "blocked", True),
    ("intake_credential_detected", "critical safety", True),
])
def test_intervention_payloads_for_access_blocked_and_critical_safety(blocker_kind, label, can_continue):
    blocker = ep.build_blocker(blocker_kind, error=f"token {SECRET} was in the request", attempted=["intake"],
                               evidence=["issue #7"])
    kind, payload = ep.outbox_notification(task(), outcome="intervention", blocker=blocker)
    clean = ob.validate_payload(kind, payload)
    assert kind == "human_intervention", label
    assert clean["can_continue"] is can_continue
    assert clean["exact_need"] == ep.BLOCKERS[blocker_kind]["minimum_action"]
    rendered = ob.render({"payload": clean, "kind": kind, "task_id": "ENG-1", "dedup_key": "a" * 64})
    assert SECRET not in json.dumps(clean) and SECRET not in rendered
    assert "HUMAN INTERVENTION REQUIRED" in rendered


def test_terminal_failure_payload_is_redacted():
    item = {"payload": ob.validate_payload("terminal_failure", {
        "what": "Task failed", "error": f"Authorization: Bearer {SECRET}", "attempted": ["claimed", "finished"],
        "final_state": "failed; nothing was published"}), "kind": "terminal_failure", "task_id": "ENG-1",
        "dedup_key": "b" * 64}
    assert SECRET not in ob.render(item) and "TERMINAL FAILURE" in ob.render(item)


# ---------------------------------------------------------------- one per transition
def test_one_outbox_item_per_state_transition():
    box = ob.new_outbox()
    blocker = ep.build_blocker("protected_paths", error="workflow edit", attempted=[], evidence=[])
    key = notifications.notification_key("ENG-1", notifications.INTERVENTION, notifications.blocker_anchor(blocker))
    kind, payload = ep.outbox_notification(task(), outcome="intervention", blocker=blocker)
    first = ob.enqueue(box, kind, task_id="ENG-1", payload=payload, targets=[7, 31], anchor=key, now=1,
                       delivery_key=key)
    again = ob.enqueue(box, kind, task_id="ENG-1", payload=payload, targets=[7, 31], anchor=key, now=2,
                       delivery_key=key)
    assert first["duplicate"] is False and again["duplicate"] is True
    # A different transition (now PR ready on an exact head) is a new item.
    rkey = notifications.notification_key("ENG-1", notifications.READY, HEAD)
    kind, payload = ep.outbox_notification(task(), outcome="ready", pr=pr(), readiness={"head_sha": HEAD},
                                           runs=runs())
    assert ob.enqueue(box, kind, task_id="ENG-1", payload=payload, targets=[7, 31], anchor=rkey, now=3,
                      delivery_key=rkey)["duplicate"] is False
    assert [i["kind"] for i in box["items"]] == ["human_intervention", "pr_ready"]
    # The hidden marker is the pipeline's own key, so the GitHub-side dedup matches the outbox.
    assert notifications.MARKER.format(key=key) in ob.render(box["items"][0])


def test_delivery_failure_is_recorded_retried_with_backoff_and_then_delivered():
    box = ob.new_outbox()
    kind, payload = ep.outbox_notification(task(), outcome="ready", pr=pr(), readiness={"head_sha": HEAD},
                                           runs=runs())
    ob.enqueue(box, kind, task_id="ENG-1", payload=payload, targets=[7], anchor=HEAD, now=0)
    outcomes = iter([RuntimeError("HTTP 502"), {"confirmed": False, "receipt": ""},
                     {"confirmed": True, "receipt": "issuecomment-9"}])

    def transport(item, body):
        value = next(outcomes)
        if isinstance(value, Exception):
            raise value
        return value

    assert ob.dispatch(box, transport, now=0)[0]["error"].startswith("RuntimeError")
    item = box["items"][0]
    assert item["status"] == "pending" and item["next_attempt_at"] == 60
    assert ob.dispatch(box, transport, now=30) == []                       # not due yet: no attempt
    assert ob.dispatch(box, transport, now=60)[0]["status"] == "pending" and item["next_attempt_at"] == 180
    assert ob.dispatch(box, transport, now=180)[0]["status"] == "delivered"
    assert item["receipt"] == "issuecomment-9" and item["attempts"] == 3
    assert ob.dispatch(box, transport, now=10_000) == []                   # never posted twice


# ---------------------------------------------------------------- pipeline notify wiring
class FakeComments:
    comments: dict[int, list[str]] = {}
    fail_posts = 0

    def __init__(self, repository, token):
        assert repository == "o/r" and token

    def has_marker(self, number, key):
        return any(notifications.MARKER.format(key=key) in c for c in self.comments.get(number, []))

    def post(self, number, body):
        if FakeComments.fail_posts:
            FakeComments.fail_posts -= 1
            raise RuntimeError(f"comment on #{number} failed (HTTP 502)")
        self.comments.setdefault(number, []).append(body)
        return f"https://github.com/o/r/issues/{number}#issuecomment-{len(self.comments[number])}"


@pytest.fixture
def github(monkeypatch):
    FakeComments.comments, FakeComments.fail_posts = {}, 0
    monkeypatch.setattr(notifications, "GitHubComments", FakeComments)
    monkeypatch.setenv("GITHUB_TOKEN", "test-token-not-real")
    return FakeComments


def write(path, value):
    path.write_text(json.dumps(value))
    return str(path)


def notify(tmp_path, outcome, *extra):
    args = ["notify", "--task-json", write(tmp_path / "task.json", task()), "--outcome", outcome,
            "--repository", "o/r", "--output", str(tmp_path / "out.json"),
            "--outbox", str(tmp_path / "state" / "notification_outbox.json"), *extra]
    return ep.main(args)


def test_pipeline_notify_writes_the_outbox_first_and_records_a_failed_delivery(tmp_path, github):
    blocker = write(tmp_path / "blocker.json",
                    ep.build_blocker("claude_credential_missing", error="no token", attempted=[], evidence=[]))
    github.fail_posts = 2
    assert notify(tmp_path, "intervention", "--blocker-json", blocker) == 3
    box = ob.load(tmp_path / "state" / "notification_outbox.json")
    (item,) = box["items"]
    assert item["kind"] == "human_intervention" and item["status"] == "pending"   # durable despite failure
    assert item["attempts"] == 1 and "HTTP 502" in item["last_error"]
    assert item["targets"] == [7, 31]
    # The supervisor backstop later delivers it through the same marker, exactly once per target.
    report = ob.dispatch(box, ob.github_transport(FakeComments("o/r", "t")), now=item["next_attempt_at"])
    assert report[0]["status"] == "delivered"
    assert {n: len(c) for n, c in github.comments.items()} == {7: 1, 31: 1}


def test_pipeline_notify_rerun_does_not_create_a_second_item_or_comment(tmp_path, github):
    for path, value in (("pr.json", pr()), ("readiness.json", {"ready": True, "head_sha": HEAD}),
                        ("runs.json", runs())):
        write(tmp_path / path, value)
    extra = ["--pr-json", str(tmp_path / "pr.json"), "--readiness-json", str(tmp_path / "readiness.json"),
             "--runs-json", str(tmp_path / "runs.json")]
    assert notify(tmp_path, "ready", *extra) == 0
    assert notify(tmp_path, "ready", *extra) == 0                          # a re-run of the workflow
    (item,) = ob.load(tmp_path / "state" / "notification_outbox.json")["items"]
    assert item["kind"] == "pr_ready" and item["status"] == "delivered" and item["receipt"]
    assert {n: len(c) for n, c in github.comments.items()} == {7: 1, 31: 1}


def test_ready_is_refused_without_readiness_on_the_judged_head(tmp_path, github):
    write(tmp_path / "pr.json", pr())
    write(tmp_path / "readiness.json", {"ready": True, "head_sha": "3" * 40})
    with pytest.raises(SystemExit, match="refusing READY"):
        notify(tmp_path, "ready", "--pr-json", str(tmp_path / "pr.json"),
               "--readiness-json", str(tmp_path / "readiness.json"))
    assert not (tmp_path / "state" / "notification_outbox.json").exists()
    assert github.comments == {}


def test_outbox_summary_cli(tmp_path, capsys):
    box = ob.new_outbox()
    kind, payload = ep.outbox_notification(task(), outcome="intervention", blocker={"what": "x"})
    ob.enqueue(box, kind, task_id="ENG-1", payload=payload, targets=[7], anchor="a", now=0)
    ob.save(tmp_path / "o.json", box)
    assert ob.main(["summary", "--outbox", str(tmp_path / "o.json")]) == 0
    assert json.loads(capsys.readouterr().out) == {"pending": 1, "delivered": 0, "dead": 0}


def test_workflows_route_every_notice_through_the_outbox_and_the_supervisor_retries_it():
    outbox_arg = '--outbox "$(dirname "$STATE_FILE")/notification_outbox.json" --sync-outbox'
    for name, count in (("project-engineering-task.yml", 1), ("project-merge-readiness.yml", 2),
                        ("project-prompt-intake.yml", 1)):
        text = (WORKFLOWS / name).read_text(encoding="utf-8")
        assert len(re.findall(r"engineering_pipeline notify", text)) == text.count(outbox_arg) == count, name
    supervisor = (WORKFLOWS / "cloud-autonomy-supervisor.yml").read_text(encoding="utf-8")
    assert "python -m autonomous_control.notification_outbox dispatch" in supervisor
    assert "--sync" in supervisor and "notification_outbox summary" in supervisor
