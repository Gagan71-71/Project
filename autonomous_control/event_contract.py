"""Strict validator for normalized GitHub workflow-run completion events.

This module deliberately uses only the Python standard library. It accepts a
small normalized event, never raw workflow logs, artifacts, environment dumps,
or credentials.
"""
from __future__ import annotations

import json
import re
from typing import Any

EXPECTED_REPOSITORY = "Gagan71-71/Project"
MAX_EVENT_BYTES = 16_384
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_CONCLUSIONS = {
    "success", "failure", "cancelled", "timed_out", "action_required",
    "neutral", "skipped", "stale",
}
_REQUIRED = {
    "schema_version", "event_id", "source_event", "repository",
    "workflow_name", "workflow_path", "run_id", "run_attempt",
    "status", "conclusion", "head_branch", "head_sha", "html_url",
    "completed_at",
}


class EventContractError(ValueError):
    """Raised when an event is malformed or outside the accepted scope."""


def validate_event(
    event: Any, *, expected_repository: str = EXPECTED_REPOSITORY
) -> dict[str, Any]:
    """Validate and return a detached normalized event dictionary."""
    if not isinstance(event, dict):
        raise EventContractError("event must be a JSON object")
    try:
        encoded = json.dumps(event, separators=(",", ":"), ensure_ascii=True).encode()
    except (TypeError, ValueError) as exc:
        raise EventContractError("event must contain JSON-compatible values") from exc
    if len(encoded) > MAX_EVENT_BYTES:
        raise EventContractError("event exceeds the 16 KiB payload limit")
    if set(event) != _REQUIRED:
        missing = sorted(_REQUIRED - set(event))
        extra = sorted(set(event) - _REQUIRED)
        raise EventContractError(f"event keys mismatch; missing={missing}, extra={extra}")

    if event["schema_version"] != 1 or isinstance(event["schema_version"], bool):
        raise EventContractError("schema_version must be integer 1")
    if event["source_event"] != "workflow_run":
        raise EventContractError("source_event must be workflow_run")
    if event["repository"] != expected_repository:
        raise EventContractError("repository is not allowlisted")

    for key, limit in (("event_id", 300), ("workflow_name", 200),
                       ("workflow_path", 300), ("head_branch", 255),
                       ("html_url", 500), ("completed_at", 40)):
        value = event[key]
        if not isinstance(value, str) or not value or len(value) > limit:
            raise EventContractError(f"{key} must be a non-empty string <= {limit} chars")

    if not event["workflow_path"].startswith(".github/workflows/") or ".." in event["workflow_path"].split("/"):
        raise EventContractError("workflow_path must be under .github/workflows/")
    if not event["workflow_path"].endswith((".yml", ".yaml")):
        raise EventContractError("workflow_path must identify a YAML workflow")
    if not event["head_branch"] or event["head_branch"].startswith("-"):
        raise EventContractError("head_branch is invalid")
    if not isinstance(event["run_id"], int) or isinstance(event["run_id"], bool) or event["run_id"] <= 0:
        raise EventContractError("run_id must be a positive integer")
    if not isinstance(event["run_attempt"], int) or isinstance(event["run_attempt"], bool) or event["run_attempt"] <= 0:
        raise EventContractError("run_attempt must be a positive integer")
    if not isinstance(event["status"], str) or event["status"] != "completed":
        raise EventContractError("only completed workflow runs are accepted")
    if not isinstance(event["conclusion"], str) or event["conclusion"] not in _CONCLUSIONS:
        raise EventContractError("conclusion is not a recognized completed-run conclusion")
    if not isinstance(event["head_sha"], str) or not _SHA_RE.fullmatch(event["head_sha"]):
        raise EventContractError("head_sha must be a full 40-character lowercase commit SHA")
    if not event["html_url"].startswith("https://github.com/"):
        raise EventContractError("html_url must be a GitHub HTTPS URL")
    if not event["event_id"] == f"{event['repository']}:{event['run_id']}:{event['run_attempt']}":
        raise EventContractError("event_id must be repository:run_id:run_attempt")
    # Require an ISO-8601 timestamp with an explicit UTC marker or offset.
    from datetime import datetime
    try:
        parsed = datetime.fromisoformat(event["completed_at"].replace("Z", "+00:00"))
    except ValueError as exc:
        raise EventContractError("completed_at must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise EventContractError("completed_at must include a timezone")

    return dict(event)
