"""Safety contracts for the ChatGPT -> Project engineering workflows (text-level, stdlib only)."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
WF = ROOT / ".github/workflows"
PROJECT = ["project-prompt-intake.yml", "project-engineering-task.yml", "project-merge-readiness.yml"]
ALL = PROJECT + ["cloud-autonomy-supervisor.yml"]


def text(name):
    return (WF / name).read_text(encoding="utf-8")


def jobs(name):
    """Split a workflow into {job_name: job_text} by two-space-indented keys under jobs:."""
    body = text(name).split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([a-z_-]+):\n", body)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


def run_blocks(name):
    lines = text(name).splitlines()
    blocks, i = [], 0
    while i < len(lines):
        m = re.match(r"^(\s*)(?:- )?run: \|?\s*(.*)$", lines[i])
        if m:
            indent = len(m.group(1))
            block = [m.group(2)]
            i += 1
            while i < len(lines) and (not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) > indent):
                block.append(lines[i]); i += 1
            blocks.append("\n".join(block))
            continue
        i += 1
    return blocks


@pytest.mark.parametrize("name", ALL)
def test_hosted_runners_pinned_actions_no_paid_keys(name):
    t = text(name)
    assert "self-hosted" not in t and "macos" not in t.lower()
    assert "ANTHROPIC_API_KEY" not in t and "OPENAI_API_KEY" not in t
    assert "pull_request_target" not in t
    for ref in re.findall(r"(?m)^\s*(?:- )?uses:\s*([^\s#]+)", t):
        assert re.fullmatch(r"[\w.-]+/[\w.-]+(?:/[\w.-]+)?@[0-9a-f]{40}", ref), ref


@pytest.mark.parametrize("name", ALL)
def test_never_merges_deploys_or_touches_network_policy(name):
    # Executable content only: comments explain what the workflow does NOT do.
    code = "\n".join(re.sub(r"\s+#.*$", "", line) for line in text(name).splitlines()
                     if not line.lstrip().startswith("#")).lower()
    for forbidden in (r"gh pr merge", r"/merge\b", r"auto_?merge", r"\bdeploy(ments?)?\b", r"tailscale", r"\bacls?\b",
                      r"enable_claude_repair", r"code_gate", r"autonomous_repair_live_accepted"):
        assert not re.search(forbidden, code), forbidden


@pytest.mark.parametrize("name", PROJECT)
def test_default_permissions_are_empty_and_every_job_is_bounded(name):
    assert "\npermissions: {}\n" in text(name)
    for job, body in jobs(name).items():
        assert "timeout-minutes:" in body, job
        assert "runs-on: ubuntu-24.04" in body, job


@pytest.mark.parametrize("name", ALL)
def test_shell_never_interpolates_expressions(name):
    for block in run_blocks(name):
        assert "${{" not in block, block[:200]


def test_intake_takes_untrusted_issue_text_only_through_files():
    t = text("project-prompt-intake.yml")
    assert "github.event.issue.body" not in t and "github.event.issue.title }}" not in t
    assert "ref: main" in t
    assert "PROJECT_INTAKE_ALLOWED_LOGINS" in t


def test_engineering_job_isolation():
    j = jobs("project-engineering-task.yml")
    assert set(j) == {"claim", "implement", "verify", "judge", "publish", "finalize"}
    # Only the agent and judge steps see the subscription token; never the job running tests.
    assert "secrets." not in j["verify"] and "contents: read" in j["verify"]
    assert "persist-credentials: false" in j["verify"] and "cache:" not in j["verify"]
    assert "persist-credentials: false" in j["implement"] and "persist-credentials: false" in j["judge"]
    assert "contents: read" in j["implement"] and "contents: read" in j["judge"]
    # Publication never executes repository code.
    for forbidden in ("pip install", "pytest", "python -m autonomous_control", "PYTHONPATH"):
        assert forbidden not in j["publish"], forbidden
    assert "-F draft=true" in j["publish"]


def test_work_dir_is_outside_the_checkout_and_artifact_safe():
    # upload-artifact rejects any path containing "." or ".." segments, so the work
    # directory must be an absolute path under the runner's temp directory, set before use.
    src = text("project-engineering-task.yml")
    assert "/../" not in src
    for name, job in jobs("project-engineering-task.yml").items():
        if "WORK_DIR" not in job:
            continue
        steps = job.split("steps:\n", 1)[1]
        first = steps.split("\n      - ", 2)[0]
        assert 'echo "WORK_DIR=$RUNNER_TEMP/project-work" >> "$GITHUB_ENV"' in first, name


def test_every_failure_path_escalates_on_the_last_attempt():
    # A task that runs out of attempts must end blocked with one notice, never "failed"
    # silently. Each failure branch of the finalize decision therefore escalates on last_try.
    decide = jobs("project-engineering-task.yml")["finalize"]
    branch = decide.split('elif env["IMPLEMENT"] != "success" or not meta:', 1)[1].split("elif ", 1)[0]
    assert 'outcome = "blocked" if last_try else "retry"' in branch
    assert 'kind = "repeated_failure" if last_try else ""' in branch
    assert decide.count('"blocked" if last_try else "retry"') >= 4


def test_no_schedules_and_backstop_is_dispatched_where_events_are_missing():
    # Runs started with the workflow token send no workflow_run event, so the supervisor is
    # dispatched by the workflows that leave work for it, never by a cron schedule.
    for name in ALL:
        assert "schedule:" not in text(name) and "cron:" not in text(name), name
    sup = "actions/workflows/cloud-autonomy-supervisor.yml/dispatches"
    assert sup in jobs("project-engineering-task.yml")["finalize"]
    assert sup in text("project-merge-readiness.yml")
    on_block = text("cloud-autonomy-supervisor.yml").split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    assert set(re.findall(r"^  ([a-z_]+):", on_block, re.M)) == {"workflow_run", "workflow_dispatch"}
    assert 'workflows: ["Project Prompt Intake"]' in on_block and "branches: [main]" in on_block


def test_published_prs_get_a_bounded_readiness_wait():
    fin = jobs("project-engineering-task.yml")["finalize"]
    step = fin.split("Start merge readiness for the published PR", 1)[1].split("\n      - name:", 1)[0]
    assert "if: steps.decide.outputs.outcome == 'published'\n" in step
    assert "project-merge-readiness.yml/dispatches" in step
    ready = text("project-merge-readiness.yml")
    assert 'CI_WAIT_SECONDS: "3000"' in ready and "timeout-minutes: 60" in ready
    assert "sleep 60" in ready and 'EVENT_NAME" == "workflow_dispatch"' in ready
    assert "required CI did not finish within" in ready  # a wait that runs out escalates
    assert "group: project-merge-readiness-${{ inputs.task_id" in ready


def test_agent_and_judge_tool_scopes():
    t = text("project-engineering-task.yml")
    agent = '--allowedTools "Read,Edit,Write,Glob,Grep,Bash(git diff:*),Bash(git status:*),Bash(git log:*)"'
    assert agent in t and '--allowedTools "Read,Write"' in t
    assert t.count("claude_code_oauth_token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}") == 2
    assert "--max-turns 60" in t and "--max-turns 15" in t
    assert "judge-instructions.md" in t and "engineering-instructions.md" in t
    assert "sha256sum -c -" in t  # patch, manifest and verdict digests are re-checked


def test_trusted_instructions_and_controller_come_from_main():
    t = text("project-engineering-task.yml")
    assert t.count("ref: ${{ github.sha }}") == 2 and "github.ref == 'refs/heads/main'" in t


def test_readiness_never_checks_out_pr_code():
    t = text("project-merge-readiness.yml")
    assert "ref: main" in t and "head_sha }}" not in t and "pull_request" not in t.split("jobs:")[0].replace(
        "pull-requests", "")
    assert "startsWith(github.event.workflow_run.head_branch, 'project/task-eng-')" in t
    assert "head_repository.full_name == github.repository" in t
    assert "gh pr ready" in t  # ready for review only


def test_repair_gates_remain_closed():
    repair = text("causal-engine-repair-agent.yml")
    assert 'CODE_GATE: "false"' in repair
    assert "ENABLE_CLAUDE_REPAIR" in repair and "AUTONOMOUS_REPAIR_LIVE_ACCEPTED" in repair


def test_judge_instructions_bind_the_contract():
    judge = (ROOT / ".github/claude/judge-instructions.md").read_text(encoding="utf-8")
    for key in ("ready_for_merge", "needs_changes", "human_intervention_required", "insufficient_evidence",
                "patch_sha256", "evidence_refs", "rejected_claims", "reviewed_files"):
        assert key in judge
    agent = (ROOT / ".github/claude/engineering-instructions.md").read_text(encoding="utf-8")
    assert "plan.md" in agent and "untrusted" in agent.lower()
