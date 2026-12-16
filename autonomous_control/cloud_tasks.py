"""Fixed, non-model cloud readiness tasks used by the supervisor."""
from __future__ import annotations
import argparse, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRUSTED_CONTROL_PLANE_WORKFLOWS = {
    "autonomy-control-contract-ci.yml",
    "autonomous-orchestrator-ledger.yml",
    "autonomous-ollama-gateway-triage.yml",
    "causal-engine-repair-agent.yml",
    "project-mac-runner-bootstrap.yml",
    "cloud-autonomy-supervisor.yml",
    "project-prompt-intake.yml",
    "project-engineering-task.yml",
    "project-merge-readiness.yml",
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

def readiness_audit() -> int:
    required = [
        ".github/workflows/autonomous-orchestrator-ledger.yml",
        ".github/workflows/autonomous-ollama-gateway-triage.yml",
        ".github/workflows/causal-engine-repair-agent.yml",
        ".github/workflows/project-mac-runner-bootstrap.yml",
        "autonomous_control/github_ledger.py",
        "autonomous_control/ollama_gateway.py",
        "autonomous_control/repair_policy.py",
        ".github/workflows/project-prompt-intake.yml",
        ".github/workflows/project-engineering-task.yml",
        ".github/workflows/project-merge-readiness.yml",
        "autonomous_control/prompt_intake.py",
        "autonomous_control/judge_policy.py",
        "autonomous_control/notifications.py",
        "autonomous_control/task_spec.py",
        "autonomous_control/event_ledger.py",
        "autonomous_control/rca_contract.py",
        "autonomous_control/review_judge.py",
        "autonomous_control/repair_controller.py",
        "autonomous_control/notification_outbox.py",
        "autonomous_control/cloud_lifecycle.py",
    ]
    missing = [name for name in required if not (ROOT / name).is_file()]
    if missing:
        print("Missing components: " + ", ".join(missing), file=sys.stderr)
        return 1
    repair = (ROOT / ".github/workflows/causal-engine-repair-agent.yml").read_text(encoding="utf-8")
    if 'CODE_GATE: "false"' not in repair or "ENABLE_CLAUDE_REPAIR" not in repair or "AUTONOMOUS_REPAIR_LIVE_ACCEPTED" not in repair:
        print("Repair authorization guards are missing or changed.", file=sys.stderr)
        return 1
    controller = (ROOT / "autonomous_control/repair_controller.py").read_text(encoding="utf-8")
    if 'if mode != "simulation":' not in controller or "def merge" in controller or "def deploy" in controller:
        print("The repair controller must stay simulation-only with no merge or deploy operation.", file=sys.stderr)
        return 1
    supervisor = (ROOT / ".github/workflows/cloud-autonomy-supervisor.yml").read_text(encoding="utf-8")
    if "runs-on: ubuntu-24.04" not in supervisor or "self-hosted" in supervisor:
        print("Cloud supervisor must use a GitHub-hosted runner only.", file=sys.stderr)
        return 1
    if "ANTHROPIC_API_KEY" in supervisor or "OPENAI_API_KEY" in supervisor:
        print("Hosted model API credentials are forbidden in this zero-budget supervisor.", file=sys.stderr)
        return 1
    for name in ("project-prompt-intake.yml", "project-engineering-task.yml", "project-merge-readiness.yml"):
        text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
        if "self-hosted" in text or "ANTHROPIC_API_KEY" in text or "OPENAI_API_KEY" in text:
            print(f"{name} must stay on hosted runners without paid model API keys.", file=sys.stderr)
            return 1
        if re.search(r"(?i)gh pr merge|/merge\b|pulls/[^ ]*/merge|enable_auto_merge|auto_merge", text):
            print(f"{name} must never merge.", file=sys.stderr)
            return 1
    print("Required control-plane components present; cloud runner and repair gates verified.")
    return 0

def main() -> int:
    parser=argparse.ArgumentParser()
    parser.add_argument("task", choices=("workflow-lint","readiness-audit"))
    task=parser.parse_args().task
    return workflow_lint() if task=="workflow-lint" else readiness_audit()

if __name__=="__main__":
    raise SystemExit(main())
