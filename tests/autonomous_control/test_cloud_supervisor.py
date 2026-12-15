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
 finish_task(s,"A","100",success=False,error="transient",now=11); assert s["tasks"][0]["status"]=="queued"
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
    assert 'cron: "*/5 * * * *"' in workflow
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


# --- Failure-triggered supervision -------------------------------------------------

import json as _json
import re as _re
import pytest as _pytest
from autonomous_control import cloud_supervisor as _cs
from autonomous_control.cloud_tasks import failure_triage, watched_by_supervisor

_SUPERVISOR = ROOT / ".github/workflows/cloud-autonomy-supervisor.yml"
_EVENT_DRIVEN = {"Cloud Autonomy Supervisor", "Autonomous Orchestrator Event Ledger", "Causal Engine Failure Responder"}


def _failed_run(run_id=49587742772, path=".github/workflows/browser-e2e.yml", **extra):
    run = {"id": run_id, "run_attempt": 1, "status": "completed", "conclusion": "failure", "path": path,
           "event": "push", "head_branch": "main", "head_sha": "693ba71" + "0" * 33,
           "created_at": "2026-12-15T16:19:45Z", "name": "Browser E2E"}
    run.update(extra)
    return run


def _state():
    return initial_state({"schema_version": 1, "queue_id": "t", "tasks": [
        {"id": "CLOUD-001", "kind": "contract_ci", "status": "queued"}]})


def test_trigger_list_matches_allowlist_and_real_workflow_names():
    listed = watched_by_supervisor(_SUPERVISOR.read_text())
    assert listed == set(_cs.WATCHED_WORKFLOWS.values())
    for path, name in _cs.WATCHED_WORKFLOWS.items():
        text = (ROOT / path).read_text()
        assert _re.search(r"(?m)^name:\s*(.+)$", text).group(1).strip().strip('"') == name


def test_supervisor_and_event_driven_control_plane_can_never_trigger_it():
    assert not _EVENT_DRIVEN & set(_cs.WATCHED_WORKFLOWS.values())
    assert _cs.SUPERVISOR_WORKFLOW not in _cs.WATCHED_WORKFLOWS
    assert _cs.failure_task_from_run(_failed_run(path=_cs.SUPERVISOR_WORKFLOW)) is None
    assert _cs.failure_task_from_run(_failed_run(path=".github/workflows/causal-engine-failure-responder.yml")) is None
    assert _cs.failure_task_from_run(_failed_run(path=".github/workflows/autonomous-orchestrator-ledger.yml")) is None


def test_successful_pipeline_runs_skip_the_job_and_concurrency_is_job_level():
    text = _SUPERVISOR.read_text()
    assert "github.event_name != 'workflow_run'" in text
    assert """contains(fromJSON('["failure","timed_out","startup_failure"]'), github.event.workflow_run.conclusion)""" in text
    assert not _re.search(r"(?m)^concurrency:", text), "workflow-level concurrency lets skipped runs displace failures"
    assert "    concurrency:\n      group: project-cloud-autonomy-supervisor\n      cancel-in-progress: false" in text


def test_event_payload_is_passed_through_env_not_interpolated_into_shell():
    text = _SUPERVISOR.read_text()
    assert "EVENT_RUN: ${{ github.event_name == 'workflow_run' && toJSON(github.event.workflow_run) || '' }}" in text
    run_lines = [l for l in text.splitlines() if "${{" in l and "github.event.workflow_run" in l]
    assert all(l.strip().startswith(("EVENT_RUN:", "|| contains(")) for l in run_lines)


@_pytest.mark.parametrize("change", [
    {"conclusion": "success"}, {"conclusion": "cancelled"}, {"conclusion": None}, {"status": "in_progress"},
    {"id": True}, {"id": 0}, {"id": "49587742772"}, {"run_attempt": 0},
    {"path": ".github/workflows/unknown.yml"}, {"path": None},
])
def test_failure_task_rejects_runs_that_are_not_watched_failures(change):
    assert _cs.failure_task_from_run(_failed_run(**change)) is None


def test_failure_task_keeps_only_typed_bounded_fields():
    task = _cs.failure_task_from_run(_failed_run(head_branch="main\n$(rm -rf /)" + "x" * 400,
                                                 head_sha="not-a-sha", created_at="yesterday", html_url="https://evil"))
    assert task["id"] == "FAIL-49587742772-1" and task["kind"] == "failure_triage"
    src = task["source"]
    assert src["workflow_name"] == "Browser E2E" and src["conclusion"] == "failure"
    assert "\n" not in src["head_branch"] and len(src["head_branch"]) == 255
    assert src["head_sha"] is None and src["created_at"] is None and "html_url" not in src
    assert task["max_attempts"] == 2


def test_event_run_is_queued_once_and_old_history_is_not_replayed():
    s = _state()
    old = _failed_run(run_id=11, created_at="2026-12-15T08:00:00Z")
    added = _cs.enqueue_failures(s, [_failed_run()], [old], now_iso="2026-12-15T17:00:00Z")
    assert added == ["FAIL-49587742772-1"]
    assert s["failure_watch_since"] == "2026-12-15T17:00:00Z"
    assert _cs.enqueue_failures(s, [_failed_run()], [], now_iso="2026-12-15T17:05:00Z") == []
    new = _failed_run(run_id=12, created_at="2026-12-15T17:03:00Z")
    assert _cs.enqueue_failures(s, [], [new, _failed_run(run_id=13, conclusion="success",
                                created_at="2026-12-15T17:04:00Z")], now_iso="2026-12-15T17:05:00Z") == ["FAIL-12-1"]
    assert s["failure_watch_since"] == "2026-12-15T17:00:00Z"


def test_pending_failures_are_capped_and_counted():
    s = _state()
    runs = [_failed_run(run_id=100 + i) for i in range(_cs.MAX_PENDING_FAILURES + 5)]
    added = _cs.enqueue_failures(s, runs, [], now_iso="2026-12-15T17:00:00Z")
    assert len(added) == _cs.MAX_PENDING_FAILURES and s["dropped_failures"] == 5


def test_finished_failure_history_is_pruned():
    s = _state()
    for i in range(_cs.MAX_KEPT_FAILURES + 3):
        _cs.enqueue_failures(s, [_failed_run(run_id=1000 + i)], [], now_iso="2026-12-15T17:00:00Z")
        task = claim_next(s, "7", now=1)
        while task and task["kind"] != "failure_triage":
            finish_task(s, task["id"], "7", success=True, now=1); task = claim_next(s, "7", now=1)
        finish_task(s, task["id"], "7", success=True, now=2, result="triaged")
    _cs.enqueue_failures(s, [], [], now_iso="2026-12-15T17:00:00Z")
    kept = [t for t in s["tasks"] if t["kind"] == "failure_triage"]
    assert len(kept) == _cs.MAX_KEPT_FAILURES and kept[0]["id"] == "FAIL-1003-1"


def test_failure_queue_drains_so_the_supervisor_stops_re_dispatching():
    s = _state()
    _cs.enqueue_failures(s, [_failed_run()], [], now_iso="2026-12-15T17:00:00Z")
    for _ in range(10):
        task = claim_next(s, "9", now=1)
        if task is None: break
        finish_task(s, task["id"], "9", success=False, now=2, error="boom")
    assert not has_queued(s)
    assert {t["status"] for t in s["tasks"]} == {"failed"}
    assert all(t["attempts"] == 2 for t in s["tasks"])


def test_claim_carries_source_and_finish_records_result():
    s = _state(); s["tasks"][0]["status"] = "succeeded"
    _cs.enqueue_failures(s, [_failed_run()], [], now_iso="2026-12-15T17:00:00Z")
    task = claim_next(s, "5", now=1)
    assert task["source"]["run_id"] == 49587742772
    finish_task(s, task["id"], "5", success=True, now=2, result="Failed job: webkit\x00")
    assert s["tasks"][-1]["result"] == "Failed job: webkit "


def test_state_with_tampered_failure_source_fails_closed():
    s = _state()
    _cs.enqueue_failures(s, [_failed_run()], [], now_iso="2026-12-15T17:00:00Z")
    s["tasks"][-1]["source"]["workflow_path"] = ".github/workflows/anything.yml"
    with _pytest.raises(ValueError): _cs.validate_state(s)


def test_enqueue_cli_reads_event_and_rest_listing(tmp_path):
    import subprocess, sys
    state = tmp_path / "queue.json"; save(state, _state())
    (tmp_path / "event.json").write_text(_json.dumps(_failed_run()))
    (tmp_path / "recent.json").write_text(_json.dumps({"total_count": 1, "workflow_runs": [_failed_run(run_id=5)]}))
    (tmp_path / "empty.json").write_text("")
    out = subprocess.run([sys.executable, "-m", "autonomous_control.cloud_supervisor", "enqueue-failures", "--state", str(state),
                          "--event-run", str(tmp_path / "event.json"), "--recent-runs", str(tmp_path / "recent.json")],
                         cwd=ROOT, capture_output=True, text=True, check=True)
    assert _json.loads(out.stdout) == {"queued_failures": ["FAIL-49587742772-1"]}
    subprocess.run([sys.executable, "-m", "autonomous_control.cloud_supervisor", "enqueue-failures", "--state", str(state),
                    "--event-run", str(tmp_path / "empty.json"), "--recent-runs", str(tmp_path / "recent.json")],
                   cwd=ROOT, capture_output=True, text=True, check=True)
    assert [t["id"] for t in load(state)["tasks"]] == ["CLOUD-001", "FAIL-49587742772-1"]


def _fake_fetch(later_conclusion="success"):
    calls = []
    def fetch(path):
        calls.append(path)
        if "/jobs" in path:
            return {"jobs": [
                {"name": "Browser E2E (chromium)", "conclusion": "success", "steps": []},
                {"name": "Browser E2E (webkit)", "conclusion": "failure", "steps": [
                    {"name": "Install Playwright webkit and OS dependencies", "conclusion": "failure"},
                    {"name": "Run tests", "conclusion": "skipped"}]}]}
        return {"workflow_runs": [{"id": 49589558898, "conclusion": later_conclusion},
                                  {"id": 49587742772, "conclusion": "failure"}]}
    return fetch, calls


def test_failure_triage_names_failed_steps_and_later_recovery():
    task = _cs.failure_task_from_run(_failed_run())
    fetch, calls = _fake_fetch()
    code, summary = failure_triage(task, "Gagan71-71/Project", fetch)
    assert code == 0
    assert "Failed job: Browser E2E (webkit) (failure): Install Playwright webkit and OS dependencies" in summary
    assert "Recovered: a later run 49589558898" in summary
    assert calls[0] == "repos/Gagan71-71/Project/actions/runs/49587742772/attempts/1/jobs?per_page=100"
    assert calls[1].startswith("repos/Gagan71-71/Project/actions/workflows/browser-e2e.yml/runs?branch=main&")
    assert all(not c.startswith(("-X", "POST")) for c in calls)


def test_failure_triage_reports_not_recovered_and_rejects_bad_input():
    task = _cs.failure_task_from_run(_failed_run())
    fetch, _ = _fake_fetch("failure")
    assert "Not yet recovered" in failure_triage(task, "Gagan71-71/Project", fetch)[1]
    assert failure_triage(task, "bad repo; rm", fetch)[0] == 2
    bad = dict(task, source=dict(task["source"], workflow_path=".github/workflows/x.yml"))
    assert failure_triage(bad, "Gagan71-71/Project", fetch)[0] == 2
    odd_branch = dict(task, source=dict(task["source"], head_branch="a b&c"))
    fetch2, calls2 = _fake_fetch()
    assert "Not yet recovered" in failure_triage(odd_branch, "Gagan71-71/Project", fetch2)[1]
    assert len(calls2) == 1
