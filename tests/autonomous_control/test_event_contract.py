import json
from pathlib import Path

import pytest

from autonomous_control.event_contract import (
    EXPECTED_REPOSITORY,
    EventContractError,
    _CONCLUSIONS,
    _REQUIRED,
    validate_event,
)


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


# The JSON Schema is the published contract; the stdlib validator is what
# actually runs. These checks keep the two in lock-step without adding a
# jsonschema dependency to the test environment.
def test_json_schema_is_closed_and_matches_validator_required_keys():
    schema = load_schema()
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == _REQUIRED
    assert set(schema["properties"]) == _REQUIRED


def test_json_schema_constants_match_validator():
    props = load_schema()["properties"]
    assert props["schema_version"] == {"const": 1}
    assert props["source_event"] == {"const": "workflow_run"}
    assert props["repository"] == {"const": EXPECTED_REPOSITORY}
    assert props["status"] == {"const": "completed"}
    assert set(props["conclusion"]["enum"]) == _CONCLUSIONS
    assert props["head_sha"]["pattern"] == "^[0-9a-f]{40}$"
    assert props["event_id"]["pattern"].startswith(f"^{EXPECTED_REPOSITORY}:")
    for key, limit in (("event_id", 300), ("workflow_name", 200),
                       ("workflow_path", 300), ("head_branch", 255),
                       ("html_url", 500), ("completed_at", 40)):
        assert props[key]["maxLength"] == limit, key


def test_json_schema_patterns_accept_valid_event():
    import re
    props = load_schema()["properties"]
    event = valid_event()
    for key in ("event_id", "workflow_path", "head_sha", "html_url"):
        assert re.search(props[key]["pattern"], event[key]), key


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
