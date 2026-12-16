"""Guards for the PR #92 integration review (docs/PR92_REVIEW_2026-12-13.md).

The owner enabled the event-ledger workflow on 2026-12-13 with safeguards:
manual runs only, writes restricted to the 'autonomous-ledger' branch. These
tests fail loudly if any safeguard is removed without updating that decision.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
CONTRACT_CI = WORKFLOWS / "autonomy-control-contract-ci.yml"

PRIVILEGED_TRIGGERS = ("pull_request_target", "workflow_run", "schedule", "issue_comment",
                       "repository_dispatch")


def _workflow_texts():
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(WORKFLOWS.glob("*.y*ml"))}


LEDGER_WF = WORKFLOWS / "autonomous-orchestrator-ledger.yml"


def test_ledger_workflow_is_automatic_only_for_allowlisted_qa_and_manual_replay():
    text = LEDGER_WF.read_text(encoding="utf-8")
    on_block = text.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    triggers = set(re.findall(r"^  ([a-z_]+):", on_block, re.M))
    assert triggers == {"workflow_dispatch", "workflow_run"}
    assert 'workflows: ["Causal Engine Autonomous QA"]' in on_block
    assert "types: [completed]" in on_block
    for trigger in PRIVILEGED_TRIGGERS:
        if trigger != "workflow_run":
            assert f"{trigger}:" not in on_block, trigger


def test_ledger_workflow_permissions_and_branch_are_pinned():
    text = LEDGER_WF.read_text(encoding="utf-8")
    assert "\npermissions: {}\n" in text  # nothing at workflow level
    perms = re.findall(r"^\s+([a-z-]+):\s*(read|write)\s*$", text, re.M)
    assert sorted(perms) == [("actions", "read"), ("contents", "write")]
    assert "AUTONOMY_LEDGER_BRANCH: autonomous-ledger\n" in text
    assert "persist-credentials: false" in text
    assert "ref: ${{ github.event.repository.default_branch }}" in text


def test_ledger_workflow_never_interpolates_the_input_into_shell():
    text = LEDGER_WF.read_text(encoding="utf-8")
    run_blocks = re.findall(r"run: \|\n((?:\s{10,}.*\n)+)", text)
    assert run_blocks
    for block in run_blocks:
        assert "${{" not in block
    assert "RUN_ID: ${{ github.event.workflow_run.id || inputs.run_id }}" in text
    assert "^[0-9]{1,20}$" in text


def test_ledger_workflow_actions_are_pinned_to_full_shas():
    uses = re.findall(r"uses:\s*([^\s#]+)", LEDGER_WF.read_text(encoding="utf-8"))
    assert uses
    for ref in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), ref


def test_only_the_ledger_workflow_runs_the_ledger_cli():
    for name, text in _workflow_texts().items():
        if name == LEDGER_WF.name:
            continue
        assert "autonomous_control.orchestrator_cli" not in text, name
        assert "GitHubContentsLedger" not in text, name


@pytest.mark.parametrize("branch", ["main", "master", "integration/formidable-roadmap-2026-12-13",
                                    "refs/heads/main", "autonomous-ledger-x", "x-autonomous-ledger",
                                    "autonomous-ledger/../main", " autonomous-ledger"])
def test_ledger_client_refuses_every_branch_but_its_own(branch):
    sys.path.insert(0, str(ROOT))
    from autonomous_control.github_ledger import GitHubContentsLedger
    with pytest.raises(ValueError, match="restricted"):
        GitHubContentsLedger("Gagan71-71/Project", "token", branch=branch)


def test_ledger_client_accepts_its_own_branch():
    sys.path.insert(0, str(ROOT))
    from autonomous_control.github_ledger import GitHubContentsLedger
    assert GitHubContentsLedger("Gagan71-71/Project", "token", branch="autonomous-ledger").branch == "autonomous-ledger"


def test_contract_ci_is_read_only_and_untriggered_by_privileged_events():
    text = CONTRACT_CI.read_text(encoding="utf-8")
    on_block = text.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    for trigger in PRIVILEGED_TRIGGERS:
        assert f"{trigger}:" not in on_block, trigger
    perms = re.findall(r"^\s*([a-z-]+):\s*(read|write|none)\s*$", text, re.M)
    assert perms == [("contents", "read")]
    assert "secrets." not in text
    assert "github.token" not in text
    assert "${{ github.event." not in text


def test_contract_ci_actions_are_pinned_to_full_shas():
    uses = re.findall(r"uses:\s*([^\s#]+)", CONTRACT_CI.read_text(encoding="utf-8"))
    assert uses
    for ref in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), ref


def _payload():
    return {
        "action": "completed",
        "repository": {"full_name": "Gagan71-71/Project"},
        "workflow": {"id": 7, "name": "Research Workspace CI",
                     "path": ".github/workflows/research-workspace-ci.yml"},
        "workflow_run": {
            "head_repository": {"full_name": "Gagan71-71/Project"},
            "id": 42,
            "workflow_id": 7,
            "run_attempt": 1,
            "name": "Research Workspace CI",
            "path": ".github/workflows/research-workspace-ci.yml",
            "status": "completed",
            "conclusion": "success",
            "head_branch": "main",
            "head_sha": "b" * 40,
            "html_url": "https://github.com/Gagan71-71/Project/actions/runs/42",
            "completed_at": "2026-12-13T12:00:00Z",
        },
    }


def test_cli_dry_run_makes_no_network_call(tmp_path, monkeypatch, capsys):
    from autonomous_control import github_ledger, orchestrator_cli

    def _forbidden(*args, **kwargs):  # pragma: no cover - must not be reached
        raise AssertionError("dry run must not contact GitHub")

    monkeypatch.setattr(github_ledger, "urlopen", _forbidden)
    monkeypatch.setenv("GITHUB_TOKEN", "canary-token-value")
    event_file = tmp_path / "event.json"
    event_file.write_text(json.dumps(_payload()), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["orchestrator_cli", "--event-file", str(event_file),
                                      "--repository", "Gagan71-71/Project"])
    assert orchestrator_cli.main() == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"dry_run": True, "event_id": "Gagan71-71/Project:42:1",
                   "workflow": "Research Workspace CI"}


def test_cli_persist_requires_token(tmp_path, monkeypatch):
    from autonomous_control import orchestrator_cli

    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    event_file = tmp_path / "event.json"
    event_file.write_text(json.dumps(_payload()), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["orchestrator_cli", "--event-file", str(event_file),
                                      "--repository", "Gagan71-71/Project", "--persist"])
    with pytest.raises(SystemExit) as exc:
        orchestrator_cli.main()
    assert exc.value.code == 2




def test_ollama_gateway_worker_is_manual_read_only_and_requires_ledger_record():
    worker = WORKFLOWS / "autonomous-ollama-gateway-triage.yml"
    text = worker.read_text(encoding="utf-8")
    on_block = text.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    triggers = set(re.findall(r"^  ([a-z_]+):", on_block, re.M))
    assert triggers == {"workflow_dispatch"}
    assert "\npermissions: {}\n" in text
    assert "contents: write" not in text
    assert "pull-requests: write" not in text
    assert "autonomous_control.orchestrator_cli" not in text
    assert "ref=autonomous-ledger" in text
    assert "id-token: write" in text
    assert "OLLAMA_GATEWAY_TOKEN" in text
    assert "repair" in text.lower()


def test_ollama_gateway_worker_actions_are_pinned_to_full_shas():
    worker = WORKFLOWS / "autonomous-ollama-gateway-triage.yml"
    uses = re.findall(r"uses:\s*([^\s#]+)", worker.read_text(encoding="utf-8"))
    assert uses
    for ref in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), ref


def test_repair_workflow_requires_private_ollama_gate_and_subscription_oauth():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    assert "  diagnose:" in text
    assert "id-token: write" in text
    assert "tailscale/github-action@" in text
    assert "python3 -m autonomous_control.gateway_client" in text
    assert "evaluate_repair_candidate" in text
    assert "needs: diagnose" in text
    assert "claude_code_oauth_token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}" in text
    assert "secrets.ANTHROPIC_API_KEY" not in text
    assert "anthropic_api_key:" not in text
    assert "Bash(python -m pytest" not in text


def test_repair_workflow_never_executes_project_code_during_claude_credential_step():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    claude_step = text.split("      - name: Run Claude Code (bounded)", 1)[1].split(
        "      - name: Guard the change set", 1
    )[0]
    assert "claude_code_oauth_token:" in claude_step
    assert "Bash(python" not in claude_step
    assert "Bash(pytest" not in claude_step
    assert "Read,Edit,Write,Glob,Grep" in claude_step
    assert "Focused tests" in text and "Full regression" in text


def test_repair_workflow_diagnosis_and_agent_actions_are_sha_pinned():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    uses = re.findall(r"uses:\s*([^\s#]+)", repair.read_text(encoding="utf-8"))
    assert uses
    for ref in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), ref


def test_repair_workflow_serializes_by_branch_and_requires_failure_fingerprint():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    assert "failure_fingerprint:" in text
    assert "FAILURE_FINGERPRINT" in text
    assert "group: causal-repair-${{ inputs.head_branch }}" in text
    assert "^[0-9a-f]{64}$" in text


def test_repair_workflow_requires_independent_review_and_exact_publication_gate():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    assert "Independent Claude review of the exact patch" in text
    assert "Validate independent review against trusted policy" in text
    assert "validate_independent_review" in text
    assert "Final deterministic publication authorization" in text
    assert "authorize_publication" in text
    assert "EXPECTED_PATCH_SHA" in text
    assert "EXPECTED_REVIEW_SHA" in text
    assert "publication-gate.json" in text
    assert "merge_authorized" in text and "deploy_authorized" in text


def test_repair_publish_job_rechecks_gate_and_never_executes_project_code():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    publish = text.split("  publish:", 1)[1].split("  report:", 1)[0]
    assert "contents: write" in publish
    assert "pull-requests: write" in publish
    assert "publication-gate.json" in publish
    assert "git apply --check" in publish
    assert "pytest" not in publish
    assert "python -m" not in publish


def test_repair_workflow_reproduces_exact_original_test_ids_before_agent():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    assert "failed_tests_json:" in text
    assert "Reproduce exact original failing tests before any change" in text
    assert "steps.before.outputs.exit == '0'" in text
    assert "No bounded failing-test list was supplied." in text
    assert "subprocess.run(command" in text


def test_repair_workflow_reviewer_has_no_shell_and_cleanup_is_bounded():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    reviewer = text.split("      - name: Independent Claude review of the exact patch", 1)[1].split(
        "      - name: Validate independent review", 1
    )[0]
    assert "claude_code_oauth_token:" in reviewer
    assert '--allowedTools "Read,Write"' in reviewer
    assert "Bash(" not in reviewer
    cleanup = text.split("  cleanup:", 1)[1].split("  report:", 1)[0]
    assert "git/refs/heads/$BRANCH" in cleanup
    assert "gh pr list" in cleanup
    assert "repair/claude-" in cleanup


def test_repair_diagnosis_requires_exact_immutable_ledger_record():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    assert "Wait for and verify the immutable ledger record" in text
    assert "ref=autonomous-ledger" in text
    assert "stored != expected" in text
    assert "Exact event was not found on autonomous-ledger" in text


def test_automatic_ledger_event_uses_trusted_repository_identity():
    text = LEDGER_WF.read_text(encoding="utf-8")
    assert "REPOSITORY: ${{ github.repository }}" in text
    # The payload is built by autonomous_control.completion_event with the trusted repository.
    assert '--workflow-file "$RUNNER_TEMP/workflow.json" --repository "$REPOSITORY"' in text


def test_automatic_ledger_workflow_concurrency_is_per_run_attempt():
    text = LEDGER_WF.read_text(encoding="utf-8")
    assert ("group: autonomous-event-ledger-${{ github.event.workflow_run.id || inputs.run_id }}-"
            "${{ github.event.workflow_run.run_attempt || inputs.run_attempt || 'latest' }}") in text
    assert "cancel-in-progress: false" in text


def test_repair_workflow_rechecks_exact_staged_patch_after_reviewer_and_tests():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    assert text.count('subprocess.check_output(["git", "diff", "--cached", "--binary"])') >= 2
    assert text.count('subprocess.run(["git", "diff", "--quiet"], check=True)') >= 2
    assert "Credentialed reviewer changed staged patch content." in text
    assert "Tests or verification changed staged patch content." in text
    assert "Credentialed reviewer created untracked repository files." in text
    assert "Tests or verification created untracked repository files." in text


def test_repair_workflow_requires_exact_test_collection_and_real_pytest_failure():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    assert "Exact failed test IDs are not present in the checked-out source" in text
    assert "Expected the exact original failing tests to reproduce with pytest exit 1" in text
    assert "JUnit testcase failure/error" in text
    assert "result.returncode != 1" in text


def test_repair_gate_enforces_one_attempt_per_source_commit_independently():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    assert "One repair attempt per source commit has already been used." in text
    assert "source_sha = sys.argv[4]" in text
    assert 'source_sha in (item.get("display_title") or "")' in text


def test_publish_failure_cleanup_closes_existing_unverified_pr_before_branch_delete():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    cleanup = text.split("  cleanup:", 1)[1].split("  report:", 1)[0]
    assert "pull-requests: write" in cleanup
    assert "gh pr close" in cleanup
    assert "confirmed=$(gh api" in cleanup
    assert '[[ "$confirmed" == "closed" ]]' in cleanup
    assert "Automated verification or QA dispatch did not complete successfully" in cleanup
    assert cleanup.index("gh pr close") < cleanup.index("git/refs/heads/$BRANCH")
    assert "multiple PRs reference the repair branch; refusing cleanup." in cleanup
    assert "repair PR was merged by a human; branch is retained." in cleanup


def test_repair_workflow_audits_the_installed_project_environment():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    assert "pip-audit --strict" in text
    assert "pip-audit -r requirements.txt" not in text


def test_repair_followup_qa_runs_from_the_repair_branch_for_event_reconciliation():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    publish = text.split("      - name: Push repair branch and open pull request", 1)[1].split(
        "  cleanup:", 1
    )[0]
    assert '--ref "$BRANCH" -f target_ref="$BRANCH"' in publish
    assert '--ref "$GITHUB_REF_NAME"' not in publish


def test_repair_diagnosis_waits_for_parallel_ledger_writer_with_queue_tolerance():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    diagnosis = text.split("      - name: Wait for and verify the immutable ledger record", 1)[1].split(
        "      - name: Pre-flight GitHub OIDC", 1
    )[0]
    assert "for _ in $(seq 1 60)" in diagnosis
    assert "sleep 5" in diagnosis
    assert "stored != expected" in diagnosis


def test_failure_responder_runs_after_first_successful_repair_branch_qa():
    responder = WORKFLOWS / "causal-engine-failure-responder.yml"
    text = responder.read_text(encoding="utf-8")
    on_condition = text.split("    if: >-\n", 1)[1].split("    runs-on:", 1)[0]
    assert "github.event.workflow_run.conclusion == 'success'" in on_condition
    assert "github.event.workflow_run.run_attempt > 1" in on_condition
    assert "startsWith(github.event.workflow_run.head_branch, 'repair/claude-')" in on_condition
    assert "reconcile_repair_pull_request" in (ROOT / ".github" / "ci" / "failure_debugger.py").read_text(encoding="utf-8")



def test_repair_workflow_requires_separate_live_acceptance_latch():
    repair = WORKFLOWS / "causal-engine-repair-agent.yml"
    text = repair.read_text(encoding="utf-8")
    assert 'CODE_GATE: "false"' in text
    assert 'if [[ "$CODE_GATE" != "true" ]]' in text
    assert "LIVE_ACCEPTANCE: ${{ vars.AUTONOMOUS_REPAIR_LIVE_ACCEPTED }}" in text
    assert 'if [[ "${LIVE_ACCEPTANCE,,}" != "true" ]]' in text
    assert 'elif [[ "${ENABLED,,}" != "true" ]]' in text
    assert "  diagnose:\n    name: Ollama triage and RCA eligibility gate\n    if: github.ref == 'refs/heads/main'" in text



def test_failure_responder_requires_live_acceptance_before_dispatching_repair():
    responder = WORKFLOWS / "causal-engine-failure-responder.yml"
    text = responder.read_text(encoding="utf-8")
    assert "vars.AUTONOMOUS_REPAIR_LIVE_ACCEPTED == 'true'" in text
    assert "vars.ENABLE_CLAUDE_REPAIR == 'true'" in text



def test_persistent_mac_workflows_are_main_only_and_never_pr_triggered():
    for name in ("mac-runner-smoke.yml", "project-mac-runner-bootstrap.yml"):
        text = (WORKFLOWS / name).read_text(encoding="utf-8")
        on_block = text.split("on:", 1)[1].split("permissions:", 1)[0]
        assert "pull_request:" not in on_block
        assert "if: github.ref == 'refs/heads/main'" in text
        assert "persist-credentials: false" in text



def test_pr_triggered_browser_and_security_workflows_use_ephemeral_hosted_runners():
    for name in ("browser-e2e.yml", "security-platform-ci.yml"):
        text = (WORKFLOWS / name).read_text(encoding="utf-8")
        assert "pull_request:" in text
        assert "self-hosted" not in text
        assert "runs-on: ubuntu-24.04" in text
        assert "persist-credentials: false" in text


def test_ledger_workflow_takes_identity_from_the_workflow_definition():
    text = LEDGER_WF.read_text(encoding="utf-8")
    assert 'WORKFLOW_ID="$(jq -r \'.workflow_id\' "$RUNNER_TEMP/run.json")"' in text
    assert '[[ "$WORKFLOW_ID" =~ ^[0-9]{1,20}$ ]]' in text
    assert 'gh api "repos/$GITHUB_REPOSITORY/actions/workflows/$WORKFLOW_ID"' in text
    assert "python -m autonomous_control.completion_event build" in text
    source = (ROOT / "autonomous_control/completion_event.py").read_text(encoding="utf-8")
    assert '"workflow": {key: workflow.get(key) for key in ("id", "name", "path")}' in source
