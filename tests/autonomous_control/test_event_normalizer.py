import pytest

from autonomous_control.event_contract import EventContractError
from autonomous_control.event_normalizer import normalize_workflow_run


def payload():
    return {
        "action": "completed",
        "repository": {"full_name": "Gagan71-71/Project"},
        "workflow_run": {
            "head_repository": {"full_name": "Gagan71-71/Project"},
            "id": 123456,
            "run_attempt": 2,
            "name": "Research Workspace CI",
            "path": ".github/workflows/research-workspace-ci.yml",
            "status": "completed",
            "conclusion": "failure",
            "head_branch": "feature/example",
            "head_sha": "a" * 40,
            "html_url": "https://github.com/Gagan71-71/Project/actions/runs/123456",
            "completed_at": "2026-12-13T12:00:00Z",
        },
    }


def test_normalizes_only_allowlisted_workflow_completion():
    event = normalize_workflow_run(payload())
    assert event["event_id"] == "Gagan71-71/Project:123456:2"
    assert event["run_attempt"] == 2
    assert set(event) == {
        "schema_version", "event_id", "source_event", "repository",
        "workflow_name", "workflow_path", "run_id", "run_attempt",
        "status", "conclusion", "head_branch", "head_sha", "html_url",
        "completed_at",
    }


@pytest.mark.parametrize("mutation", [
    lambda p: p.update(action="requested"),
    lambda p: p["repository"].update(full_name="attacker/fork"),
    lambda p: p["workflow_run"].update(head_repository={"full_name": "attacker/fork"}),
    lambda p: p["workflow_run"].update(path=".github/workflows/untrusted.yml"),
    lambda p: p["workflow_run"].update(name="Other workflow"),
])
def test_rejects_untrusted_webhook_scope(mutation):
    value = payload()
    mutation(value)
    with pytest.raises(EventContractError):
        normalize_workflow_run(value)



def test_allowlists_causal_engine_autonomous_qa():
    value = payload()
    value["workflow_run"]["name"] = "Causal Engine Autonomous QA"
    value["workflow_run"]["path"] = ".github/workflows/causal-engine-autonomous-qa.yml"
    event = normalize_workflow_run(value)
    assert event["workflow_name"] == "Causal Engine Autonomous QA"
    assert event["workflow_path"] == ".github/workflows/causal-engine-autonomous-qa.yml"
