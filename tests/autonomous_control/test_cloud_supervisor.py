from __future__ import annotations
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from autonomous_control.cloud_supervisor import claim_next,finish_task,has_queued,initial_state,load,save

def seed():
 return {"schema_version":1,"queue_id":"test","tasks":[
  {"id":"A","kind":"contract_ci","status":"queued","max_attempts":2},
  {"id":"B","kind":"readiness_audit","status":"blocked"}]}

def test_claim_and_complete_require_owning_run():
 s=initial_state(seed()); t=claim_next(s,"100",now=10); assert t["id"]=="A"
 try: finish_task(s,"A","101",success=True,now=11)
 except ValueError as e: assert "lease" in str(e)
 else: raise AssertionError("foreign run completed task")
 finish_task(s,"A","100",success=True,now=12); assert s["tasks"][0]["status"]=="succeeded"
 assert not has_queued(s)

def test_failure_retries_only_to_bounded_limit():
 s=initial_state(seed()); claim_next(s,"100",now=10)
 finish_task(s,"A","100",success=False,error="transient",now=11); assert s["tasks"][0]["status"]=="retrying"
 claim_next(s,"101",now=12); finish_task(s,"A","101",success=False,error="still broken",now=13)
 assert s["tasks"][0]["status"]=="failed" and not has_queued(s)

def test_expired_lease_recovers_but_charges_attempt():
 s=initial_state(seed()); claim_next(s,"100",now=10,lease_seconds=5)
 t=claim_next(s,"101",now=16); assert t["id"]=="A"
 assert s["tasks"][0]["attempts"]==2 and s["tasks"][0]["lease"]["run_id"]=="101"

def test_blocked_tasks_are_never_claimed():
 s=initial_state(seed()); assert claim_next(s,"100",now=10)["id"]=="A"
 assert claim_next(s,"101",now=10) is None

def test_state_round_trips_atomically(tmp_path):
 p=tmp_path/"runtime"/"queue.json"; s=initial_state(seed()); save(p,s); assert load(p)==s

def test_unknown_task_kind_and_bad_run_id_fail_closed():
 bad=seed(); bad["tasks"][0]["kind"]="arbitrary_shell"
 try: initial_state(bad)
 except ValueError: pass
 else: raise AssertionError("unsupported kind accepted")
 s=initial_state(seed())
 try: claim_next(s,"notnumeric")
 except ValueError: pass
 else: raise AssertionError("invalid run ID accepted")


def test_seed_rejects_arbitrary_execution_kind():
    seed_data=seed()
    seed_data["tasks"][0]["kind"]="shell"
    try: initial_state(seed_data)
    except ValueError: pass
    else: raise AssertionError("arbitrary task kind was accepted")


def test_supervisor_workflow_is_cloud_hosted_and_never_enables_repairs():
    workflow=(ROOT/".github/workflows/cloud-autonomy-supervisor.yml").read_text()
    # Event-driven: no schedule; intake completion and manual dispatch start it.
    assert "schedule:" not in workflow and "cron:" not in workflow
    assert 'workflows: ["Project Prompt Intake"]' in workflow and "workflow_dispatch:" in workflow
    assert "runs-on: ubuntu-24.04" in workflow
    assert "self-hosted" not in workflow
    assert "contents: write" in workflow and "actions: write" in workflow
    assert "ANTHROPIC_API_KEY" not in workflow and "OPENAI_API_KEY" not in workflow
    assert "push origin HEAD:refs/heads/autonomous-state" in workflow
    assert "CODE_GATE: true" not in workflow
    assert "AUTONOMOUS_REPAIR_LIVE_ACCEPTED: true" not in workflow


def test_seed_keeps_mac_dependent_work_blocked():
    import json
    queue=json.loads((ROOT/"autonomous_control/cloud_task_queue.seed.json").read_text())
    mac=next(task for task in queue["tasks"] if task["id"]=="MAC-001")
    assert mac["status"]=="blocked"
    assert "Mac" in mac["blocked_reason"]


def _continue_step_script() -> str:
    # The supervisor's own contract_ci task installs only pytest, so read the
    # step's run block as text instead of importing a YAML parser.
    lines = (ROOT / ".github/workflows/cloud-autonomy-supervisor.yml").read_text().splitlines()
    start = lines.index("      - name: Continue queue when more cloud-safe tasks remain")
    run = next(i for i in range(start, len(lines)) if lines[i].strip() == "run: |")
    body = []
    for line in lines[run + 1:]:
        if line.strip() and not line.startswith(" " * 10):
            break
        body.append(line[10:])
    assert any("has-queued" in line for line in body)
    return "\n".join(body) + "\n"


def _run_continue_step(tmp_path, state) -> list[str]:
    """Run the workflow's real continue step with a stub gh that records calls."""
    import os, stat, subprocess, sys
    bin_dir = tmp_path / "bin"; bin_dir.mkdir()
    calls = tmp_path / "gh-calls.txt"
    gh = bin_dir / "gh"
    gh.write_text(f'#!/usr/bin/env bash\necho "$*" >> "{calls}"\n')
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    (bin_dir / "python").symlink_to(sys.executable)
    state_file = tmp_path / "queue.json"; save(state_file, state)
    env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", STATE_FILE=str(state_file),
               GITHUB_REPOSITORY="owner/repo", GH_TOKEN="unused")
    result = subprocess.run(["bash", "-e", "-c", _continue_step_script()], cwd=ROOT, env=env,
                            capture_output=True, text=True, check=True)
    assert result.returncode == 0
    return calls.read_text().splitlines() if calls.exists() else []


def test_continue_step_stops_when_every_task_is_finished(tmp_path):
    # Regression: has-queued exits 0 whether it prints true or false, and the step
    # used its exit status, so a drained queue re-dispatched itself without end.
    s = initial_state(seed())
    while (task := claim_next(s, "11", now=1)) is not None:
        finish_task(s, task["id"], "11", success=True, now=2)
    assert not has_queued(s)
    assert _run_continue_step(tmp_path, s) == []


def test_continue_step_dispatches_while_a_task_is_queued(tmp_path):
    s = initial_state(seed())
    assert has_queued(s)
    calls = _run_continue_step(tmp_path, s)
    assert len(calls) == 1
    assert "actions/workflows/cloud-autonomy-supervisor.yml/dispatches" in calls[0]


def test_has_queued_cli_prints_its_answer(tmp_path):
    import subprocess, sys
    s = initial_state(seed())
    while (task := claim_next(s, "11", now=1)) is not None:
        finish_task(s, task["id"], "11", success=True, now=2)
    state_file = tmp_path / "queue.json"; save(state_file, s)
    out = subprocess.run([sys.executable, "-m", "autonomous_control.cloud_supervisor", "has-queued",
                          "--state", str(state_file)], cwd=ROOT, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "false"
