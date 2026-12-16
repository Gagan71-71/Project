"""Durable queue semantics: intake spec, priority, dependencies, branch isolation,
task timeout, heartbeat, checkpoint/resume and the hash-chained execution ledger."""
from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import cloud_supervisor as q  # noqa: E402
from autonomous_control import task_spec  # noqa: E402

ENG = {q.ENGINEERING_KIND}


def submission(sid="chatgpt-0001-abcd", prompt="Write docs\n- add a section\n- link it", issue=7):
    s = {"submission_id": sid, "source": "chatgpt-action", "submitted_at": "2026-12-16T02:55:00Z",
         "mode": "engineering", "title": "Docs", "prompt": prompt, "context": [],
         "acceptance_criteria": ["c1"], "base_branch": "main",
         "intake": {"issue_number": issue, "issue_url": None, "submitted_by": "gagan", "repository": "o/r"}}
    s["content_sha256"] = hashlib.sha256(prompt.encode()).hexdigest()
    s["idempotency_key"] = hashlib.sha256(f"o/r\n{sid}".encode()).hexdigest()
    return s


def spec(sid, **over):
    raw = {"schema": task_spec.SPEC_SCHEMA, "id": sid, "objective": f"Objective {sid}",
           "acceptance_criteria": ["it works"]}
    raw.update(over)
    return raw


def fresh():
    return q.initial_state({"schema_version": 1, "queue_id": "t", "tasks": []})


def add_spec(state, sid, now=100, **over):
    sp = task_spec.validate_spec(spec(sid, **over))
    sub = task_spec.submission_from_spec(sp, repository="o/r", submitted_by="gagan",
                                         submitted_at="2026-12-16T00:00:00Z")
    return q.enqueue(state, sub, now=now, spec=spec(sid, **over))


def test_submission_intake_carries_every_required_task_field():
    s = fresh()
    tid = q.enqueue(s, submission(), now=1)["task_id"]
    task = q._find(s, tid)
    for field in ("id", "objective", "scope", "requirements", "acceptance_criteria", "priority",
                  "dependencies", "allowed_paths", "required_checks", "resource_budget", "status"):
        assert field in task, field
    assert task["requirements"] == ["add a section", "link it"]
    assert task["priority"] == "medium" and task["dependencies"] == []
    assert set(task_spec.MANDATORY_CHECKS) <= set(task["required_checks"])
    assert task["max_attempts"] == task["resource_budget"]["max_attempts"] == 2
    assert task["task_spec"]["schema"] == task_spec.SPEC_SCHEMA


@pytest.mark.parametrize("over, message", [
    ({"allowed_paths": [".github/workflows/"]}, "protected"),
    ({"allowed_paths": ["autonomous_control/"]}, "protected"),
    ({"allowed_paths": ["../etc"]}, "invalid"),
    ({"required_checks": ["patch_guard"]}, "mandatory"),
    ({"required_checks": ["patch_guard", "static_checks", "diff_check", "regression_tests", "rm -rf"]}, "names"),
    ({"resource_budget": {"max_attempts": 9}}, "max_attempts"),
    ({"resource_budget": {"shell": 1}}, "unknown"),
    ({"state": "running"}, "queued"),
    ({"priority": "urgent"}, "priority"),
    ({"dependencies": ["self-spec-0001"]}, "itself"),
    ({"acceptance_criteria": []}, "empty"),
])
def test_spec_validation_rejects_unsafe_or_malformed_specs(over, message):
    with pytest.raises(task_spec.SpecRejected, match=message):
        task_spec.validate_spec(spec("self-spec-0001", **over))


def test_changed_files_are_checked_against_the_task_scope():
    task = {"allowed_paths": ["src/pkg/"], "resource_budget": {"max_changed_files": 2, "max_patch_bytes": 10}}
    assert task_spec.check_changed_files(task, ["src/pkg/a.py"], patch_bytes=5) == []
    problems = task_spec.check_changed_files(task, ["src/pkg/a.py", "src/other.py", ".github/x.yml"],
                                             patch_bytes=50)
    assert any("src/other.py" in p for p in problems) and any(".github/x.yml" in p for p in problems)
    assert any("3 files" in p for p in problems) and any("bytes" in p for p in problems)


def test_duplicate_spec_is_suppressed_by_idempotency_key():
    s = fresh()
    first = add_spec(s, "spec-dup-0001")
    again = add_spec(s, "spec-dup-0001")
    assert first["created"] and again["duplicate"] and len(s["tasks"]) == 1


def test_dependencies_gate_claiming_and_unknown_dependencies_are_rejected():
    s = fresh()
    with pytest.raises(ValueError, match="not in the queue"):
        add_spec(s, "child-spec-001", dependencies=["parent-spec-01"])
    parent = add_spec(s, "parent-spec-01")["task_id"]
    child = add_spec(s, "child-spec-001", dependencies=["parent-spec-01"])["task_id"]
    assert q._find(s, child)["dependencies"] == [parent]
    claimed = q.claim_next(s, "1", now=200, kinds=ENG)
    assert claimed["id"] == parent
    q.finish_task(s, parent, "1", success=False, outcome="published", now=210)  # awaiting CI, not done
    assert q.claim_next(s, "2", now=220, kinds=ENG) is None                     # child keeps waiting
    q._find(s, parent)["status"] = "succeeded"
    assert q.claim_next(s, "3", now=230, kinds=ENG)["id"] == child


def test_a_failed_dependency_blocks_its_dependent_instead_of_running_it():
    s = fresh()
    parent = add_spec(s, "parent-spec-02")["task_id"]
    child = add_spec(s, "child-spec-002", dependencies=[parent])["task_id"]
    q.cancel_task(s, parent, "owner cancelled", now=150)
    assert q.claim_next(s, "1", now=200, kinds=ENG) is None
    blocked = q._find(s, child)
    assert blocked["status"] == "blocked" and "ended cancelled" in blocked["blocked_reason"]
    assert blocked["disposition"] == "human_intervention_required"


def test_priority_orders_claims_and_equal_priority_stays_first_in_first_out():
    s = fresh()
    low = add_spec(s, "low-spec-0001", priority="low")["task_id"]
    med1 = add_spec(s, "med-spec-0001")["task_id"]
    crit = add_spec(s, "crit-spec-001", priority="critical")["task_id"]
    med2 = add_spec(s, "med-spec-0002")["task_id"]
    order = []
    for run in range(1, 5):
        claimed = q.claim_next(s, str(run), now=100 + run, kinds=ENG)
        order.append(claimed["id"])
        q.finish_task(s, claimed["id"], str(run), success=False, outcome="published", now=100 + run)
    assert order == [crit, med1, med2, low]


def test_branch_isolation_prevents_two_running_tasks_on_one_branch(monkeypatch):
    monkeypatch.setattr(q, "MAX_RUNNING_ENGINEERING", 5)
    s = fresh()
    # Disjoint path scopes, so only the branch rule is exercised (overlapping scopes are
    # serialised too: test_acceptance_simulations.py::test_cl09_overlapping_paths_are_serialised).
    a = add_spec(s, "branch-spec-01", allowed_paths=["src/"])["task_id"]
    b = add_spec(s, "branch-spec-02", allowed_paths=["docs/"])["task_id"]
    q._find(s, b)["branch"] = q._find(s, a)["branch"]
    assert q.claim_next(s, "1", now=100, kinds=ENG)["id"] == a
    assert q.claim_next(s, "2", now=101, kinds=ENG) is None
    q._find(s, b)["branch"] = "project/task-other"
    assert q.claim_next(s, "3", now=102, kinds=ENG)["id"] == b


def test_task_timeout_caps_the_lease_and_heartbeat_cannot_pass_it():
    s = fresh()
    tid = add_spec(s, "timeout-spec-1", resource_budget={"max_runtime_seconds": 600})["task_id"]
    q.claim_next(s, "11", now=1000, kinds=ENG, lease_seconds=7200)
    lease = q._find(s, tid)["lease"]
    assert lease["timeout_at"] == 1600 and lease["expires_at"] == 1600
    s2 = fresh()
    tid2 = add_spec(s2, "timeout-spec-2", resource_budget={"max_runtime_seconds": 3600})["task_id"]
    q.claim_next(s2, "12", now=1000, kinds=ENG, lease_seconds=300)
    assert q.heartbeat(s2, tid2, "12", extend_seconds=900, now=1200) == 2100
    assert q.heartbeat(s2, tid2, "12", extend_seconds=99999, now=2000) == 4600   # capped at timeout
    with pytest.raises(ValueError, match="belong"):
        q.heartbeat(s2, tid2, "99", now=2001)
    q.recover_expired_leases(s2, 4600)
    task = q._find(s2, tid2)
    assert task["status"] == "retrying" and "timeout" in task["last_error"]
    assert task["history"][-1]["event"] == "lease_expired"
    assert task["history"][-1]["detail"].endswith("task timeout reached")


def test_interruption_resumes_from_checkpoint_but_a_failed_attempt_restarts(tmp_path):
    path = tmp_path / "queue.json"
    s = fresh()
    tid = add_spec(s, "resume-spec-01")["task_id"]
    q.claim_next(s, "21", now=100, kinds=ENG, lease_seconds=300)
    q.checkpoint(s, tid, "21", "bundle", now=110)
    q.checkpoint(s, tid, "21", "implement", digest="c" * 64, now=120)
    with pytest.raises(ValueError, match="order"):
        q.checkpoint(s, tid, "21", "bundle", now=121)
    q.save(path, s)                                   # runner dies here; state is durable
    s = q.load(path)
    assert q.claim_next(s, "22", now=500, kinds=ENG)["attempts"] == 2   # expired lease recovered
    point = q.resume_point(q._find(s, tid))
    assert point["completed"] == ["bundle", "implement"] and point["next_step"] == "guard"
    assert point["digests"]["implement"] == "c" * 64
    q.finish_task(s, tid, "22", success=False, error="tests failed", now=510)
    assert q.resume_point(q._find(s, tid))["next_step"] == "bundle"


def test_attempts_are_bounded_by_the_task_budget():
    s = fresh()
    tid = add_spec(s, "attempt-spec-1", resource_budget={"max_attempts": 1})["task_id"]
    q.claim_next(s, "1", now=100, kinds=ENG)
    q.finish_task(s, tid, "1", success=False, error="boom", now=110)
    assert q._find(s, tid)["status"] == "failed"
    assert q.claim_next(s, "2", now=120, kinds=ENG) is None


def test_execution_ledger_is_hash_chained_and_detects_tampering():
    s = fresh()
    tid = add_spec(s, "ledger-spec-01")["task_id"]
    q.claim_next(s, "31", now=100, kinds=ENG)
    q.checkpoint(s, tid, "31", "bundle", now=101)
    q.finish_task(s, tid, "31", success=False, outcome="published", now=102)
    events = [e["event"] for e in s["execution_ledger"]]
    assert events == ["enqueued", "claimed", "checkpoint", "finished"]
    assert all(e["task_id"] == tid for e in s["execution_ledger"])
    assert q.verify_execution_ledger(s) == []
    tampered = copy.deepcopy(s)
    tampered["execution_ledger"][1]["detail"] = "rewritten"
    assert q.verify_execution_ledger(tampered)
    dropped = copy.deepcopy(s)
    del dropped["execution_ledger"][1]
    assert q.verify_execution_ledger(dropped)


def test_execution_ledger_stays_bounded_and_verifiable(monkeypatch):
    monkeypatch.setattr(q, "MAX_EXECUTION_LEDGER", 5)
    s = fresh()
    for i in range(4):
        add_spec(s, f"bounded-spec-{i:02d}", now=100 + i)
    tid = s["tasks"][0]["id"]
    q.claim_next(s, "1", now=200, kinds=ENG)
    for step in ("bundle", "implement", "guard"):
        q.checkpoint(s, tid, "1", step, now=201)
    assert len(s["execution_ledger"]) == 5 and s["execution_ledger"][0]["seq"] == 4
    assert q.verify_execution_ledger(s) == []


def test_cli_checkpoint_heartbeat_and_verify_ledger(tmp_path, capsys):
    path = tmp_path / "queue.json"
    s = fresh()
    tid = add_spec(s, "cli-spec-0001", now=int(__import__("time").time()))["task_id"]
    q.claim_next(s, "41", kinds=ENG, lease_seconds=600)
    q.save(path, s)
    assert q.main(["checkpoint", "--state", str(path), "--task-id", tid, "--run-id", "41",
                   "--step", "bundle"]) == 0
    assert q.main(["heartbeat", "--state", str(path), "--task-id", tid, "--run-id", "41",
                   "--lease-seconds", "900"]) == 0
    assert q.main(["verify-ledger", "--state", str(path)]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert json.loads(out[-1]) == {"intact": True, "problems": []}


def test_reevaluation_after_a_new_pr_head_discards_old_checkpoints():
    s = fresh()
    tid = add_spec(s, "reeval-spec-01")["task_id"]
    q.claim_next(s, "51", now=100, kinds=ENG)
    q.checkpoint(s, tid, "51", "judge", now=101)
    q.update_task(s, tid, "51", {"pr_number": 3, "head_sha": "a" * 40}, now=102)
    q.finish_task(s, tid, "51", success=False, outcome="published", now=103)
    assert q.request_reevaluation(s, tid, "new commit", head_sha="b" * 40, now=104)
    assert q.resume_point(q._find(s, tid))["next_step"] == "bundle"
