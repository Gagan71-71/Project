"""Normalize and allowlist GitHub workflow_run completion payloads."""
from __future__ import annotations

from typing import Any

from .event_contract import EventContractError, validate_event

WORKFLOW_ALLOWLIST = {
    ".github/workflows/research-workspace-ci.yml": "Research Workspace CI",
    ".github/workflows/security-platform-ci.yml": "Security Platform CI",
    ".github/workflows/browser-e2e.yml": "Browser E2E",
    ".github/workflows/ratification-hotfix-validation.yml": "Ratification Hotfix Validation",
    ".github/workflows/causal-engine-autonomous-qa.yml": "Causal Engine Autonomous QA",
}


def normalize_workflow_run(
    payload: Any,
    *,
    expected_repository: str = "Gagan71-71/Project",
    workflow_allowlist: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Return a strict, minimal event from a raw GitHub webhook payload."""
    if not isinstance(payload, dict):
        raise EventContractError("webhook payload must be a JSON object")
    if payload.get("action") != "completed":
        raise EventContractError("only workflow_run completed actions are accepted")

    repository = payload.get("repository")
    run = payload.get("workflow_run")
    if not isinstance(repository, dict) or not isinstance(run, dict):
        raise EventContractError("payload must contain repository and workflow_run objects")

    repository_name = repository.get("full_name")
    if repository_name != expected_repository:
        raise EventContractError("repository is not allowlisted")

    allowlist = workflow_allowlist if workflow_allowlist is not None else WORKFLOW_ALLOWLIST
    workflow_path = run.get("path")
    if not isinstance(workflow_path, str) or workflow_path not in allowlist:
        raise EventContractError("workflow path is not allowlisted")

    # Identity comes from the workflow definition, not from the run. GitHub puts the
    # run's display title in workflow_run.name, and workflows with a dynamic `run-name`
    # (such as Causal Engine Autonomous QA) never match their static name there.
    # The workflow object is the one GitHub sends with every workflow_run webhook;
    # the ledger workflow fetches the same object from the REST API by workflow_id.
    workflow = payload.get("workflow")
    if not isinstance(workflow, dict):
        raise EventContractError("payload must contain the workflow definition")
    workflow_id = workflow.get("id")
    if (
        not isinstance(workflow_id, int)
        or isinstance(workflow_id, bool)
        or workflow_id <= 0
        or run.get("workflow_id") != workflow_id
    ):
        raise EventContractError("workflow id does not match the run")
    if workflow.get("path") != workflow_path:
        raise EventContractError("workflow definition path does not match the run")
    workflow_name = workflow.get("name")
    if workflow_name != allowlist[workflow_path]:
        raise EventContractError("workflow name does not match the allowlisted path")

    head_repository = run.get("head_repository")
    if not isinstance(head_repository, dict) or head_repository.get("full_name") != expected_repository:
        raise EventContractError("workflow head repository is not allowlisted")

    run_id = run.get("id")
    run_attempt = run.get("run_attempt")
    event = {
        "schema_version": 1,
        "event_id": f"{repository_name}:{run_id}:{run_attempt}",
        "source_event": "workflow_run",
        "repository": repository_name,
        "workflow_name": workflow_name,
        "workflow_path": workflow_path,
        "run_id": run_id,
        "run_attempt": run_attempt,
        "status": run.get("status"),
        "conclusion": run.get("conclusion"),
        "head_branch": run.get("head_branch"),
        "head_sha": run.get("head_sha"),
        "html_url": run.get("html_url"),
        # GitHub's workflow run object has no completed_at field. For a completed run,
        # updated_at is the time it finished; an explicit completed_at still wins.
        "completed_at": run.get("completed_at") or run.get("updated_at"),
    }
    return validate_event(event, expected_repository=expected_repository)
