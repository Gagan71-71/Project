"""Durable engineering queue (schema v2): persistence, leases, retries, cancel, recovery, re-evaluation."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import cloud_supervisor as q  # noqa: E402

SHA_A, SHA_B = "a" * 40, "b" * 40


def submission(sid="chatgpt-0001-abcd", prompt="Write docs", issue=7, mode="engineering"):
    s = {"submission_id": sid, "source": "chatgpt-action", "submitted_at": "2026-12-16T02:55:00Z",
         "mode": mode, "title": "Docs", "prompt": prompt, "context": [], "acceptance_criteria": ["c1"],
         "base_branch": "main", "intake": {"issue_number": issue, "issue_url": None,
                                           "submitted_by": "gagan", "repository": "o/r"}}
    s["content_sha256"] = hashlib.sha256(prompt.encode()).hexdigest()
    s["idempotency_key"] = hashlib.sha256(f"o/r\n{sid}".encode()).hexdigest()
    return s


def fresh():
    return q.initial_state({"schema_version": 1, "queue_id": "t", "tasks": [
        {"id": "CLOUD-001", "kind": "contract_ci", "status": "queued", "max_attempts": 2}]})


def enqueue(state, **kw):
    return q.enqueue(state, submission(**kw), now=100,
                     classification={"classification": "documentation", "risk": "low"})


def test_v1_state_upgrades_and_persists_round_trip(tmp_path):
    path = tmp_path / "queue.json"
    v1 = {"schema_version": 1, "queue_id": "t", "revision": 6, "tasks": [
        {"id": "CLOUD-001", "kind": "contract_ci", "title": "x", "status": "succeeded", "attempts": 1,
         "max_attempts": 2, "lease": None, "last_error": None, "updated_at": 1, "blocked_reason": None,
         "history": []}]}
    path.write_text(json.dumps(v1))
    state = q.load(path)
    assert state["schema_version"] == 2 and state["revision"] == 6
    enqueue(state)
    q.save(path, state)
    again = q.load(path)
    assert [t["id"] for t in again["tasks"]][1].startswith("ENG-")
    assert again["tasks"][1]["status"] == "queued"


def test_enqueue_is_idempotent_and_rejects_reused_ids_with_new_content():
    s = fresh()
    first = enqueue(s)
    assert first["created"] and not first["duplicate"]
    assert enqueue(s)["duplicate"] and len(s["tasks"]) == 2
    with pytest.raises(ValueError, match="reused"):
        enqueue(s, prompt="different text")
    dup = enqueue(s, sid="chatgpt-0002-efgh", issue=8)
    assert dup["duplicate"] and dup["task_id"] == first["task_id"]


def test_queue_is_bounded():
    s = fresh()
    for i in range(q.MAX_ACTIVE_ENGINEERING):
        enqueue(s, sid=f"chatgpt-{i:04d}-abcd", prompt=f"p{i}", issue=10 + i)
    with pytest.raises(ValueError, match="full"):
        enqueue(s, sid="chatgpt-9999-abcd", prompt="overflow", issue=999)


def test_fixed_supervisor_never_claims_engineering_and_vice_versa():
    s = fresh(); enqueue(s)
    first = q.claim_next(s, "1", now=200)
    assert first["id"] == "CLOUD-001"
    assert q.claim_next(s, "2", now=200) is None          # default kinds exclude engineering
    assert q.has_queued(s) is False                       # supervisor would not self-dispatch
    assert q.has_queued(s, [q.ENGINEERING_KIND]) is True
    eng = q.claim_next(s, "3", now=200, kinds=[q.ENGINEERING_KIND])
    assert eng["id"].startswith("ENG-")


def test_only_one_engineering_task_runs_at_a_time():
    s = fresh(); enqueue(s); enqueue(s, sid="chatgpt-0002-efgh", prompt="other", issue=8)
    assert q.claim_next(s, "1", now=200, kinds=[q.ENGINEERING_KIND])
    assert q.claim_next(s, "2", now=200, kinds=[q.ENGINEERING_KIND]) is None


def test_leases_bind_updates_and_finish_to_one_run():
    s = fresh(); tid = enqueue(s)["task_id"]
    q.claim_next(s, "11", now=200, kinds=[q.ENGINEERING_KIND])
    with pytest.raises(ValueError, match="lease"):
        q.update_task(s, tid, "12", {"phase": "implementing"})
    with pytest.raises(ValueError, match="not updatable"):
        q.update_task(s, tid, "11", {"status": "succeeded"})
    q.update_task(s, tid, "11", {"phase": "implementing", "base_sha": SHA_A})
    with pytest.raises(ValueError, match="only through merge-readiness"):
        q.finish_task(s, tid, "11", success=True, outcome="succeeded")


def test_bounded_retries_then_failure_and_tasks_never_disappear():
    s = fresh(); tid = enqueue(s)["task_id"]
    for run in ("1", "2"):
        q.claim_next(s, run, now=200, kinds=[q.ENGINEERING_KIND])
        q.finish_task(s, tid, run, success=False, outcome="retry", error="tests failed", now=210)
    task = q._find(s, tid)
    assert task["status"] == "failed" and task["attempts"] == 2
    assert q.claim_next(s, "3", now=300, kinds=[q.ENGINEERING_KIND]) is None
    assert any(h["event"] == "finished" for h in task["history"])


def test_expired_lease_is_recovered_and_charged():
    s = fresh(); tid = enqueue(s)["task_id"]
    q.claim_next(s, "1", now=200, kinds=[q.ENGINEERING_KIND], lease_seconds=60)
    again = q.claim_next(s, "2", now=1000, kinds=[q.ENGINEERING_KIND])
    task = q._find(s, tid)
    assert again["id"] == tid and task["attempts"] == 2 and task["lease"]["run_id"] == "2"
    assert any(h["event"] == "lease_expired" for h in task["history"])
    with pytest.raises(ValueError):
        q.finish_task(s, tid, "1", success=False, outcome="retry")  # the dead run cannot write


def test_cancel_wins_over_a_running_worker():
    s = fresh(); tid = enqueue(s)["task_id"]
    q.claim_next(s, "1", now=200, kinds=[q.ENGINEERING_KIND])
    assert q.cancel_task(s, tid, "owner closed the issue", now=210)
    assert q._find(s, tid)["status"] == "cancelled"
    with pytest.raises(ValueError):
        q.finish_task(s, tid, "1", success=False, outcome="published")
    assert q.cancel_task(s, tid, "again") is False


def _published(s):
    tid = enqueue(s)["task_id"]
    q.claim_next(s, "1", now=200, kinds=[q.ENGINEERING_KIND])
    q.update_task(s, tid, "1", {"pr_number": 42, "head_sha": SHA_A, "patch_sha256": "c" * 64,
                                "judge": {"approved": True, "accepted_verdict": "ready_for_merge",
                                          "patch_sha256": "c" * 64}})
    q.finish_task(s, tid, "1", success=True, outcome="published", now=220)
    return tid


def test_readiness_is_bound_to_the_judged_head():
    s = fresh(); tid = _published(s)
    assert q._find(s, tid)["status"] == "awaiting_ci"
    with pytest.raises(ValueError, match="exact judged head"):
        q.complete_readiness(s, tid, ready=True, reason="ci green", head_sha=SHA_B)
    q.complete_readiness(s, tid, ready=True, reason="ci green", head_sha=SHA_A)
    task = q._find(s, tid)
    assert task["status"] == "succeeded" and task["disposition"] == "ready_for_merge"


def test_new_commit_invalidates_verdict_and_reevaluation_is_bounded():
    s = fresh(); tid = _published(s)
    assert q.request_reevaluation(s, tid, "new commit", head_sha=SHA_B)
    task = q._find(s, tid)
    assert task["status"] == "queued" and task["phase"] == "reevaluate" and task["head_sha"] == SHA_B
    assert task["judge"]["invalidated"] is True
    assert q.claim_next(s, "5", now=300, kinds=[q.ENGINEERING_KIND])["id"] == tid
    assert q._find(s, tid)["phase"] == "reevaluate"
    q.finish_task(s, tid, "5", success=True, outcome="published", now=310)
    assert q.request_reevaluation(s, tid, "another", head_sha="d" * 40)
    q.claim_next(s, "6", now=400, kinds=[q.ENGINEERING_KIND])
    q.finish_task(s, tid, "6", success=True, outcome="published", now=410)
    assert q.request_reevaluation(s, tid, "third", head_sha="e" * 40)
    task = q._find(s, tid)
    assert task["status"] == "blocked" and task["disposition"] == "human_intervention_required"


def test_blocked_readiness_stores_blocker_and_notifications_dedup():
    s = fresh(); tid = _published(s)
    q.complete_readiness(s, tid, ready=False, reason="CI failed", head_sha=SHA_A,
                         blocker={"what": "CI failed", "error": "x"})
    task = q._find(s, tid)
    assert task["status"] == "blocked" and task["blocker"]["what"] == "CI failed"
    key = "f" * 64
    assert q.record_notification(s, tid, key=key, status="failed")
    assert q.record_notification(s, tid, key=key, status="delivered")
    assert q.record_notification(s, tid, key=key, status="delivered") is False
    assert task["notification"]["attempts"] == 2


def test_cli_cancel_by_issue_and_get(tmp_path):
    path = tmp_path / "queue.json"
    s = fresh(); tid = enqueue(s)["task_id"]; q.save(path, s)
    run = lambda *a: subprocess.run([sys.executable, "-m", "autonomous_control.cloud_supervisor", *a,
                                     "--state", str(path)], cwd=ROOT, capture_output=True, text=True, check=True)
    out = json.loads(run("cancel", "--issue", "7", "--error", "closed").stdout)
    assert out == {"cancelled": True, "task_id": tid}
    assert json.loads(run("get", "--task-id", tid).stdout)["status"] == "cancelled"
    assert json.loads(run("cancel", "--issue", "99").stdout)["cancelled"] is False
