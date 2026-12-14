"""Guards for the PR #92 integration review (docs/PR92_REVIEW_2026-12-13.md).

Only the read-only contract CI from PR #92 is integrated. The event-ledger
workflow (workflow_run trigger + contents: write) is held back pending an
explicit owner decision; these tests fail loudly if it, or any other workflow
that persists ledger records, appears without that review being updated.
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


def test_held_back_ledger_workflow_is_not_present():
    assert not (WORKFLOWS / "autonomous-orchestrator-ledger.yml").exists(), (
        "autonomous-orchestrator-ledger.yml was held back in the PR #92 review; "
        "record the owner's decision in docs/PR92_REVIEW_2026-12-13.md before adding it"
    )


def test_no_workflow_runs_the_ledger_cli():
    for name, text in _workflow_texts().items():
        assert "autonomous_control.orchestrator_cli" not in text, name
        assert "GitHubContentsLedger" not in text, name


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
        "workflow_run": {
            "head_repository": {"full_name": "Gagan71-71/Project"},
            "id": 42,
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
