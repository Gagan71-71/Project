"""Fixed, non-model cloud readiness tasks used by the supervisor."""
from __future__ import annotations
import argparse, json, re, subprocess, sys
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
TRUSTED_CONTROL_PLANE_WORKFLOWS = {
    "autonomy-control-contract-ci.yml",
    "autonomous-orchestrator-ledger.yml",
    "autonomous-ollama-gateway-triage.yml",
    "causal-engine-repair-agent.yml",
    "project-mac-runner-bootstrap.yml",
    "cloud-autonomy-supervisor.yml",
}

def workflow_lint() -> int:
    failures = []
    for name in sorted(TRUSTED_CONTROL_PLANE_WORKFLOWS):
        path = ROOT / ".github/workflows" / name
        if not path.is_file():
            failures.append(f"{path.relative_to(ROOT)}: required control-plane workflow is missing")
            continue
        for ref in re.findall(r"(?m)^\s*uses:\s*([^\s#]+)", path.read_text(encoding="utf-8")):
            if not re.fullmatch(r"[\w.-]+/[\w.-]+(?:/[\w.-]+)?@[0-9a-f]{40}", ref):
                failures.append(f"{path.relative_to(ROOT)}: action is not pinned to a full SHA: {ref}")
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    print("Active workflow action references are pinned to full commit SHAs.")
    print("Scope: trusted control-plane workflows only; application/experimental workflows are audited by their own CI.")
    return 0

def watched_by_supervisor(workflow_text: str) -> set[str]:
    """Workflow names listed under the supervisor's workflow_run trigger."""
    match = re.search(r"(?m)^  workflow_run:\n    workflows:\n((?:      - .+\n)+)", workflow_text)
    if not match: return set()
    return {re.sub(r'^      - "?(.*?)"?$', r"\1", line) for line in match.group(1).splitlines()}

def readiness_audit() -> int:
    required = [
        ".github/workflows/autonomous-orchestrator-ledger.yml",
        ".github/workflows/autonomous-ollama-gateway-triage.yml",
        ".github/workflows/causal-engine-repair-agent.yml",
        ".github/workflows/project-mac-runner-bootstrap.yml",
        "autonomous_control/github_ledger.py",
        "autonomous_control/ollama_gateway.py",
        "autonomous_control/repair_policy.py",
    ]
    missing = [name for name in required if not (ROOT / name).is_file()]
    if missing:
        print("Missing components: " + ", ".join(missing), file=sys.stderr)
        return 1
    repair = (ROOT / ".github/workflows/causal-engine-repair-agent.yml").read_text(encoding="utf-8")
    if 'CODE_GATE: "false"' not in repair or "ENABLE_CLAUDE_REPAIR" not in repair or "AUTONOMOUS_REPAIR_LIVE_ACCEPTED" not in repair:
        print("Repair authorization guards are missing or changed.", file=sys.stderr)
        return 1
    supervisor = (ROOT / ".github/workflows/cloud-autonomy-supervisor.yml").read_text(encoding="utf-8")
    if "runs-on: ubuntu-24.04" not in supervisor or "self-hosted" in supervisor:
        print("Cloud supervisor must use a GitHub-hosted runner only.", file=sys.stderr)
        return 1
    from autonomous_control.cloud_supervisor import WATCHED_WORKFLOWS
    if "Cloud Autonomy Supervisor" in WATCHED_WORKFLOWS.values() or watched_by_supervisor(supervisor) != set(WATCHED_WORKFLOWS.values()):
        print("Cloud supervisor failure triggers must match the allowlist and never include itself.", file=sys.stderr)
        return 1
    if "ANTHROPIC_API_KEY" in supervisor or "OPENAI_API_KEY" in supervisor:
        print("Hosted model API credentials are forbidden in this zero-budget supervisor.", file=sys.stderr)
        return 1
    print("Required control-plane components present; cloud runner and repair gates verified.")
    return 0

def _gh_api(path: str) -> Any:
    out = subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True, timeout=60)
    return json.loads(out.stdout)

def _plain(value: Any, limit: int = 120) -> str:
    return "".join(ch if ch.isprintable() else " " for ch in str(value or "")).replace("|", "/")[:limit]

def failure_triage(task: dict[str, Any], repo: str, fetch: Callable[[str], Any] = _gh_api) -> tuple[int, str]:
    """Read-only triage of one failed run: which jobs and steps failed, and whether a
    later run of the same workflow on the same branch has already passed. It never
    checks out or runs the failing code, re-runs jobs, comments, repairs or merges."""
    from autonomous_control.cloud_supervisor import WATCHED_WORKFLOWS
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo or ""):
        return 2, "Invalid repository name."
    source = task.get("source") if isinstance(task, dict) else None
    if not isinstance(source, dict) or source.get("workflow_path") not in WATCHED_WORKFLOWS:
        return 2, "Task has no allowlisted failure source."
    run_id, attempt = source.get("run_id"), source.get("run_attempt", 1)
    if not all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in (run_id, attempt)):
        return 2, "Task has an invalid run reference."
    workflow_file = source["workflow_path"].rsplit("/", 1)[-1]
    jobs = fetch(f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100").get("jobs", [])
    failed = []
    for job in jobs:
        if job.get("conclusion") in ("failure", "timed_out", "cancelled", "startup_failure"):
            steps = [_plain(s.get("name")) for s in job.get("steps") or [] if s.get("conclusion") == "failure"]
            failed.append(f"{_plain(job.get('name'))} ({job.get('conclusion')})" + (f": {', '.join(steps[:5])}" if steps else ""))
    recovered = None
    branch = source.get("head_branch")
    if isinstance(branch, str) and branch and re.fullmatch(r"[\w./-]{1,255}", branch):
        later = fetch(f"repos/{repo}/actions/workflows/{workflow_file}/runs?branch={branch}&status=completed&per_page=10")
        for run in later.get("workflow_runs", []):
            if isinstance(run.get("id"), int) and run["id"] > run_id and run.get("conclusion") == "success":
                recovered = run["id"]; break
    lines = [f"{source.get('workflow_name')} run {run_id} (attempt {attempt}) on {_plain(branch) or 'unknown branch'}: {source.get('conclusion')}."]
    lines += [f"Failed job: {item}" for item in failed[:10]] or ["No failed job was listed for this attempt."]
    lines.append(f"Recovered: a later run {recovered} on the same branch passed." if recovered
                 else "Not yet recovered: no later passing run on the same branch.")
    return 0, "\n".join(lines)

def main() -> int:
    parser=argparse.ArgumentParser()
    parser.add_argument("task", choices=("workflow-lint","readiness-audit","failure-triage"))
    parser.add_argument("--task-file", type=Path); parser.add_argument("--repo"); parser.add_argument("--out", type=Path)
    args=parser.parse_args()
    if args.task=="failure-triage":
        if args.task_file is None or args.repo is None: parser.error("--task-file and --repo are required")
        code, summary = failure_triage(json.loads(args.task_file.read_text(encoding="utf-8")), args.repo)
        print(summary)
        if args.out: args.out.write_text(summary + "\n", encoding="utf-8")
        return code
    return workflow_lint() if args.task=="workflow-lint" else readiness_audit()

if __name__=="__main__":
    raise SystemExit(main())
