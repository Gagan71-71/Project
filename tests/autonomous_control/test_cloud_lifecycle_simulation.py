"""Deterministic end-to-end simulation of the cloud engineering path, with the Mac offline.

intake -> durable queue -> lease -> fake worker -> deterministic checks -> review
(fake Claude unavailable -> fake Ollama reviewer) -> draft-PR record -> merge
readiness on the exact PR head -> notification outbox -> confirmed delivery.

The Mac Ollama gateway is marked unavailable: its client and the local Ollama call
are replaced by functions that fail the test if touched, and every outbound socket
connection is refused. The fake Ollama reviewer is an injected callable standing in
for whatever Ollama review endpoint is reachable; it is not the Mac gateway. No
live provider, GitHub or model is contacted, and nothing here claims a live result.
"""
from __future__ import annotations

import hashlib
import json
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import cloud_lifecycle as life  # noqa: E402
from autonomous_control import cloud_supervisor as queue  # noqa: E402
from autonomous_control import gateway_client, ollama_gateway  # noqa: E402
from autonomous_control import notification_outbox as outbox_mod  # noqa: E402
from autonomous_control import prompt_intake, review_judge  # noqa: E402

REPO = "Gagan71-71/Project"
NOW = datetime(2026, 12, 16, 3, 0, tzinfo=timezone.utc)
T0 = int(NOW.timestamp())
BASE_SHA = "1" * 40
HEAD_SHA = "2" * 40
REQUIRED_CI = ["Research Workspace CI", "Browser E2E"]


@pytest.fixture(autouse=True)
def mac_offline(monkeypatch):
    """The Mac gateway is unavailable; touching it (or the network) fails the test."""
    def mac_called(*args, **kwargs):
        raise AssertionError("the cloud path must not call the Mac Ollama gateway")

    def no_network(*args, **kwargs):
        raise AssertionError("no network access is allowed in the simulation")

    monkeypatch.setattr(gateway_client, "call_gateway", mac_called)
    monkeypatch.setattr(ollama_gateway, "ollama_chat", mac_called)
    monkeypatch.setattr(ollama_gateway, "ollama_tags", mac_called)
    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.delenv("OLLAMA_GATEWAY_URL", raising=False)
    monkeypatch.delenv("OLLAMA_GATEWAY_TOKEN", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)


def intake_issue(number=7, sid="chatgpt-sim-0001"):
    submission = {"schema": prompt_intake.SUBMISSION_SCHEMA, "submission_id": sid,
                  "submitted_at": "2026-12-16T02:55:00Z", "source": "chatgpt-action",
                  "title": "Add a docs page for the search CLI",
                  "prompt": "Write a short docs page.\n- explain the search command\n- give one example",
                  "acceptance_criteria": ["docs/search-cli.md exists", "it shows one example"],
                  "base_branch": "main", "mode": "engineering"}
    body = "From ChatGPT\n\n```project-submission\n" + json.dumps(submission) + "\n```\n"
    return {"number": number, "title": "[project-task] Add a docs page for the search CLI", "body": body,
            "created_at": "2026-12-16T02:56:00Z", "html_url": f"https://github.com/{REPO}/issues/{number}",
            "author_association": "OWNER", "user": {"login": "gagan", "type": "User"}}


def enqueue_from_issue(state, issue):
    submission = prompt_intake.parse_issue(issue, allowed_logins={"gagan"}, repository=REPO, now=NOW)
    cls = prompt_intake.classify(submission)
    criteria = prompt_intake.derive_acceptance_criteria(submission)
    return queue.enqueue(state, submission, now=T0, classification=cls, acceptance_criteria=criteria)


class FakeWorker:
    """Deterministic coding worker with a durable artifact store (survives restarts)."""

    def __init__(self, store: dict):
        self.store = store
        self.implement_calls = 0

    def resolve_base_sha(self, task):
        return BASE_SHA

    def bundle(self, task):
        return f"task {task['id']}: {task['objective']}"

    def implement(self, task):
        self.implement_calls += 1
        diff = "+# Search CLI\n+\n+Run `search --query x`.\n"
        patch = {"diff": diff, "changed_files": ["docs/search-cli.md"],
                 "patch_sha256": hashlib.sha256(diff.encode()).hexdigest()}
        self.store[patch["patch_sha256"]] = patch
        return patch

    def load_patch(self, digest):
        return self.store[digest]

    def store_log(self, log):
        self.store[hashlib.sha256(log).hexdigest()] = log

    def load_log(self, digest):
        return self.store[digest]


class Checks:
    def __init__(self, interrupt_at=None, fail=None):
        self.calls: list[str] = []
        self.interrupt_at, self.fail = interrupt_at, fail

    def __call__(self, name, patch):
        self.calls.append(name)
        if name == self.interrupt_at:
            self.interrupt_at = None
            raise life.WorkerInterrupted(f"runner cancelled during {name}")
        status = "failed" if name == self.fail else "passed"
        return {"status": status, "log": f"{name}: {status} for {patch['patch_sha256'][:12]}".encode()}


def claude_unavailable(request):
    raise review_judge.BackendAuthFailed("Claude subscription credential unavailable in this environment")


def fake_ollama(request):
    """A reachable Ollama reviewer answering in judge_policy's verdict contract."""
    return {"schema_version": 1, "task_id": request["task_id"], "base_sha": request["source_sha"],
            "patch_sha256": request["patch_sha256"], "verdict": "ready_for_merge", "confidence": "high",
            "criteria": [{"criterion": c, "satisfied": True, "evidence_refs": ["E-regression_tests"]}
                         for c in request["acceptance_criteria"]],
            "findings": [], "rejected_claims": [],
            "reasons": "Docs-only change satisfies both criteria; the regression log is recorded.",
            "reviewed_files": request["changed_files"],
            "security_review": "Documentation only; no code, secrets or network access change.",
            "unrelated_impact": False}


def ollama_unavailable(request):
    raise review_judge.BackendUnavailable("Mac gateway offline")


class Publisher:
    def __init__(self):
        self.prs = []

    def __call__(self, task, patch):
        pr = {"number": 31, "url": f"https://github.com/{REPO}/pull/31", "draft": True, "head_sha": HEAD_SHA,
              "branch": task["branch"], "patch_sha256": patch["patch_sha256"]}
        self.prs.append(pr)
        return pr


def ci_runs(conclusion="success"):
    return [{"name": n, "head_sha": HEAD_SHA, "status": "completed", "conclusion": conclusion, "id": i,
             "created_at": "2026-12-16T03:30:00Z"} for i, n in enumerate(REQUIRED_CI, 1)]


def pr_view():
    return {"number": 31, "html_url": f"https://github.com/{REPO}/pull/31", "state": "open", "merged": False,
            "draft": True, "head": {"sha": HEAD_SHA}}


def run(state, run_id, now, worker, checks, backends, publisher, outbox, lease=1800):
    return life.run_engineering_once(state, run_id, now=now, worker=worker, run_check=checks,
                                     review_backends=backends, publish_draft_pr=publisher, outbox=outbox,
                                     lease_seconds=lease)


def test_ordinary_task_goes_from_intake_to_notification_without_the_mac(tmp_path):
    state = queue.initial_state(json.loads((ROOT / "autonomous_control/cloud_task_queue.seed.json").read_text()))
    created = enqueue_from_issue(state, intake_issue())
    assert created["created"]
    assert enqueue_from_issue(state, intake_issue())["duplicate"]          # redelivered issue event

    worker, checks, publisher, outbox = FakeWorker({}), Checks(), Publisher(), outbox_mod.new_outbox()
    result = run(state, "1001", T0 + 60, worker, checks, [("claude", claude_unavailable), ("ollama", fake_ollama)],
                 publisher, outbox)
    assert result["status"] == "awaiting_ci" and result["reviewer"] == "ollama"
    task = queue._find(state, created["task_id"])
    assert task["status"] == "awaiting_ci" and task["pr_url"].endswith("/pull/31")
    assert task["base_sha"] == BASE_SHA and task["head_sha"] == HEAD_SHA
    assert [a["status"] for a in task["judge"]["attempts"]] == ["auth_failed", "ok"]
    assert publisher.prs[0]["draft"] is True
    assert checks.calls == ["diff_check", "static_checks", "regression_tests"]
    assert queue.resume_point(task)["completed"] == ["bundle", "implement", "guard", "static_checks",
                                                     "regression_tests", "judge", "publish"]
    assert outbox["items"] == []                                           # nothing to announce yet

    readiness = life.settle_after_ci(state, task["id"], pr=pr_view(), runs=ci_runs(), required_workflows=REQUIRED_CI,
                                     outbox=outbox, now=T0 + 3600)
    assert readiness["ready"] is True
    assert queue._find(state, task["id"])["status"] == "succeeded"
    (note,) = outbox["items"]
    assert note["kind"] == "pr_ready" and note["targets"] == [7, 31]
    payload = note["payload"]
    assert payload["source_sha"] == HEAD_SHA and payload["merge_recommendation"] == "human_review_recommended"
    assert "reviewed by ollama" in " ".join(payload["limits"])

    delivered = []
    report = outbox_mod.dispatch(outbox, lambda item, body: delivered.append(body) or
                                 {"confirmed": True, "receipt": "issuecomment-1"}, now=T0 + 3700)
    assert report[0]["status"] == "delivered" and "DRAFT PR READY FOR REVIEW" in delivered[0]
    assert queue.verify_execution_ledger(state) == []
    events = [e["event"] for e in state["execution_ledger"] if e["task_id"] == task["id"]]
    assert events[0] == "enqueued" and events[-1] == "readiness" and "claimed" in events


def test_interrupted_worker_resumes_from_its_checkpoint_after_restart(tmp_path):
    path = tmp_path / "queue.json"
    state = queue.initial_state({"schema_version": 1, "queue_id": "sim", "tasks": []})
    task_id = enqueue_from_issue(state, intake_issue())["task_id"]
    store: dict = {}
    worker, checks, publisher, outbox = FakeWorker(store), Checks(interrupt_at="regression_tests"), Publisher(), \
        outbox_mod.new_outbox()
    backends = [("claude", claude_unavailable), ("ollama", fake_ollama)]
    with pytest.raises(life.WorkerInterrupted):
        run(state, "2001", T0, worker, checks, backends, publisher, outbox)
    queue.save(path, state)                                                  # what survived the crash

    restarted = queue.load(path)
    assert queue._find(restarted, task_id)["status"] == "running"
    assert run(restarted, "2002", T0 + 60, worker, checks, backends, publisher, outbox)["status"] == "idle"
    resumed = run(restarted, "2003", T0 + 1801, FakeWorker(store), checks,
                  backends, publisher, outbox)
    assert resumed["status"] == "awaiting_ci"
    task = queue._find(restarted, task_id)
    assert task["attempts"] == 2 and worker.implement_calls == 1             # the patch was not rewritten
    assert checks.calls == ["diff_check", "static_checks", "regression_tests",   # first run, interrupted
                            "diff_check", "regression_tests"]                    # resume skips static_checks
    assert any(h["event"] == "lease_expired" for h in task["history"])
    assert queue.verify_execution_ledger(restarted) == []


def test_no_reviewer_reachable_means_human_intervention_not_a_pass():
    state = queue.initial_state({"schema_version": 1, "queue_id": "sim", "tasks": []})
    task_id = enqueue_from_issue(state, intake_issue())["task_id"]
    outbox, publisher = outbox_mod.new_outbox(), Publisher()
    result = run(state, "3001", T0, FakeWorker({}), Checks(),
                 [("claude", claude_unavailable), ("ollama", ollama_unavailable)], publisher, outbox)
    assert result == {"status": "blocked", "task_id": task_id, "reason": "review_unavailable"}
    task = queue._find(state, task_id)
    assert task["status"] == "blocked" and task["judge"]["approved"] is False
    assert task["judge"]["review_status"] == review_judge.REVIEW_UNAVAILABLE
    assert publisher.prs == []                                               # nothing published
    (note,) = outbox["items"]
    assert note["kind"] == "human_intervention" and "CLAUDE_CODE_OAUTH_TOKEN" in note["payload"]["exact_need"]


def test_failed_checks_retry_then_end_as_terminal_failure():
    state = queue.initial_state({"schema_version": 1, "queue_id": "sim", "tasks": []})
    task_id = enqueue_from_issue(state, intake_issue())["task_id"]
    outbox = outbox_mod.new_outbox()
    backends = [("claude", claude_unavailable), ("ollama", fake_ollama)]
    first = run(state, "4001", T0, FakeWorker({}), Checks(fail="regression_tests"), backends, Publisher(), outbox)
    assert first["status"] == "retrying" and outbox["items"] == []
    second = run(state, "4002", T0 + 10, FakeWorker({}), Checks(fail="regression_tests"), backends, Publisher(), outbox)
    assert second["status"] == "failed"
    assert queue._find(state, task_id)["disposition"] == "failed"
    assert [i["kind"] for i in outbox["items"]] == ["terminal_failure"]


def test_failed_ci_on_the_pr_head_asks_for_a_human():
    state = queue.initial_state({"schema_version": 1, "queue_id": "sim", "tasks": []})
    task_id = enqueue_from_issue(state, intake_issue())["task_id"]
    outbox = outbox_mod.new_outbox()
    run(state, "5001", T0, FakeWorker({}), Checks(), [("claude", None), ("ollama", fake_ollama)], Publisher(), outbox)
    readiness = life.settle_after_ci(state, task_id, pr=pr_view(), runs=ci_runs("failure"),
                                     required_workflows=REQUIRED_CI, outbox=outbox, now=T0 + 100)
    assert readiness["ready"] is False
    assert [i["kind"] for i in outbox["items"]] == ["human_intervention"]
    assert queue._find(state, task_id)["status"] == "blocked"
