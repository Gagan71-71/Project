import pytest

from autonomous_control.event_contract import EventContractError
from autonomous_control.event_normalizer import normalize_workflow_run


def payload():
    return {
        "action": "completed",
        "repository": {"full_name": "Gagan71-71/Project"},
        "workflow": {
            "id": 1001,
            "name": "Research Workspace CI",
            "path": ".github/workflows/research-workspace-ci.yml",
        },
        "workflow_run": {
            "head_repository": {"full_name": "Gagan71-71/Project"},
            "id": 123456,
            "workflow_id": 1001,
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
    lambda p: p["workflow"].update(name="Other workflow"),
    lambda p: p.pop("workflow"),
    lambda p: p.update(workflow="Research Workspace CI"),
    lambda p: p["workflow"].update(path=".github/workflows/untrusted.yml"),
    lambda p: p["workflow"].update(path=".github/workflows/browser-e2e.yml"),
    lambda p: p["workflow"].update(id=2002),
    lambda p: p["workflow"].update(id="1001"),
    lambda p: p["workflow"].update(id=True),
    lambda p: p["workflow"].update(id=0),
    lambda p: p["workflow_run"].pop("workflow_id"),
    lambda p: p["workflow_run"].update(workflow_id=2002),
])
def test_rejects_untrusted_webhook_scope(mutation):
    value = payload()
    mutation(value)
    with pytest.raises(EventContractError):
        normalize_workflow_run(value)



def test_allowlists_causal_engine_autonomous_qa():
    value = payload()
    value["workflow"]["name"] = "Causal Engine Autonomous QA"
    value["workflow"]["path"] = ".github/workflows/causal-engine-autonomous-qa.yml"
    value["workflow_run"]["name"] = "QA schedule main"
    value["workflow_run"]["path"] = ".github/workflows/causal-engine-autonomous-qa.yml"
    event = normalize_workflow_run(value)
    assert event["workflow_name"] == "Causal Engine Autonomous QA"
    assert event["workflow_path"] == ".github/workflows/causal-engine-autonomous-qa.yml"


def test_reproduces_ledger_run_49499465991_and_accepts_it_with_the_workflow_definition():
    # Shape of the real run the ledger rejected on 2026-12-15: GitHub reports the run's
    # display title ("QA schedule main") in workflow_run.name, not the workflow's name.
    value = payload()
    value["workflow_run"].update(
        name="QA schedule main",
        display_title="QA schedule main",
        path=".github/workflows/causal-engine-autonomous-qa.yml",
        workflow_id=446251349,
        updated_at="2026-12-15T08:39:09Z",
    )
    # The REST run object has no completed_at; the run finished at updated_at.
    del value["workflow_run"]["completed_at"]
    without_definition = {k: v for k, v in value.items() if k != "workflow"}
    with pytest.raises(EventContractError, match="workflow definition"):
        normalize_workflow_run(without_definition)

    value["workflow"] = {
        "id": 446251349,
        "name": "Causal Engine Autonomous QA",
        "path": ".github/workflows/causal-engine-autonomous-qa.yml",
    }
    event = normalize_workflow_run(value)
    assert event["workflow_name"] == "Causal Engine Autonomous QA"
    assert event["completed_at"] == "2026-12-15T08:39:09Z"


def test_explicit_completed_at_wins_over_updated_at():
    value = payload()
    value["workflow_run"]["updated_at"] = "2026-12-14T00:00:00Z"
    assert normalize_workflow_run(value)["completed_at"] == "2026-12-13T12:00:00Z"


def test_run_without_any_completion_time_is_rejected():
    value = payload()
    del value["workflow_run"]["completed_at"]
    with pytest.raises(EventContractError, match="completed_at"):
        normalize_workflow_run(value)


def test_run_title_cannot_stand_in_for_the_workflow_identity():
    value = payload()
    value["workflow"]["name"] = "Other workflow"
    value["workflow_run"]["name"] = "Research Workspace CI"
    with pytest.raises(EventContractError, match="workflow name"):
        normalize_workflow_run(value)


def test_recorded_workflow_name_is_the_definition_name_not_the_run_title():
    value = payload()
    value["workflow_run"]["name"] = "a title chosen by whoever triggered the run"
    event = normalize_workflow_run(value)
    assert event["workflow_name"] == "Research Workspace CI"
