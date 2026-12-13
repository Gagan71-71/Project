import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, ValidationError

from autonomous_control.event_contract import EventContractError, validate_event


def valid_event():
    return {
        "schema_version": 1,
        "event_id": "Gagan71-71/Project:123456:1",
        "source_event": "workflow_run",
        "repository": "Gagan71-71/Project",
        "workflow_name": "Research Workspace CI",
        "workflow_path": ".github/workflows/research-workspace-ci.yml",
        "run_id": 123456,
        "run_attempt": 1,
        "status": "completed",
        "conclusion": "failure",
        "head_branch": "feature/example",
        "head_sha": "a" * 40,
        "html_url": "https://github.com/Gagan71-71/Project/actions/runs/123456",
        "completed_at": "2026-12-13T12:00:00Z",
    }


def load_schema():
    path = (
        Path(__file__).resolve().parents[2]
        / "autonomous_control/schemas/workflow_run_event.schema.json"
    )
    return json.loads(path.read_text(encoding="utf-8"))


def test_accepts_valid_minimal_completion_event():
    event = valid_event()
    assert validate_event(event) == event


def test_json_schema_accepts_valid_completion_event():
    schema = load_schema()
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(
        schema, format_checker=Draft202012Validator.FORMAT_CHECKER
    ).validate(valid_event())


def test_json_schema_rejects_extra_fields():
    event = valid_event()
    event["environment"] = {"TOKEN": "must-not-be-accepted"}
    with pytest.raises(ValidationError):
        Draft202012Validator(load_schema()).validate(event)


@pytest.mark.parametrize("field,value", [
    ("repository", "attacker/fork"),
    ("source_event", "pull_request"),
    ("status", "in_progress"),
    ("head_sha", "deadbeef"),
    ("workflow_path", "../run-me.yml"),
    ("workflow_path", ".github/workflows/../../run-me.yml"),
    ("conclusion", ["failure"]),
    ("conclusion", "unknown"),
])
def test_rejects_out_of_scope_or_malformed_fields(field, value):
    event = valid_event()
    event[field] = value
    with pytest.raises(EventContractError):
        validate_event(event)


def test_rejects_unexpected_fields_to_prevent_payload_expansion():
    event = valid_event()
    event["environment"] = {"TOKEN": "must-not-be-accepted"}
    with pytest.raises(EventContractError):
        validate_event(event)


def test_rejects_duplicate_identity_mismatch():
    event = valid_event()
    event["run_attempt"] = 2
    with pytest.raises(EventContractError):
        validate_event(event)


def test_rejects_naive_timestamp():
    event = valid_event()
    event["completed_at"] = "2026-12-13T12:00:00"
    with pytest.raises(EventContractError):
        validate_event(event)


def test_rejects_oversized_event():
    event = valid_event()
    event["workflow_name"] = "x" * 200
    event["html_url"] = "https://github.com/" + "x" * 16000
    with pytest.raises(EventContractError):
        validate_event(event)
