from autonomous_control.cloud_tasks import readiness_audit, workflow_lint

def test_active_workflow_actions_are_immutable_and_readiness_guards_hold():
    assert workflow_lint() == 0
    assert readiness_audit() == 0
