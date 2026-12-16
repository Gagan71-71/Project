"""Queue acceptance simulations: AI-03, CL-03, CL-04, CL-05, CL-06, CL-07, CL-09.

All offline: a local bare git repository stands in for the ``autonomous-state``
branch, and capabilities are passed in rather than probed.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from autonomous_control import capability_routing as routing  # noqa: E402
from autonomous_control import cloud_supervisor as q  # noqa: E402
from autonomous_control import event_ledger as el  # noqa: E402
from autonomous_control import event_triage as et  # noqa: E402
from autonomous_control import state_sync, task_spec  # noqa: E402
import test_project_state_sync as sync_helpers  # noqa: E402

ENG = {q.ENGINEERING_KIND}


def fresh(tasks=()):
    return q.initial_state({"schema_version": 1, "queue_id": "t", "tasks": list(tasks)})


def submission(sid, prompt, issue=1):
    s = {"submission_id": sid, "source": "chatgpt-action", "submitted_at": "2026-12-16T02:55:00Z",
         "mode": "engineering", "title": sid, "prompt": prompt, "context": [],
         "acceptance_criteria": ["c1"], "base_branch": "main",
         "intake": {"issue_number": issue, "issue_url": None, "submitted_by": "gagan", "repository": "o/r"}}
    s["content_sha256"] = hashlib.sha256(prompt.encode()).hexdigest()
    s["idempotency_key"] = hashlib.sha256(f"o/r\n{sid}".encode()).hexdigest()
    return s


def add_spec(state, sid, now=100, **over):
    raw = {"schema": task_spec.SPEC_SCHEMA, "id": sid, "objective": f"Objective {sid}",
           "acceptance_criteria": ["it works"]} | over
    sub = task_spec.submission_from_spec(task_spec.validate_spec(dict(raw)), repository="o/r",
                                         submitted_by="gagan", submitted_at="2026-12-16T00:00:00Z")
    return q.enqueue(state, sub, now=now, spec=raw)["task_id"]


def deliver(state, task_id, pr_number, now):
    """Drive a task to delivered (succeeded) the way the lifecycle does."""
    assert q.claim_next(state, "1", now=now, kinds=ENG)["id"] == task_id
    q.finish_task(state, task_id, "1", success=True, outcome="published", now=now + 1)
    task = q._find(state, task_id)
    task["pr_number"], task["head_sha"] = pr_number, "c" * 40
    q.complete_readiness(state, task_id, ready=True, reason="checks passed", head_sha="c" * 40, now=now + 2)


# ---------------------------------------------------------------- AI-03
def test_ai03_backlog_reconciliation_queues_only_undelivered_work():
    state = fresh()
    backlog = [f"Backlog item {n}: tighten module {n}" for n in range(5)]
    first = [q.enqueue(state, submission(f"backlog-{n:04d}-a", p, issue=n), now=10 + n)["task_id"]
             for n, p in enumerate(backlog)]
    deliver(state, first[0], 301, now=100)
    deliver(state, first[1], 302, now=200)
    q.claim_next(state, "2", now=300, kinds=ENG)
    q.finish_task(state, first[2], "2", success=False, outcome="failed", error="checks failed", now=301)

    # The same backlog is submitted again (new submission ids, e.g. a re-run of the importer).
    again = [q.enqueue(state, submission(f"backlog-{n:04d}-b", p, issue=50 + n), now=400 + n)
             for n, p in enumerate(backlog)]
    assert [r["created"] for r in again] == [False, False, True, False, False]
    assert again[0]["reason"] == "already delivered (PR #301)" and again[1]["reason"] == "already delivered (PR #302)"
    assert again[3]["reason"] == again[4]["reason"] == "same content"   # still queued: not duplicated
    # Exactly one new task: the failed item, which may be retried.
    engineering = [t for t in state["tasks"] if t["kind"] == q.ENGINEERING_KIND]
    assert len(engineering) == 6 and again[2]["task_id"] not in first
    assert not q.verify_execution_ledger(state)


# ---------------------------------------------------------------- CL-03
def test_cl03_concurrent_workers_on_the_state_branch_claim_one_task_once(tmp_path, monkeypatch):
    remote, seed = sync_helpers.setup_remote(tmp_path)
    clones = [sync_helpers.make_clone(tmp_path, n, remote) for n in ("a", "b")]
    files = []
    for name, clone in zip(("a", "b"), clones):
        monkeypatch.chdir(clone)
        files.append(state_sync.prepare_worktree(tmp_path / f"w{name}", seed))
    barrier = threading.Barrier(2, timeout=30)
    results, errors = {}, []

    def worker(index):
        first = {"call": True}

        def op(state):
            if first.pop("call", False):
                barrier.wait()                 # both workers read the same base revision
            return q.claim_next(state, str(1000 + index), now=50)

        try:
            results[index] = state_sync.mutate_state(files[index], op, message=f"claim {index}",
                                                     sleep=lambda s: None)
        except Exception as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors
    claims = [r for r in results.values() if r]
    assert len(claims) == 1 and claims[0]["id"] == "CLOUD-001"     # the loser re-read and found nothing
    final = tmp_path / "check"
    subprocess.run(["git", "clone", "-q", "-b", state_sync.STATE_BRANCH, str(remote), str(final)], check=True)
    state = json.loads((final / "autonomous_control/runtime/queue.json").read_text())
    task = state["tasks"][0]
    assert task["status"] == "running" and task["attempts"] == 1
    assert [h["event"] for h in task["history"]].count("claimed") == 1
    assert not q.verify_execution_ledger(state)


def test_cl03_concurrent_consumers_of_one_event_produce_one_triage(tmp_path):
    ledger = el.LocalEventLedger(tmp_path / "ledger")
    event = {"schema_version": 1, "event_id": "Gagan71-71/Project:555:1", "source_event": "workflow_run",
             "repository": "Gagan71-71/Project", "workflow_name": "Research Workspace CI",
             "workflow_path": ".github/workflows/research-workspace-ci.yml", "run_id": 555, "run_attempt": 1,
             "status": "completed", "conclusion": "failure", "head_branch": "main", "head_sha": "a" * 40,
             "html_url": "https://github.com/Gagan71-71/Project/actions/runs/555",
             "completed_at": "2026-12-13T12:00:00Z"}
    barrier = threading.Barrier(6, timeout=30)
    statuses = []

    def consume(n):
        barrier.wait()
        statuses.append(et.triage_event(ledger, dict(event), log_text="ERROR: No matching distribution found",
                                        run_key=str(n), now=10)["status"])

    threads = [threading.Thread(target=consume, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(statuses) == ["replay_ignored"] * 5 + ["triaged"]
    assert len(list((ledger.root / "records").glob("*.json"))) == 1


# ---------------------------------------------------------------- CL-04
def test_cl04_dependency_chain_runs_strictly_in_order():
    state = fresh()
    a = add_spec(state, "chain-a-0001", priority="low", allowed_paths=["docs/a/"])
    b = add_spec(state, "chain-b-0001", priority="high", dependencies=["chain-a-0001"], allowed_paths=["docs/b/"])
    c = add_spec(state, "chain-c-0001", priority="critical", dependencies=["chain-b-0001"],
                 allowed_paths=["docs/c/"])
    order = []
    for now in range(100, 1000, 100):
        claimed = q.claim_next(state, "7", now=now, kinds=ENG)
        if claimed is None:
            break
        order.append(claimed["id"])
        q.finish_task(state, claimed["id"], "7", success=True, outcome="published", now=now + 1)
        q._find(state, claimed["id"])["head_sha"] = "c" * 40
        q.complete_readiness(state, claimed["id"], ready=True, reason="ok", head_sha="c" * 40, now=now + 2)
    # Higher priority never jumps an unmet dependency.
    assert order == [a, b, c]


# ---------------------------------------------------------------- CL-05
def test_cl05_budgets_bound_attempts_and_runtime():
    state = fresh()
    tid = add_spec(state, "budget-0001", resource_budget={"max_attempts": 1, "max_runtime_seconds": 600})
    q.claim_next(state, "3", now=1000, kinds=ENG)
    task = q._find(state, tid)
    assert task["lease"]["timeout_at"] == 1600 and task["lease"]["expires_at"] <= 1600
    # The runtime budget expires the lease; the single attempt is spent, so the task fails instead of looping.
    assert q.claim_next(state, "4", now=1601, kinds=ENG) is None
    assert task["status"] == "failed" and task["attempts"] == 1
    assert "max_runtime_seconds" in task["last_error"]


# ---------------------------------------------------------------- CL-06 / CL-07
@pytest.mark.parametrize("task,available,decision,worker", [
    ({}, {"cloud"}, "run", "cloud"),
    ({"requires": ["cloud", "mac_gateway"]}, {"cloud", "mac_gateway"}, "run", "mac"),
    ({"requires": ["cloud", "mac_gateway", "local_model"], "fallback": "deterministic"}, {"cloud"},
     "fallback", "cloud"),
    ({"requires": ["cloud", "local_model"]}, {"cloud"}, "hold", None),
    ({"requires": ["cloud"]}, set(), "hold", None),
])
def test_cl06_capability_routing_between_cloud_and_mac(task, available, decision, worker):
    result = routing.route(task, available)
    assert result["decision"] == decision and result["worker"] == worker
    if decision != "run" or worker == "cloud":
        assert result["local_model_allowed"] is False


def test_cl06_unknown_capabilities_or_fallbacks_are_rejected_at_seed_time():
    with pytest.raises(routing.RoutingError):
        fresh([{"id": "X", "kind": "readiness_audit", "requires": ["gpu"]}])
    with pytest.raises(routing.RoutingError):
        fresh([{"id": "X", "kind": "readiness_audit", "fallback": "pretend"}])


def test_cl07_mac_offline_holds_mac_work_without_failing_or_charging_it():
    state = fresh([{"id": "MAC-1", "kind": "readiness_audit", "requires": ["cloud", "local_model"]},
                   {"id": "FB-1", "kind": "workflow_lint", "requires": ["cloud", "mac_gateway"],
                    "fallback": "deterministic"},
                   {"id": "CLOUD-1", "kind": "contract_ci"}])
    kinds = q.FIXED_KINDS
    claimed = []
    for n in range(4):
        c = q.claim_next(state, "9", now=10 + n, kinds=kinds, capabilities={"cloud"})
        if c:
            claimed.append(c["id"])
            q.finish_task(state, c["id"], "9", success=True, now=10 + n)
    mac = q._find(state, "MAC-1")
    assert claimed == ["FB-1", "CLOUD-1"]                      # fallback runs in the cloud, Mac work waits
    assert mac["status"] == "queued" and mac["attempts"] == 0 and mac["last_error"] is None
    assert [h["event"] for h in mac["history"]].count("held") == 1      # recorded once, not on every poll
    assert q.has_queued(state, kinds, capabilities={"cloud"}) is False   # supervisor does not spin on it
    assert q.has_queued(state, kinds) is True
    # When the Mac is back the held task runs, and the hold note is cleared.
    assert q.claim_next(state, "10", now=99, kinds=kinds,
                        capabilities={"cloud", "mac_gateway", "local_model"})["id"] == "MAC-1"
    assert "held_reason" not in mac and mac["attempts"] == 1


# ---------------------------------------------------------------- CL-09
def test_cl09_overlapping_paths_are_serialised(monkeypatch):
    monkeypatch.setattr(q, "MAX_RUNNING_ENGINEERING", 3)
    state = fresh()
    a = add_spec(state, "paths-a-0001", allowed_paths=["src/"])
    b = add_spec(state, "paths-b-0001", allowed_paths=["src/sycophancy_search/core.py"])
    c = add_spec(state, "paths-c-0001", allowed_paths=["docs/"])
    assert q.claim_next(state, "1", now=1, kinds=ENG)["id"] == a
    assert q.claim_next(state, "2", now=2, kinds=ENG)["id"] == c        # disjoint paths may run in parallel
    assert q.claim_next(state, "3", now=3, kinds=ENG) is None          # b overlaps a: it waits
    q.finish_task(state, a, "1", success=True, outcome="published", now=4)
    assert q.claim_next(state, "3", now=5, kinds=ENG)["id"] == b
    # Distinct tasks never share a branch either.
    branches = [q._find(state, t)["branch"] for t in (a, b, c)]
    assert len(set(branches)) == 3
