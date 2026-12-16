"""Regression tests for issue #190 (ledger run 49891241380 failed at eb5927a).

Real sequence, read from the GitHub API and the job log:

* run 49888132405 ("Causal Engine Autonomous QA"), attempt 1 completed with
  ``failure`` at 2026-12-16T19:59:31Z and sent ``workflow_run: completed``;
* attempt 2 of the same run was started at 19:59:38Z (a re-run);
* the ledger job read ``GET /actions/runs/49888132405`` at 19:59:43Z, which returns
  the *latest* attempt (2, ``in_progress``), and stopped in "Build the completion
  event for the requested run" with ``::error::that run has not completed yet``.

The fix reads ``/actions/runs/{id}/attempts/{attempt}`` and refuses any other attempt.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import completion_event as ce  # noqa: E402
from autonomous_control.event_normalizer import normalize_workflow_run  # noqa: E402

REPO = "Gagan71-71/Project"
RUN_ID = 49888132405
SHA = "ad09c613e5f7bba6db674adedf4649c8a1fe95d5"
WORKFLOWS = ROOT / ".github/workflows"
WORKFLOW = {"id": 446251349, "name": "Causal Engine Autonomous QA",
            "path": ".github/workflows/causal-engine-autonomous-qa.yml", "state": "active"}


def _run(attempt: int, status: str, conclusion: str | None, updated_at: str) -> dict:
    return {"id": RUN_ID, "run_attempt": attempt, "status": status, "conclusion": conclusion,
            "workflow_id": WORKFLOW["id"], "path": WORKFLOW["path"],
            "name": "QA pull_request feature/expert-labelled-validation", "event": "pull_request",
            "head_sha": SHA, "head_branch": "feature/expert-labelled-validation",
            "head_repository": {"full_name": REPO}, "updated_at": updated_at,
            "html_url": f"https://github.com/{REPO}/actions/runs/{RUN_ID}"}


ATTEMPT_1 = _run(1, "completed", "failure", "2026-12-16T19:59:31Z")      # what completed
LATEST_AT_READ_TIME = _run(2, "in_progress", None, "2026-12-16T19:59:38Z")  # what /runs/{id} returned


def test_issue_190_reading_the_latest_attempt_cannot_build_the_completed_event():
    # Old behaviour: no attempt pinned, latest attempt still running -> the run "has not completed".
    with pytest.raises(ce.CompletionEventError, match="has not completed yet.*run_attempt"):
        ce.build_completion_payload(LATEST_AT_READ_TIME, WORKFLOW, repository=REPO, run_id=RUN_ID)
    # With the attempt pinned, a latest-attempt object is refused instead of being misrecorded.
    with pytest.raises(ce.CompletionEventError, match="attempt 2, not the completed attempt 1"):
        ce.build_completion_payload(LATEST_AT_READ_TIME, WORKFLOW, repository=REPO, run_id=RUN_ID,
                                    run_attempt=1)


def test_issue_190_the_exact_attempt_builds_the_event_for_the_attempt_that_completed():
    assert ce.run_api_path(REPO, RUN_ID, 1) == f"repos/{REPO}/actions/runs/{RUN_ID}/attempts/1"
    payload = ce.build_completion_payload(ATTEMPT_1, WORKFLOW, repository=REPO, run_id=str(RUN_ID),
                                          run_attempt="1")
    event = normalize_workflow_run(payload, expected_repository=REPO)
    assert event["event_id"] == f"{REPO}:{RUN_ID}:1"
    assert (event["conclusion"], event["head_sha"]) == ("failure", SHA)
    assert event["completed_at"] == "2026-12-16T19:59:31Z"
    assert event["workflow_name"] == "Causal Engine Autonomous QA"


def test_manual_replay_without_an_attempt_reads_the_run_and_needs_a_completed_latest_attempt():
    assert ce.run_api_path(REPO, RUN_ID, "") == f"repos/{REPO}/actions/runs/{RUN_ID}"
    latest_done = _run(2, "completed", "success", "2026-12-16T20:07:02Z")
    payload = ce.build_completion_payload(latest_done, WORKFLOW, repository=REPO, run_id=RUN_ID)
    assert normalize_workflow_run(payload)["event_id"] == f"{REPO}:{RUN_ID}:2"


@pytest.mark.parametrize("bad", [
    {"run_id": "123; rm -rf /"}, {"run_id": ""}, {"run_attempt": "0"}, {"run_attempt": "-1"},
    {"run_attempt": "1 2"}])
def test_path_inputs_are_digits_only(bad):
    args = {"run_id": RUN_ID, "run_attempt": "1"} | bad
    with pytest.raises(ce.CompletionEventError):
        ce.run_api_path(REPO, args["run_id"], args["run_attempt"])


def test_a_different_run_or_a_malformed_attempt_is_refused():
    with pytest.raises(ce.CompletionEventError, match="not the requested run"):
        ce.build_completion_payload(ATTEMPT_1, WORKFLOW, repository=REPO, run_id=RUN_ID + 1, run_attempt=1)
    with pytest.raises(ce.CompletionEventError, match="no valid run_attempt"):
        ce.build_completion_payload(ATTEMPT_1 | {"run_attempt": True}, WORKFLOW, repository=REPO,
                                    run_id=RUN_ID)


def test_cli_writes_payload_and_normalized_event_and_fails_closed(tmp_path):
    run_file, wf_file = tmp_path / "run.json", tmp_path / "workflow.json"
    wf_file.write_text(json.dumps(WORKFLOW))
    base = [sys.executable, "-m", "autonomous_control.completion_event", "build", "--run-file", str(run_file),
            "--workflow-file", str(wf_file), "--repository", REPO, "--run-id", str(RUN_ID),
            "--run-attempt", "1", "--output", str(tmp_path / "payload.json"),
            "--normalized-output", str(tmp_path / "event.json")]
    run_file.write_text(json.dumps(LATEST_AT_READ_TIME))
    failed = subprocess.run(base, cwd=ROOT, capture_output=True, text=True)
    assert failed.returncode == 1 and "::error::" in failed.stderr
    assert not (tmp_path / "payload.json").exists() and not (tmp_path / "event.json").exists()
    run_file.write_text(json.dumps(ATTEMPT_1))
    ok = subprocess.run(base, cwd=ROOT, capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    assert json.loads((tmp_path / "event.json").read_text())["run_attempt"] == 1
    path = subprocess.run([sys.executable, "-m", "autonomous_control.completion_event", "path", "--repository",
                           REPO, "--run-id", str(RUN_ID), "--run-attempt", "1"], cwd=ROOT,
                          capture_output=True, text=True)
    assert path.stdout.strip().endswith("/actions/runs/49888132405/attempts/1")


@pytest.mark.parametrize("name", ["autonomous-orchestrator-ledger.yml", "autonomous-ollama-gateway-triage.yml"])
def test_ledger_and_triage_workflows_read_the_exact_attempt(name):
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    # The defect: a direct read of the run (= latest attempt) to build the event.
    assert not re.search(r'gh api "repos/\$GITHUB_REPOSITORY/actions/runs/\$RUN_ID"', text)
    assert "autonomous_control.completion_event path" in text and '--run-attempt "$RUN_ATTEMPT"' in text
    assert "autonomous_control.completion_event build" in text
    assert 'gh api "repos/$GITHUB_REPOSITORY/actions/workflows/$WORKFLOW_ID"' in text  # normalizer needs it
    assert '[[ -z "$RUN_ATTEMPT" || "$RUN_ATTEMPT" =~ ^[0-9]{1,3}$ ]]' in text


def test_ledger_workflow_takes_the_attempt_from_the_trigger():
    text = (WORKFLOWS / "autonomous-orchestrator-ledger.yml").read_text(encoding="utf-8")
    assert "RUN_ATTEMPT: ${{ github.event.workflow_run.run_attempt || inputs.run_attempt }}" in text
    assert "run_attempt:" in text.split("\npermissions:", 1)[0]
