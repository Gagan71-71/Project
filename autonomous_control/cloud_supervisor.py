"""Durable, bounded task-state transitions for the cloud autonomy supervisor.

Schema v2 extends the fixed-seed queue (v1) with dynamic ``engineering_prompt``
tasks submitted through the authenticated prompt intake. The queue lives on the
``autonomous-state`` branch; every CLI mutation can run through ``state_sync``
(``--sync``) so concurrent writers (intake, supervisor, engineering runs) never
overwrite one another.

Invariants enforced here:
* task kinds are allowlisted; nothing stored in a task selects code to execute;
* a running task holds a lease bound to one numeric workflow run ID; only that run
  may update or finish it; expired leases are recovered and charged an attempt;
* retries are bounded (at most 3 attempts) and at most one engineering task runs;
* submissions are idempotent by key and deduplicated by content hash;
* every transition is appended to a bounded audit history.

Engineering lifecycle: queued -> running -> (retrying -> running)* -> awaiting_ci
-> succeeded (READY FOR MERGE) | blocked (HUMAN INTERVENTION) | failed | cancelled.
A new PR commit after judging sends the task back to queued (phase ``reevaluate``).

Durable-queue extensions (additive; tasks without the new fields behave as before):
* every engineering task carries a ``task_spec`` contract (priority, dependencies,
  allowed paths, required checks, resource budget);
* claiming honours priority, waits for dependencies (a failed dependency blocks the
  dependent), and never runs two tasks on one branch;
* ``resource_budget.max_runtime_seconds`` is a hard task timeout: ``heartbeat`` may
  renew a lease only up to it, and an expired lease past it is recorded as a timeout;
* ``checkpoint``/``resume_point`` let a worker resume after an interruption (lease
  expiry) instead of starting over; a failed attempt clears its checkpoints;
* ``execution_ledger`` is an append-only, hash-chained record of every transition.

Acceptance extensions (additive, opt-in):
* backlog reconciliation: a new submission whose content was already delivered
  (a ``succeeded`` task) is a duplicate of that task, not new work;
* path collision: two tasks whose ``allowed_paths`` overlap never run at once;
* capability routing (``capability_routing``): with ``capabilities`` given, a
  claim skips tasks this worker cannot run (e.g. local-model work with the Mac
  offline); they stay queued with a ``held_reason`` and are not charged.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any, Iterable

from . import capability_routing, task_spec

SCHEMA_VERSION = 2
FIXED_KINDS = frozenset({"contract_ci", "workflow_lint", "readiness_audit"})
ENGINEERING_KIND = "engineering_prompt"
TASK_KINDS = FIXED_KINDS | {ENGINEERING_KIND}
RUNNABLE = frozenset({"queued", "retrying"})
TERMINAL = frozenset({"succeeded", "failed", "cancelled", "disabled"})
STATUSES = RUNNABLE | TERMINAL | {"running", "blocked", "awaiting_ci"}
PHASES = frozenset({"queued", "planning", "implementing", "verifying", "judging", "publishing",
                    "awaiting_ci", "reevaluate", "ready_for_merge", "human_intervention",
                    "cancelled", "failed"})
UPDATABLE_FIELDS = frozenset({"phase", "pr_number", "pr_url", "head_sha", "base_sha",
                              "patch_sha256", "evidence", "judge", "classification", "risk"})
MAX_ACTIVE_ENGINEERING = 50
MAX_RUNNING_ENGINEERING = 1
MAX_HISTORY = 100
MAX_REEVALUATIONS = 2
ENGINEERING_LEASE_SECONDS = 2 * 3600
MAX_EXECUTION_LEDGER = 500
PIPELINE_STEPS = ("bundle", "implement", "guard", "static_checks", "focused_tests", "regression_tests",
                  "security_audit", "judge", "publish")
DEPENDENCY_DEAD = frozenset({"failed", "cancelled", "disabled"})


def _now(now: int | None) -> int:
    return int(time.time()) if now is None else int(now)


def _history(task: dict[str, Any], now: int, event: str, detail: str | None = None) -> None:
    entry: dict[str, Any] = {"at": now, "event": event}
    if detail:
        entry["detail"] = str(detail)[:500]
    history = task.setdefault("history", [])
    history.append(entry)
    del history[:-MAX_HISTORY]


def _ledger_hash(entry: dict[str, Any]) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False,
                                  separators=(",", ":")).encode("utf-8")).hexdigest()


def _ledger(state: dict[str, Any], task: dict[str, Any], now: int, event: str,
            detail: str | None = None) -> dict[str, Any]:
    """Append one hash-chained execution ledger entry (bounded; the chain base is kept)."""
    entries = state.setdefault("execution_ledger", [])
    prev = entries[-1]["hash"] if entries else state.get("execution_ledger_base", "0" * 64)
    lease = task.get("lease") if isinstance(task.get("lease"), dict) else {}
    entry = {"seq": int(state.get("execution_ledger_seq", 0)) + 1, "at": now, "task_id": task["id"],
             "event": event, "status": task.get("status"), "attempt": task.get("attempts", 0),
             "run_id": lease.get("run_id"), "detail": None if detail is None else str(detail)[:300],
             "prev": prev}
    entry["hash"] = _ledger_hash(entry)
    entries.append(entry)
    state["execution_ledger_seq"] = entry["seq"]
    if len(entries) > MAX_EXECUTION_LEDGER:
        dropped = entries[: len(entries) - MAX_EXECUTION_LEDGER]
        state["execution_ledger_base"] = dropped[-1]["hash"]
        del entries[: len(dropped)]
    return entry


def _record(state: dict[str, Any], task: dict[str, Any], now: int, event: str,
            detail: str | None = None) -> None:
    _history(task, now, event, detail)
    _ledger(state, task, now, event, detail)


def verify_execution_ledger(state: dict[str, Any]) -> list[str]:
    """Return integrity problems in the execution ledger (empty list = intact)."""
    problems, prev = [], state.get("execution_ledger_base", "0" * 64)
    last_seq = None
    for entry in state.get("execution_ledger", []):
        if entry.get("prev") != prev:
            problems.append(f"entry {entry.get('seq')} does not chain to its predecessor")
        if entry.get("hash") != _ledger_hash(entry):
            problems.append(f"entry {entry.get('seq')} content hash mismatch")
        if last_seq is not None and entry.get("seq") != last_seq + 1:
            problems.append(f"entry {entry.get('seq')} breaks the sequence")
        prev, last_seq = entry.get("hash"), entry.get("seq")
    return problems


def _bounded_json(value: Any, limit: int) -> Any:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False)
    if len(encoded) > limit:
        raise ValueError("record field exceeds its size bound")
    return json.loads(encoded)


def _base_task(task_id: str, kind: str, title: str, status: str, max_attempts: int,
               blocked_reason: Any = None) -> dict[str, Any]:
    return {"id": task_id, "kind": kind, "title": str(title)[:240], "status": status,
            "attempts": 0, "max_attempts": max(1, min(int(max_attempts), 3)), "lease": None,
            "last_error": None, "updated_at": None, "blocked_reason": blocked_reason,
            "phase": None, "history": []}


def initial_state(seed: dict[str, Any]) -> dict[str, Any]:
    if seed.get("schema_version") not in (1, SCHEMA_VERSION) or not isinstance(seed.get("tasks"), list):
        raise ValueError("invalid cloud task queue seed")
    tasks, seen = [], set()
    for raw in seed["tasks"]:
        if not isinstance(raw, dict):
            raise ValueError("each task must be an object")
        task_id, kind = raw.get("id"), raw.get("kind")
        if not isinstance(task_id, str) or not task_id or task_id in seen:
            raise ValueError("task IDs must be non-empty and unique")
        if kind not in FIXED_KINDS:  # engineering tasks only arrive through the intake
            raise ValueError(f"unsupported task kind: {kind!r}")
        seen.add(task_id)
        status = raw.get("status", "queued")
        if status not in {"queued", "blocked", "disabled"}:
            raise ValueError("invalid initial status")
        task = _base_task(task_id, kind, raw.get("title", task_id), status,
                          raw.get("max_attempts", 2), raw.get("blocked_reason"))
        for field in ("requires", "fallback"):
            if field in raw:
                task[field] = raw[field]
        capability_routing.requirements(task), capability_routing.fallback(task)   # validate
        tasks.append(task)
    return {"schema_version": SCHEMA_VERSION, "queue_id": str(seed.get("queue_id", "project-cloud")),
            "revision": 0, "tasks": tasks}


def upgrade(state: dict[str, Any]) -> dict[str, Any]:
    """Upgrade a v1 queue in place by adding the v2 audit fields."""
    if state.get("schema_version") == 1 and isinstance(state.get("tasks"), list):
        for task in state["tasks"]:
            task.setdefault("phase", None)
            task.setdefault("history", [])
        state["schema_version"] = SCHEMA_VERSION
    return state


def validate_state(state: dict[str, Any]) -> None:
    if state.get("schema_version") != SCHEMA_VERSION or not isinstance(state.get("tasks"), list):
        raise ValueError("invalid cloud task state")
    ids = set()
    for task in state["tasks"]:
        if task.get("id") in ids or task.get("kind") not in TASK_KINDS:
            raise ValueError("duplicate ID or unsupported kind")
        ids.add(task["id"])
        if task.get("status") not in STATUSES:
            raise ValueError("invalid task status")
        if not isinstance(task.get("attempts"), int) or not isinstance(task.get("max_attempts"), int):
            raise ValueError("invalid attempt counters")
        if task.get("status") == "running" and not isinstance(task.get("lease"), dict):
            raise ValueError("running task without a lease")
        if task.get("phase") is not None and task["phase"] not in PHASES:
            raise ValueError("invalid task phase")
        if task.get("priority", task_spec.DEFAULT_PRIORITY) not in task_spec.PRIORITIES:
            raise ValueError("invalid task priority")
        deps = task.get("dependencies", [])
        if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
            raise ValueError("invalid task dependencies")


def _find(state: dict[str, Any], task_id: str) -> dict[str, Any]:
    task = next((x for x in state["tasks"] if x["id"] == task_id), None)
    if task is None:
        raise ValueError("unknown task")
    return task


def _owned(task: dict[str, Any], run_id: str) -> None:
    lease = task.get("lease")
    if task["status"] != "running" or not isinstance(lease, dict) or lease.get("run_id") != run_id:
        raise ValueError("task lease does not belong to this workflow run")


def recover_expired_leases(state: dict[str, Any], now: int) -> list[str]:
    recovered = []
    for task in state["tasks"]:
        lease = task.get("lease")
        if task["status"] == "running" and isinstance(lease, dict) and lease.get("expires_at", 0) <= now:
            exhausted = task["attempts"] >= task["max_attempts"]
            timed_out = isinstance(lease.get("timeout_at"), int) and lease["timeout_at"] <= now
            task["status"] = "failed" if exhausted else "retrying"
            task["lease"], task["updated_at"] = None, now
            task["last_error"] = ("task timeout exceeded (resource_budget.max_runtime_seconds)"
                                  if timed_out else "worker lease expired")
            if task["kind"] == ENGINEERING_KIND:
                task["phase"] = "failed" if exhausted else "queued"
                if exhausted:
                    task["disposition"] = "failed"
            # The event name stays "lease_expired" for existing readers; the detail says why.
            _record(state, task, now, "lease_expired", f"previous run {lease.get('run_id')}"
                    + ("; task timeout reached" if timed_out else ""))
            recovered.append(task["id"])
    return recovered


def _dependency_status(state: dict[str, Any], task: dict[str, Any]) -> tuple[str, str]:
    """('ready'|'waiting'|'dead', detail) for a task's dependencies."""
    by_id = {t["id"]: t for t in state["tasks"]}
    waiting = []
    for dep in task.get("dependencies") or []:
        other = by_id.get(dep)
        if other is None:
            return "dead", f"dependency {dep} is not in the queue"
        if other["status"] in DEPENDENCY_DEAD:
            return "dead", f"dependency {dep} ended {other['status']}"
        if other["status"] != "succeeded":
            waiting.append(dep)
    return ("waiting", ", ".join(waiting)) if waiting else ("ready", "")


def _block_for_dependency(state: dict[str, Any], task: dict[str, Any], now: int, detail: str) -> None:
    task["status"], task["updated_at"] = "blocked", now
    task["blocked_reason"] = detail[:500]
    if task["kind"] == ENGINEERING_KIND:
        task["phase"], task["disposition"] = "human_intervention", "human_intervention_required"
    _record(state, task, now, "dependency_blocked", detail)
    state["revision"] += 1


def _priority_order(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Stable: higher priority first; equal priority keeps queue (first-in) order."""
    rank = task_spec.PRIORITY_RANK
    return sorted(tasks, key=lambda t: rank.get(t.get("priority", task_spec.DEFAULT_PRIORITY), 2))


def _paths_overlap(a: Iterable[str], b: Iterable[str]) -> bool:
    for x in a:
        for y in b:
            if x == y or (x.endswith("/") and y.startswith(x)) or (y.endswith("/") and x.startswith(y)):
                return True
    return False


def _hold(state: dict[str, Any], task: dict[str, Any], now: int, reason: str) -> None:
    if task.get("held_reason") != reason:          # record each distinct hold once, not every poll
        task["held_reason"] = reason
        _record(state, task, now, "held", reason)
        state["revision"] += 1


def claim_next(state: dict[str, Any], run_id: str, *, now: int | None = None,
               lease_seconds: int = 1800, kinds: Iterable[str] = FIXED_KINDS,
               capabilities: Iterable[str] | None = None):
    validate_state(state)
    if not run_id or not str(run_id).isdigit():
        raise ValueError("run_id must contain digits only")
    now = _now(now)
    kinds = frozenset(kinds)
    if not kinds or not kinds <= TASK_KINDS:
        raise ValueError("unsupported kinds filter")
    recover_expired_leases(state, now)
    running_eng = sum(1 for t in state["tasks"] if t["kind"] == ENGINEERING_KIND and t["status"] == "running")
    busy_branches = {t.get("branch") for t in state["tasks"] if t["status"] == "running" and t.get("branch")}
    busy_paths = [t.get("allowed_paths") or [] for t in state["tasks"] if t["status"] == "running"]
    for task in _priority_order(state["tasks"]):
        if task["status"] not in RUNNABLE or task["kind"] not in kinds:
            continue
        if capabilities is not None:
            decision = capability_routing.route(task, capabilities)
            if decision["decision"] == "hold":
                _hold(state, task, now, decision["reason"])
                continue
        if task.get("allowed_paths") and any(_paths_overlap(task["allowed_paths"], p) for p in busy_paths):
            continue  # path isolation: never two running tasks over the same files
        deps, detail = _dependency_status(state, task)
        if deps == "dead":
            _block_for_dependency(state, task, now, detail)
            continue
        if deps == "waiting":
            continue
        if task.get("branch") and task["branch"] in busy_branches:
            continue  # branch isolation: one running task per branch
        if task["attempts"] >= task["max_attempts"]:
            task["status"], task["last_error"], task["updated_at"] = "failed", "maximum attempts exhausted", now
            if task["kind"] == ENGINEERING_KIND:
                task["phase"], task["disposition"] = "failed", "failed"
            _record(state, task, now, "failed", "maximum attempts exhausted")
            continue
        if task["kind"] == ENGINEERING_KIND and running_eng >= MAX_RUNNING_ENGINEERING:
            return None
        task["attempts"] += 1
        task["status"], task["updated_at"] = "running", now
        lease = {"run_id": str(run_id), "expires_at": now + lease_seconds}
        runtime = (task.get("resource_budget") or {}).get("max_runtime_seconds")
        if isinstance(runtime, int) and runtime > 0:
            lease["timeout_at"] = now + runtime
            lease["expires_at"] = min(lease["expires_at"], lease["timeout_at"])
        task["lease"] = lease
        task.pop("held_reason", None)
        if task["kind"] == ENGINEERING_KIND and task.get("phase") != "reevaluate":
            task["phase"] = "planning"
        _record(state, task, now, "claimed", f"run {run_id}, attempt {task['attempts']}")
        state["revision"] += 1
        return {k: task[k] for k in ("id", "kind", "title", "attempts", "max_attempts")}
    return None


FINISH_OUTCOMES = frozenset({"succeeded", "published", "retry", "failed", "blocked"})


def finish_task(state: dict[str, Any], task_id: str, run_id: str, *, success: bool,
                error: str | None = None, now: int | None = None, outcome: str | None = None,
                blocker: dict[str, Any] | None = None):
    """Release a lease. Engineering runs finish as published, retry, failed or blocked."""
    validate_state(state)
    now = _now(now)
    task = _find(state, task_id)
    _owned(task, run_id)
    if outcome is None:
        outcome = "succeeded" if success else "retry"
    if outcome not in FINISH_OUTCOMES:
        raise ValueError("invalid outcome")
    engineering = task["kind"] == ENGINEERING_KIND
    if engineering and outcome == "succeeded":
        raise ValueError("engineering tasks succeed only through merge-readiness evaluation")
    if not engineering and outcome == "published":
        raise ValueError("only engineering tasks are published")
    if outcome == "retry":
        outcome = "retrying" if task["attempts"] < task["max_attempts"] else "failed"
    status = {"published": "awaiting_ci"}.get(outcome, outcome)
    task["status"] = status
    if status in {"retrying", "failed"} and task.get("checkpoints"):
        task["checkpoints"] = []  # a failed attempt restarts; only an interruption resumes
    task["lease"], task["updated_at"] = None, now
    task["last_error"] = None if status in {"succeeded", "awaiting_ci"} else str(error or "task failed")[:1000]
    if status == "blocked":
        task["blocked_reason"] = str(error or "human intervention required")[:500]
        if blocker:
            task["blocker"] = _bounded_json(blocker, 8000)
    if engineering:
        task["phase"] = {"awaiting_ci": "awaiting_ci", "retrying": "queued", "failed": "failed",
                         "blocked": "human_intervention"}[status]
        if status == "failed":
            task["disposition"] = "failed"
        elif status == "blocked":
            task["disposition"] = "human_intervention_required"
    _record(state, task, now, "finished", f"{status} by run {run_id}" + (f": {error}" if error else ""))
    state["revision"] += 1


def enqueue(state: dict[str, Any], submission: dict[str, Any], *, now: int | None = None,
            classification: dict[str, str] | None = None,
            acceptance_criteria: list[str] | None = None,
            spec: dict[str, Any] | None = None) -> dict[str, Any]:
    """Add a validated submission. Idempotent by key; deduplicated by content hash.

    ``spec`` is an explicit ``task_spec`` contract; without one a conservative spec
    is derived from the submission. Dependencies must already be in the queue
    (which also rules out cycles).
    """
    validate_state(state)
    now = _now(now)
    key, digest = submission.get("idempotency_key"), submission.get("content_sha256")
    if not (isinstance(key, str) and re.fullmatch(r"[0-9a-f]{64}", key)):
        raise ValueError("submission lacks a valid idempotency key")
    if not (isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)):
        raise ValueError("submission lacks a valid content hash")
    task_id = "ENG-" + key[:12]
    issue = submission["intake"]["issue_number"]
    for task in state["tasks"]:
        if task.get("idempotency_key") == key:
            if task.get("submission", {}).get("content_sha256") != digest:
                raise ValueError("submission_id was reused with different content")
            return {"task_id": task["id"], "created": False, "duplicate": True, "reason": "same submission"}
    for task in state["tasks"]:
        if (task["kind"] == ENGINEERING_KIND and task["status"] not in TERMINAL
                and task.get("submission", {}).get("content_sha256") == digest):
            _record(state, task, now, "duplicate_submission", f"issue #{issue} repeats this request")
            state["revision"] += 1
            return {"task_id": task["id"], "created": False, "duplicate": True, "reason": "same content"}
    for task in state["tasks"]:
        # Backlog reconciliation: work that was already delivered is not queued again.
        # Failed or cancelled work may be resubmitted; delivered work may not.
        if (task["kind"] == ENGINEERING_KIND and task["status"] == "succeeded"
                and task.get("submission", {}).get("content_sha256") == digest):
            _record(state, task, now, "duplicate_submission",
                    f"issue #{issue} repeats work already delivered in PR #{task.get('pr_number')}")
            state["revision"] += 1
            return {"task_id": task["id"], "created": False, "duplicate": True,
                    "reason": f"already delivered (PR #{task.get('pr_number')})"}
    active = sum(1 for t in state["tasks"] if t["kind"] == ENGINEERING_KIND and t["status"] not in TERMINAL)
    if active >= MAX_ACTIVE_ENGINEERING:
        raise ValueError("engineering queue is full")
    cls = classification or {"classification": "code_change", "risk": "medium"}
    criteria = list(acceptance_criteria or submission["acceptance_criteria"])
    if spec is None:
        spec = task_spec.spec_from_submission(submission, acceptance_criteria=criteria, classification=cls)
    else:
        spec = task_spec.validate_spec(spec)
    known = {t["id"] for t in state["tasks"]}
    repository = submission["intake"]["repository"]
    dependencies = []
    for dep in spec["dependencies"]:
        dep_id = dep if task_spec.TASK_ID_RE.fullmatch(dep) else task_spec.task_id_for(repository, dep)
        if dep_id not in known:
            raise ValueError(f"dependency {dep} is not in the queue")
        dependencies.append(dep_id)
    task = _base_task(task_id, ENGINEERING_KIND, submission["title"], "queued",
                      spec["resource_budget"]["max_attempts"])
    task.update({
        "created_at": now,
        "idempotency_key": key,
        "submission": {k: submission[k] for k in ("submission_id", "source", "submitted_at",
                                                  "content_sha256", "mode")} | {
            "issue_number": issue,
            "issue_url": submission["intake"].get("issue_url"),
            "submitted_by": submission["intake"]["submitted_by"]},
        "prompt": submission["prompt"],
        "context": submission["context"],
        "acceptance_criteria": criteria,
        "classification": cls["classification"],
        "risk": cls["risk"],
        "repository": submission["intake"]["repository"],
        "base_branch": submission["base_branch"],
        "base_sha": None, "phase": "queued", "branch": f"project/task-{task_id.lower()}",
        "pr_number": None, "pr_url": None, "head_sha": None, "patch_sha256": None,
        "evidence": {}, "judge": {}, "blocker": None, "disposition": None,
        "notification": {"status": "none", "key": None, "attempts": 0, "delivered_at": None, "url": None},
        "reevaluations": 0,
        "task_spec": {k: v for k, v in spec.items() if k != "state"},
        "objective": spec["objective"], "scope": spec["scope"], "requirements": spec["requirements"],
        "priority": spec["priority"], "dependencies": dependencies,
        "allowed_paths": spec["allowed_paths"], "required_checks": spec["required_checks"],
        "resource_budget": spec["resource_budget"], "checkpoints": [],
    })
    _bounded_json(task, 60_000)
    _record(state, task, now, "enqueued", f"issue #{issue}")
    state["tasks"].append(task)
    state["revision"] += 1
    return {"task_id": task_id, "created": True, "duplicate": False, "reason": None}


def update_task(state: dict[str, Any], task_id: str, run_id: str, fields: dict[str, Any], *,
                now: int | None = None) -> None:
    validate_state(state)
    now = _now(now)
    task = _find(state, task_id)
    _owned(task, run_id)
    unknown = set(fields) - UPDATABLE_FIELDS
    if unknown:
        raise ValueError("fields are not updatable: " + ", ".join(sorted(unknown)))
    if "phase" in fields and fields["phase"] not in PHASES:
        raise ValueError("invalid task phase")
    for name, value in fields.items():
        if name in {"evidence", "judge"}:
            if not isinstance(value, dict):
                raise ValueError(f"{name} must be an object")
            merged = dict(task.get(name) or {})
            merged.update(_bounded_json(value, 20_000))
            task[name] = merged
        else:
            task[name] = _bounded_json(value, 2_000)
    task["updated_at"] = now
    _record(state, task, now, "updated", ", ".join(sorted(fields)))
    state["revision"] += 1


def heartbeat(state: dict[str, Any], task_id: str, run_id: str, *, extend_seconds: int = 1800,
              now: int | None = None) -> int:
    """Renew the caller's lease, never past the task's hard timeout. Returns expires_at."""
    validate_state(state)
    now = _now(now)
    task = _find(state, task_id)
    _owned(task, run_id)
    lease = task["lease"]
    if lease["expires_at"] <= now:
        raise ValueError("lease already expired; the task will be recovered, not renewed")
    timeout_at = lease.get("timeout_at")
    if isinstance(timeout_at, int) and timeout_at <= now:
        raise ValueError("task timeout reached; the lease cannot be renewed")
    expires = now + max(60, int(extend_seconds))
    if isinstance(timeout_at, int):
        expires = min(expires, timeout_at)
    lease["expires_at"] = max(lease["expires_at"], expires)
    task["updated_at"] = now
    _ledger(state, task, now, "heartbeat", f"lease until {lease['expires_at']}")
    state["revision"] += 1
    return lease["expires_at"]


def checkpoint(state: dict[str, Any], task_id: str, run_id: str, step: str, *,
               digest: str | None = None, now: int | None = None) -> None:
    """Record a completed pipeline step so an interrupted run can resume after it."""
    validate_state(state)
    now = _now(now)
    task = _find(state, task_id)
    _owned(task, run_id)
    if step not in PIPELINE_STEPS:
        raise ValueError("unknown pipeline step")
    if digest is not None and not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("checkpoint digest must be a SHA-256 hex digest")
    points = task.setdefault("checkpoints", [])
    if points and PIPELINE_STEPS.index(step) < PIPELINE_STEPS.index(points[-1]["step"]):
        raise ValueError("checkpoints must follow the pipeline order")
    points.append({"step": step, "at": now, "attempt": task["attempts"], "digest": digest})
    task["updated_at"] = now
    _record(state, task, now, "checkpoint", step)
    state["revision"] += 1


def resume_point(task: dict[str, Any]) -> dict[str, Any]:
    """Completed steps (with their digests) and the next step to run."""
    done = [p["step"] for p in task.get("checkpoints") or []]
    remaining = [s for s in PIPELINE_STEPS if s not in done]
    return {"completed": done, "next_step": remaining[0] if remaining else None,
            "digests": {p["step"]: p.get("digest") for p in task.get("checkpoints") or []}}


def cancel_task(state: dict[str, Any], task_id: str, reason: str, *, now: int | None = None) -> bool:
    """Cancel a task. A running run's later finish/update then fails its lease check."""
    validate_state(state)
    now = _now(now)
    task = _find(state, task_id)
    if task["status"] in TERMINAL:
        return False
    task["status"], task["lease"], task["updated_at"] = "cancelled", None, now
    task["last_error"] = str(reason)[:500]
    if task["kind"] == ENGINEERING_KIND:
        task["phase"], task["disposition"] = "cancelled", "cancelled"
    _record(state, task, now, "cancelled", reason)
    state["revision"] += 1
    return True


def complete_readiness(state: dict[str, Any], task_id: str, *, ready: bool, reason: str,
                       head_sha: str, blocker: dict[str, Any] | None = None,
                       now: int | None = None) -> None:
    """Record the trusted merge-readiness decision for a task awaiting CI."""
    validate_state(state)
    now = _now(now)
    task = _find(state, task_id)
    if task["kind"] != ENGINEERING_KIND or task["status"] != "awaiting_ci":
        raise ValueError("task is not awaiting CI")
    if not re.fullmatch(r"[0-9a-f]{40}", head_sha or "") or head_sha != task.get("head_sha"):
        raise ValueError("readiness must be bound to the task's exact judged head SHA")
    if ready:
        task["status"], task["phase"], task["disposition"] = "succeeded", "ready_for_merge", "ready_for_merge"
    else:
        task["status"], task["phase"] = "blocked", "human_intervention"
        task["disposition"], task["blocked_reason"] = "human_intervention_required", str(reason)[:500]
        if blocker:
            task["blocker"] = _bounded_json(blocker, 8000)
    task["updated_at"] = now
    _record(state, task, now, "readiness", f"{'ready' if ready else 'blocked'} at {head_sha}: {reason}")
    state["revision"] += 1


def request_reevaluation(state: dict[str, Any], task_id: str, reason: str, *,
                         head_sha: str = "", now: int | None = None) -> bool:
    """A new PR commit invalidates the verdict; requeue for re-judging (bounded).

    ``head_sha`` is the new PR head that the next judgement must be bound to.
    """
    validate_state(state)
    now = _now(now)
    task = _find(state, task_id)
    if task["kind"] != ENGINEERING_KIND or task["status"] not in {"awaiting_ci", "succeeded", "blocked"}:
        return False
    if not task.get("pr_number"):
        return False
    if head_sha:
        if not re.fullmatch(r"[0-9a-f]{40}", head_sha):
            raise ValueError("invalid head SHA")
        if head_sha == task.get("head_sha") and not (task.get("judge") or {}).get("invalidated"):
            return False  # nothing new to judge
        task["head_sha"] = head_sha
    task["judge"] = {"invalidated": True, "reason": str(reason)[:300]}
    if task.get("reevaluations", 0) >= MAX_REEVALUATIONS:
        task["status"], task["phase"] = "blocked", "human_intervention"
        task["disposition"] = "human_intervention_required"
        task["blocked_reason"] = "re-evaluation budget exhausted after new PR commits"
        _record(state, task, now, "reevaluation_exhausted", reason)
    else:
        task["reevaluations"] = task.get("reevaluations", 0) + 1
        task["status"], task["phase"], task["disposition"] = "queued", "reevaluate", None
        task["blocker"], task["blocked_reason"] = None, None
        task["checkpoints"] = []  # a new head must be verified and judged again from the start
        task["max_attempts"] = min(3, max(task["max_attempts"], task["attempts"] + 1))
        _record(state, task, now, "reevaluation_requested", reason)
    task["updated_at"] = now
    state["revision"] += 1
    return True


def record_notification(state: dict[str, Any], task_id: str, *, key: str, status: str,
                        url: str | None = None, now: int | None = None) -> bool:
    validate_state(state)
    if status not in {"delivered", "failed"} or not re.fullmatch(r"[0-9a-f]{64}", key or ""):
        raise ValueError("invalid notification record")
    now = _now(now)
    task = _find(state, task_id)
    note = task.setdefault("notification", {})
    if note.get("key") == key and note.get("status") == "delivered":
        return False
    note.update({"key": key, "status": status, "attempts": int(note.get("attempts") or 0) + 1,
                 "url": url, "delivered_at": now if status == "delivered" else note.get("delivered_at")})
    _record(state, task, now, "notification_" + status, key[:16])
    state["revision"] += 1
    return True


def has_queued(state: dict[str, Any], kinds: Iterable[str] = FIXED_KINDS,
               capabilities: Iterable[str] | None = None) -> bool:
    """True if a runnable task exists; with ``capabilities``, only one this worker can run.

    Held tasks (e.g. Mac work while the Mac is offline) do not count, so a
    supervisor never re-dispatches itself forever for work it cannot do.
    """
    validate_state(state)
    kinds = frozenset(kinds)
    return any(x["status"] in RUNNABLE and x["kind"] in kinds and x["attempts"] < x["max_attempts"]
               and (capabilities is None or capability_routing.route(x, capabilities)["decision"] != "hold")
               for x in state["tasks"])


def find_by_issue(state: dict[str, Any], issue_number: int) -> dict[str, Any] | None:
    return next((t for t in state["tasks"] if t["kind"] == ENGINEERING_KIND
                 and t.get("submission", {}).get("issue_number") == issue_number), None)


def find_by_branch(state: dict[str, Any], branch: str) -> dict[str, Any] | None:
    return next((t for t in state["tasks"] if branch and t.get("branch") == branch), None)


def load(path: Path):
    state = upgrade(json.loads(path.read_text(encoding="utf-8")))
    validate_state(state)
    return state


def save(path: Path, state: dict[str, Any]):
    validate_state(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(path)


def _kinds(value: str | None, default: frozenset[str]) -> frozenset[str]:
    if not value:
        return default
    return frozenset(x.strip() for x in value.split(",") if x.strip())


def main(argv: list[str] | None = None):
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=("init", "claim", "finish", "has-queued", "enqueue", "update",
                                      "cancel", "readiness", "reevaluate", "notified", "get",
                                      "find-branch", "heartbeat", "checkpoint", "verify-ledger"))
    p.add_argument("--state", required=True, type=Path)
    p.add_argument("--seed", type=Path)
    p.add_argument("--run-id")
    p.add_argument("--task-id")
    p.add_argument("--success", choices=("true", "false"))
    p.add_argument("--outcome", choices=sorted(FINISH_OUTCOMES))
    p.add_argument("--error", default="")
    p.add_argument("--kinds")
    p.add_argument("--lease-seconds", type=int)
    p.add_argument("--json-file", type=Path, help="JSON input for enqueue, update or a finish blocker")
    p.add_argument("--branch")
    p.add_argument("--issue", type=int, help="resolve the task by its intake issue number")
    p.add_argument("--head-sha", default="")
    p.add_argument("--ready", choices=("true", "false"))
    p.add_argument("--key")
    p.add_argument("--url")
    p.add_argument("--step", help="pipeline step for checkpoint")
    p.add_argument("--digest", help="optional SHA-256 bound to a checkpoint")
    p.add_argument("--sync", action="store_true",
                   help="fetch, apply, commit and push against the autonomous-state worktree, retrying")
    a = p.parse_args(argv)

    def read_json() -> Any:
        if a.json_file is None:
            p.error("--json-file is required")
        return json.loads(a.json_file.read_text(encoding="utf-8"))

    if a.action == "init":
        if a.seed is None:
            p.error("--seed is required for init")
        state = initial_state(json.loads(a.seed.read_text(encoding="utf-8")))
        save(a.state, state)
        print(json.dumps({"initialized": True, "task_count": len(state["tasks"])}))
        return 0
    if a.action in {"has-queued", "get", "find-branch", "verify-ledger"}:
        state = load(a.state)
        if a.action == "verify-ledger":
            problems = verify_execution_ledger(state)
            print(json.dumps({"intact": not problems, "problems": problems}))
            return 0 if not problems else 1
        if a.action == "has-queued":
            print("true" if has_queued(state, _kinds(a.kinds, FIXED_KINDS)) else "false")
        elif a.action == "get":
            print(json.dumps(_find(state, a.task_id or ""), sort_keys=True))
        else:
            print(json.dumps(find_by_branch(state, a.branch or "") or {}, sort_keys=True))
        return 0

    def operation(state: dict[str, Any]) -> Any:
        if a.action == "claim":
            if a.run_id is None:
                p.error("--run-id is required")
            kinds = _kinds(a.kinds, FIXED_KINDS)
            lease = a.lease_seconds or (ENGINEERING_LEASE_SECONDS if ENGINEERING_KIND in kinds else 1800)
            return claim_next(state, a.run_id, kinds=kinds, lease_seconds=lease) or {}
        if a.action == "finish":
            if None in (a.run_id, a.task_id) or (a.success is None and a.outcome is None):
                p.error("--run-id, --task-id and --success or --outcome are required")
            blocker = read_json() if a.json_file else None
            finish_task(state, a.task_id, a.run_id, success=a.success == "true", error=a.error,
                        outcome=a.outcome, blocker=blocker)
            return {"finished": a.task_id, "success": a.success == "true", "outcome": a.outcome}
        if a.action == "enqueue":
            payload = read_json()
            return enqueue(state, payload["submission"], classification=payload.get("classification"),
                           acceptance_criteria=payload.get("acceptance_criteria"), spec=payload.get("spec"))
        if a.action == "heartbeat":
            return {"expires_at": heartbeat(state, a.task_id or "", a.run_id or "",
                                            extend_seconds=a.lease_seconds or 1800)}
        if a.action == "checkpoint":
            checkpoint(state, a.task_id or "", a.run_id or "", a.step or "", digest=a.digest)
            return {"checkpoint": a.step, "task_id": a.task_id}
        if a.action == "update":
            update_task(state, a.task_id or "", a.run_id or "", read_json())
            return {"updated": a.task_id}
        if a.action == "cancel":
            task_id = a.task_id
            if a.issue is not None:
                found = find_by_issue(state, a.issue)
                if found is None:
                    return {"cancelled": False, "reason": "no task for this issue"}
                task_id = found["id"]
            return {"cancelled": cancel_task(state, task_id or "", a.error or "cancelled by owner"),
                    "task_id": task_id}
        if a.action == "readiness":
            complete_readiness(state, a.task_id or "", ready=a.ready == "true", reason=a.error,
                               head_sha=a.head_sha, blocker=read_json() if a.json_file else None)
            return {"task_id": a.task_id, "ready": a.ready == "true"}
        if a.action == "reevaluate":
            return {"requeued": request_reevaluation(state, a.task_id or "", a.error or "PR head changed",
                                                     head_sha=a.head_sha)}
        if a.action == "notified":
            changed = record_notification(state, a.task_id or "", key=a.key or "",
                                          status="delivered" if a.success == "true" else "failed", url=a.url)
            return {"recorded": changed}
        raise AssertionError(a.action)

    if a.sync:
        from .state_sync import mutate_state
        result = mutate_state(a.state, operation, message=f"autonomy: {a.action} {a.task_id or ''}".strip())
    else:
        state = load(a.state)
        result = operation(state)
        save(a.state, state)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
