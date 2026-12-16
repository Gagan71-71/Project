"""Build the workflow_run completion payload for one exact run attempt.

The event-ledger workflow is triggered by ``workflow_run: completed`` and then
re-reads the run from the REST API (the same code path serves manual replay).
``GET /actions/runs/{id}`` always describes the run's *latest* attempt. When the
owner (or GitHub) starts a re-run within seconds of the completion, that read
returns the new attempt, still ``in_progress``, and the event for the attempt
that actually completed can no longer be built. That is what failed run
49891241380 (issue #190): attempt 1 of run 49888132405 completed at 19:59:31Z,
attempt 2 started at 19:59:38Z, and the ledger read the run at 19:59:43Z.

The fix is to read ``GET /actions/runs/{id}/attempts/{attempt}`` whenever the
attempt is known (always for ``workflow_run`` events) and to refuse a run object
that describes a different run or attempt, so a later attempt can never be
recorded under the identity of an earlier one (or the other way round).

The output is the raw webhook-shaped payload ``event_normalizer`` expects,
including the workflow definition looked up by the run's numeric workflow_id.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from .event_contract import EventContractError
from .event_normalizer import normalize_workflow_run

DIGITS = re.compile(r"^[0-9]{1,20}$")


class CompletionEventError(ValueError):
    """The run object cannot be turned into a completion event for the requested attempt."""


def run_api_path(repository: str, run_id: str | int, run_attempt: str | int | None = None) -> str:
    """REST path for the exact attempt when it is known, else the run (latest attempt)."""
    if not DIGITS.fullmatch(str(run_id)):
        raise CompletionEventError("run_id must be digits only")
    base = f"repos/{repository}/actions/runs/{run_id}"
    if run_attempt in (None, ""):
        return base
    if not DIGITS.fullmatch(str(run_attempt)) or int(run_attempt) < 1:
        raise CompletionEventError("run_attempt must be a positive integer")
    return f"{base}/attempts/{int(run_attempt)}"


def build_completion_payload(run: Any, workflow: Any, *, repository: str, run_id: str | int,
                             run_attempt: str | int | None = None) -> dict[str, Any]:
    """Return ``{"action": "completed", "repository", "workflow", "workflow_run"}``.

    ``run_attempt`` is the attempt the triggering event reported (or the owner
    asked to replay). The run object must describe exactly that run and attempt
    and must have completed.
    """
    if not isinstance(run, dict) or not isinstance(workflow, dict):
        raise CompletionEventError("run and workflow must be JSON objects")
    if str(run.get("id")) != str(run_id):
        raise CompletionEventError(f"the API returned run {run.get('id')!r}, not the requested run {run_id}")
    attempt = run.get("run_attempt")
    if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1:
        raise CompletionEventError("run has no valid run_attempt")
    if run_attempt not in (None, "") and attempt != int(run_attempt):
        raise CompletionEventError(
            f"the API returned attempt {attempt}, not the completed attempt {int(run_attempt)}; "
            "read /actions/runs/{id}/attempts/{attempt} instead of the latest attempt")
    if run.get("status") != "completed":
        hint = "" if run_attempt not in (None, "") else (
            "; the latest attempt is still running - replay with the run_attempt of the completed attempt")
        raise CompletionEventError(f"attempt {attempt} of run {run_id} has not completed yet{hint}")
    return {
        "action": "completed",
        "repository": {"full_name": repository},
        "workflow": {key: workflow.get(key) for key in ("id", "name", "path")},
        "workflow_run": run,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("path", help="print the REST path for the run (attempt)")
    s.add_argument("--repository", required=True)
    s.add_argument("--run-id", required=True)
    s.add_argument("--run-attempt", default="")
    s = sub.add_parser("build", help="build the completion payload (and optionally the normalized event)")
    s.add_argument("--run-file", type=Path, required=True)
    s.add_argument("--workflow-file", type=Path, required=True)
    s.add_argument("--repository", required=True)
    s.add_argument("--run-id", required=True)
    s.add_argument("--run-attempt", default="")
    s.add_argument("--output", type=Path, required=True, help="webhook-shaped payload")
    s.add_argument("--normalized-output", type=Path, help="also write the normalized, allowlisted event")
    a = p.parse_args(argv)
    try:
        if a.command == "path":
            print(run_api_path(a.repository, a.run_id, a.run_attempt))
            return 0
        payload = build_completion_payload(
            json.loads(a.run_file.read_text(encoding="utf-8")),
            json.loads(a.workflow_file.read_text(encoding="utf-8")),
            repository=a.repository, run_id=a.run_id, run_attempt=a.run_attempt)
    except (CompletionEventError, json.JSONDecodeError, OSError) as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    if a.normalized_output:
        try:
            event = normalize_workflow_run(payload, expected_repository=a.repository)
        except EventContractError as exc:
            print(f"::error::{exc}", file=sys.stderr)
            return 1
        a.normalized_output.write_text(json.dumps(event, sort_keys=True), encoding="utf-8")
    a.output.write_text(json.dumps(payload), encoding="utf-8")
    print(json.dumps({"run_id": payload["workflow_run"]["id"],
                      "run_attempt": payload["workflow_run"]["run_attempt"],
                      "conclusion": payload["workflow_run"].get("conclusion")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
