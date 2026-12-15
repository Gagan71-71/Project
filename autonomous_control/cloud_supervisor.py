"""Durable, bounded task-state transitions for the cloud autonomy supervisor."""
from __future__ import annotations
import argparse, json, time
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
TASK_KINDS = {"contract_ci", "workflow_lint", "readiness_audit"}
TERMINAL = {"succeeded", "failed", "blocked", "disabled"}

def initial_state(seed: dict[str, Any]) -> dict[str, Any]:
    if seed.get("schema_version") != SCHEMA_VERSION or not isinstance(seed.get("tasks"), list):
        raise ValueError("invalid cloud task queue seed")
    tasks, seen = [], set()
    for raw in seed["tasks"]:
        if not isinstance(raw, dict): raise ValueError("each task must be an object")
        task_id, kind = raw.get("id"), raw.get("kind")
        if not isinstance(task_id, str) or not task_id or task_id in seen:
            raise ValueError("task IDs must be non-empty and unique")
        if kind not in TASK_KINDS: raise ValueError(f"unsupported task kind: {kind!r}")
        seen.add(task_id)
        status = raw.get("status", "queued")
        if status not in {"queued", "blocked", "disabled"}: raise ValueError("invalid initial status")
        tasks.append({"id": task_id, "kind": kind, "title": str(raw.get("title", task_id))[:240],
            "status": status, "attempts": 0, "max_attempts": max(1, min(int(raw.get("max_attempts", 2)), 3)),
            "lease": None, "last_error": None, "updated_at": None, "blocked_reason": raw.get("blocked_reason")})
    return {"schema_version": SCHEMA_VERSION, "queue_id": str(seed.get("queue_id", "project-cloud")),
            "revision": 0, "tasks": tasks}

def validate_state(state: dict[str, Any]) -> None:
    if state.get("schema_version") != SCHEMA_VERSION or not isinstance(state.get("tasks"), list):
        raise ValueError("invalid cloud task state")
    ids = set()
    for task in state["tasks"]:
        if task.get("id") in ids or task.get("kind") not in TASK_KINDS: raise ValueError("duplicate ID or unsupported kind")
        ids.add(task["id"])
        if task.get("status") not in {"queued", "blocked", "disabled", "running", *TERMINAL}:
            raise ValueError("invalid task status")
        if not isinstance(task.get("attempts"), int) or not isinstance(task.get("max_attempts"), int):
            raise ValueError("invalid attempt counters")

def claim_next(state: dict[str, Any], run_id: str, *, now: int | None = None, lease_seconds: int = 1800):
    validate_state(state)
    if not run_id or not run_id.isdigit(): raise ValueError("run_id must contain digits only")
    now = int(time.time()) if now is None else int(now)
    for task in state["tasks"]:
        lease = task.get("lease")
        if task["status"] == "running" and isinstance(lease, dict) and lease.get("expires_at", 0) <= now:
            task["status"] = "queued" if task["attempts"] < task["max_attempts"] else "failed"
            task["lease"], task["last_error"], task["updated_at"] = None, "worker lease expired", now
    for task in state["tasks"]:
        if task["status"] != "queued": continue
        if task["attempts"] >= task["max_attempts"]:
            task["status"], task["last_error"], task["updated_at"] = "failed", "maximum attempts exhausted", now
            continue
        task["attempts"] += 1
        task["status"], task["lease"], task["updated_at"] = "running", {"run_id": run_id, "expires_at": now + lease_seconds}, now
        state["revision"] += 1
        return {k: task[k] for k in ("id", "kind", "title", "attempts", "max_attempts")}
    return None

def finish_task(state: dict[str, Any], task_id: str, run_id: str, *, success: bool, error: str | None = None, now: int | None = None):
    validate_state(state); now = int(time.time()) if now is None else int(now)
    task = next((x for x in state["tasks"] if x["id"] == task_id), None)
    if task is None: raise ValueError("unknown task")
    lease = task.get("lease")
    if task["status"] != "running" or not isinstance(lease, dict) or lease.get("run_id") != run_id:
        raise ValueError("task lease does not belong to this workflow run")
    task["status"] = "succeeded" if success else ("queued" if task["attempts"] < task["max_attempts"] else "failed")
    task["last_error"], task["lease"], task["updated_at"] = (None if success else str(error or "task failed")[:1000]), None, now
    state["revision"] += 1

def has_queued(state: dict[str, Any]) -> bool:
    validate_state(state)
    return any(x["status"] == "queued" and x["attempts"] < x["max_attempts"] for x in state["tasks"])

def load(path: Path):
    state = json.loads(path.read_text(encoding="utf-8")); validate_state(state); return state

def save(path: Path, state: dict[str, Any]):
    validate_state(state); path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8"); temp.replace(path)

def main():
    p=argparse.ArgumentParser(); p.add_argument("action", choices=("init","claim","finish","has-queued"))
    p.add_argument("--state", required=True, type=Path); p.add_argument("--seed", type=Path)
    p.add_argument("--run-id"); p.add_argument("--task-id"); p.add_argument("--success", choices=("true","false")); p.add_argument("--error", default="")
    a=p.parse_args()
    if a.action=="init":
        if a.seed is None: p.error("--seed is required for init")
        state=initial_state(json.loads(a.seed.read_text(encoding="utf-8"))); save(a.state,state)
        print(json.dumps({"initialized":True,"task_count":len(state["tasks"])}))
    else:
        state=load(a.state)
        if a.action=="claim":
            if a.run_id is None: p.error("--run-id is required")
            task=claim_next(state,a.run_id); save(a.state,state); print(json.dumps(task or {}))
        elif a.action=="finish":
            if None in (a.run_id,a.task_id,a.success): p.error("--run-id, --task-id and --success are required")
            finish_task(state,a.task_id,a.run_id,success=a.success=="true",error=a.error); save(a.state,state)
            print(json.dumps({"finished":a.task_id,"success":a.success=="true"}))
        else: print("true" if has_queued(state) else "false")
    return 0

if __name__=="__main__": raise SystemExit(main())
