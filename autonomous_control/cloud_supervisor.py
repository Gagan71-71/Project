"""Durable, bounded task-state transitions for the cloud autonomy supervisor."""
from __future__ import annotations
import argparse, json, re, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
TASK_KINDS = {"contract_ci", "workflow_lint", "readiness_audit", "failure_triage"}
TERMINAL = {"succeeded", "failed", "blocked", "disabled"}

# Research and work pipelines whose failures start the supervisor (workflow_run
# trigger in cloud-autonomy-supervisor.yml, which must list exactly these names).
# Deliberately absent: the supervisor itself, the ledger and the failure responder
# (event-driven control plane, so a failure there cannot re-trigger this loop) and
# one-off diagnostics or probes.
WATCHED_WORKFLOWS = {
    ".github/workflows/ast-rag-lightgbm-500.yml": "AST RAG LightGBM 500-query experiment",
    ".github/workflows/autonomous-ollama-gateway-triage.yml": "Autonomous Ollama Gateway Triage",
    ".github/workflows/autonomy-control-contract-ci.yml": "Autonomy Control Contract CI",
    ".github/workflows/browser-e2e.yml": "Browser E2E",
    ".github/workflows/causal-engine-autonomous-qa.yml": "Causal Engine Autonomous QA",
    ".github/workflows/causal-engine-repair-agent.yml": "Causal Engine Repair Agent",
    ".github/workflows/cloud-engineering-agent.yml": "Cloud Engineering Agent",
    ".github/workflows/large-corpus-retrieval-ablation.yml": "Large-corpus real retrieval model ablation",
    ".github/workflows/mac-runner-smoke.yml": "Mac Runner Smoke Test",
    ".github/workflows/ollama-gateway-live-acceptance.yml": "Ollama Gateway Live Acceptance",
    ".github/workflows/project-mac-runner-bootstrap.yml": "Project Mac Runner Bootstrap and Acceptance",
    ".github/workflows/research-workspace-ci.yml": "Research Workspace CI",
    ".github/workflows/security-platform-ci.yml": "Security Platform CI",
    ".github/workflows/tailscale-infrastructure-smoke.yml": "Tailscale infrastructure smoke (no Semantic Scholar key)",
    ".github/workflows/workflow-lint.yml": "Workflow lint",
}
SUPERVISOR_WORKFLOW = ".github/workflows/cloud-autonomy-supervisor.yml"
FAILED_CONCLUSIONS = {"failure", "timed_out", "startup_failure"}
MAX_PENDING_FAILURES = 50     # queued or running failure tasks; extra failures are counted, not queued
MAX_KEPT_FAILURES = 200       # finished failure tasks kept for history; oldest are pruned
_SHA = re.compile(r"[0-9a-f]{40}")
_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")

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
        if task["kind"] == "failure_triage":
            source = task.get("source")
            if not isinstance(source, dict) or _positive_int(source.get("run_id")) is None \
                    or source.get("workflow_path") not in WATCHED_WORKFLOWS:
                raise ValueError("failure task has an invalid source")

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
        claimed = {k: task[k] for k in ("id", "kind", "title", "attempts", "max_attempts")}
        if "source" in task: claimed["source"] = dict(task["source"])
        return claimed
    return None

def finish_task(state: dict[str, Any], task_id: str, run_id: str, *, success: bool, error: str | None = None,
                now: int | None = None, result: str | None = None):
    validate_state(state); now = int(time.time()) if now is None else int(now)
    task = next((x for x in state["tasks"] if x["id"] == task_id), None)
    if task is None: raise ValueError("unknown task")
    lease = task.get("lease")
    if task["status"] != "running" or not isinstance(lease, dict) or lease.get("run_id") != run_id:
        raise ValueError("task lease does not belong to this workflow run")
    task["status"] = "succeeded" if success else ("queued" if task["attempts"] < task["max_attempts"] else "failed")
    task["last_error"], task["lease"], task["updated_at"] = (None if success else str(error or "task failed")[:1000]), None, now
    if result: task["result"] = _clean(result, 2000)
    state["revision"] += 1

def has_queued(state: dict[str, Any]) -> bool:
    validate_state(state)
    return any(x["status"] == "queued" and x["attempts"] < x["max_attempts"] for x in state["tasks"])

def _positive_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None

def _clean(value: Any, limit: int) -> str:
    """Untrusted event text kept as plain data: printable, single line, bounded."""
    return "".join(ch if ch.isprintable() else " " for ch in str(value or ""))[:limit]

def failure_task_from_run(run: Any) -> dict[str, Any] | None:
    """A queued triage task for one failed run of a watched workflow, else None.

    Everything in a run object can come from a forked pull request, so only typed,
    allowlisted fields are kept and none of them is ever executed."""
    if not isinstance(run, dict) or run.get("status") not in (None, "completed"):
        return None
    run_id, attempt = _positive_int(run.get("id")), _positive_int(run.get("run_attempt", 1))
    path = run.get("path")
    if run_id is None or attempt is None or run.get("conclusion") not in FAILED_CONCLUSIONS:
        return None
    if path == SUPERVISOR_WORKFLOW or path not in WATCHED_WORKFLOWS:
        return None
    sha = run.get("head_sha") if isinstance(run.get("head_sha"), str) and _SHA.fullmatch(run["head_sha"]) else None
    name = WATCHED_WORKFLOWS[path]
    return {"id": f"FAIL-{run_id}-{attempt}", "kind": "failure_triage",
            "title": f"Triage failed {name} run {run_id}"[:240], "status": "queued", "attempts": 0,
            "max_attempts": 2, "lease": None, "last_error": None, "updated_at": None, "blocked_reason": None,
            "source": {"run_id": run_id, "run_attempt": attempt, "workflow_path": path, "workflow_name": name,
                       "conclusion": run["conclusion"], "event": _clean(run.get("event"), 40),
                       "head_branch": _clean(run.get("head_branch"), 255), "head_sha": sha,
                       "created_at": run.get("created_at") if isinstance(run.get("created_at"), str)
                       and _TIME.fullmatch(run["created_at"]) else None}}

def enqueue_failures(state: dict[str, Any], event_runs: list[Any], recent_runs: list[Any], *,
                     now_iso: str | None = None) -> list[str]:
    """Queue triage for failed runs. The triggering event is always considered; recent
    runs found by the catch-up scan only count from the watch start onward, so turning
    the feature on does not replay old history. Returns the IDs added."""
    validate_state(state)
    now_iso = now_iso or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not _TIME.fullmatch(now_iso): raise ValueError("now must be a UTC timestamp")
    since = state.setdefault("failure_watch_since", now_iso)
    if not isinstance(since, str) or not _TIME.fullmatch(since): raise ValueError("invalid failure watch start")
    candidates = [r for r in event_runs]
    candidates += [r for r in recent_runs if isinstance(r, dict) and isinstance(r.get("created_at"), str)
                   and _TIME.fullmatch(r["created_at"]) and r["created_at"] >= since]
    ids, added = {t["id"] for t in state["tasks"]}, []
    for run in candidates:
        task = failure_task_from_run(run)
        if task is None or task["id"] in ids: continue
        pending = sum(1 for t in state["tasks"] if t["kind"] == "failure_triage" and t["status"] in ("queued", "running"))
        if pending >= MAX_PENDING_FAILURES:
            state["dropped_failures"] = int(state.get("dropped_failures", 0)) + 1
            continue
        state["tasks"].append(task); ids.add(task["id"]); added.append(task["id"])
    finished = [t for t in state["tasks"] if t["kind"] == "failure_triage" and t["status"] in TERMINAL]
    if len(finished) > MAX_KEPT_FAILURES:
        drop = {t["id"] for t in finished[:len(finished) - MAX_KEPT_FAILURES]}
        state["tasks"] = [t for t in state["tasks"] if t["id"] not in drop]
    if added: state["revision"] += 1
    validate_state(state)
    return added

def _read_runs(path: Path | None) -> list[Any]:
    if path is None or not path.is_file() or not path.read_text(encoding="utf-8").strip(): return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("workflow_runs"), list): return data["workflow_runs"]
    return data if isinstance(data, list) else [data]

def load(path: Path):
    state = json.loads(path.read_text(encoding="utf-8")); validate_state(state); return state

def save(path: Path, state: dict[str, Any]):
    validate_state(state); path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8"); temp.replace(path)

def main():
    p=argparse.ArgumentParser(); p.add_argument("action", choices=("init","claim","finish","has-queued","enqueue-failures"))
    p.add_argument("--state", required=True, type=Path); p.add_argument("--seed", type=Path)
    p.add_argument("--run-id"); p.add_argument("--task-id"); p.add_argument("--success", choices=("true","false")); p.add_argument("--error", default="")
    p.add_argument("--result-file", type=Path); p.add_argument("--event-run", type=Path); p.add_argument("--recent-runs", type=Path)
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
            result=a.result_file.read_text(encoding="utf-8") if a.result_file and a.result_file.is_file() else None
            finish_task(state,a.task_id,a.run_id,success=a.success=="true",error=a.error,result=result); save(a.state,state)
            print(json.dumps({"finished":a.task_id,"success":a.success=="true"}))
        elif a.action=="enqueue-failures":
            added=enqueue_failures(state,_read_runs(a.event_run),_read_runs(a.recent_runs)); save(a.state,state)
            print(json.dumps({"queued_failures":added}))
        else: print("true" if has_queued(state) else "false")
    return 0

if __name__=="__main__": raise SystemExit(main())
