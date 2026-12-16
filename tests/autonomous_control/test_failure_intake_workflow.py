"""Static guards for repository-wide failure intake (docs/ci/REPO_WIDE_FAILURE_INTAKE.md).

These read the workflow files as text (stdlib only). They fail if coverage is
narrowed back to a list of names, if the loop guard or fork isolation is removed,
or if the repair gates are loosened.
"""
from __future__ import annotations

import fnmatch
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
RESPONDER = WORKFLOWS / "causal-engine-failure-responder.yml"
PROBE = WORKFLOWS / "qa-coverage-probe.yml"
CONTRACT_CI = WORKFLOWS / "autonomy-control-contract-ci.yml"


def _responder() -> str:
    return RESPONDER.read_text(encoding="utf-8")


def _workflow_run_filter(text: str) -> list[str]:
    block = text.split("  workflow_run:\n", 1)[1].split("\n  workflow_dispatch:", 1)[0]
    match = re.search(r"workflows:\s*\[(.*?)\]", block, re.S)
    assert match, "the responder must declare a workflow_run filter"
    return re.findall(r'"([^"]*)"', match.group(1))


def _names() -> dict[str, str]:
    out = {}
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        match = re.search(r"^name:\s*(.+)$", path.read_text(encoding="utf-8"), re.M)
        out[path.name] = match.group(1).strip().strip("'\"") if match else path.as_posix()
    return out


def test_responder_listens_to_every_workflow_by_glob_not_by_list():
    patterns = _workflow_run_filter(_responder())
    assert "**" in patterns, "coverage must stay a glob; a list of names misses new workflows"
    assert not any(p.startswith("!") for p in patterns)
    # Only the glob plus the historical QA name: no hand-maintained list may creep back in.
    assert set(patterns) <= {"**", "Causal Engine Autonomous QA"}


def test_every_current_workflow_name_is_matched_by_the_filter():
    patterns = _workflow_run_filter(_responder())
    uncovered = [f"{file} ({name})" for file, name in _names().items()
                 if not any(fnmatch.fnmatchcase(name, p.replace("**", "*")) for p in patterns)]
    assert uncovered == []


def test_probe_workflow_is_covered_without_being_named_by_the_responder():
    assert "QA Coverage Probe" in _names().values()
    assert "QA Coverage Probe" not in _responder()
    assert "qa-coverage-probe" not in _responder()


def test_responder_skips_its_own_runs_to_prevent_loops():
    condition = _responder().split("    if: >-\n", 1)[1].split("    runs-on:", 1)[0]
    assert ("github.event.workflow_run.path != '.github/workflows/causal-engine-failure-responder.yml'"
            in condition)
    assert "github.event_name == 'workflow_dispatch'" in condition


def test_responder_inspects_cancelled_runs_for_time_limits():
    condition = _responder().split("    if: >-\n", 1)[1].split("    runs-on:", 1)[0]
    for conclusion in ("failure", "timed_out", "startup_failure", "cancelled"):
        assert f"github.event.workflow_run.conclusion == '{conclusion}'" in condition


def test_responder_never_checks_out_or_runs_the_failing_code():
    text = _responder()
    assert "head_sha" not in text and "head_branch }}" not in text
    assert "sparse-checkout: .github/ci" in text
    assert "persist-credentials: false" in text
    assert "ref:" not in text
    assert "secrets." not in text


def test_responder_permissions_are_minimal_and_explicit():
    text = _responder()
    assert "\npermissions: {}\n" in text
    job_perms = text.split("    permissions:\n", 1)[1].split("    steps:", 1)[0]
    granted = dict(re.findall(r"^\s+([a-z-]+):\s*(\w+)", job_perms, re.M))
    assert granted == {"actions": "write", "checks": "read", "contents": "read", "issues": "write"}


def test_responder_repair_gate_still_needs_both_owner_variables():
    text = _responder()
    assert ("ENABLE_CLAUDE_REPAIR: ${{ vars.ENABLE_CLAUDE_REPAIR == 'true' && "
            "vars.AUTONOMOUS_REPAIR_LIVE_ACCEPTED == 'true' && 'true' || 'false' }}") in text
    assert "REPAIR_DAILY_CAP: ${{ vars.CLAUDE_REPAIR_DAILY_CAP || '3' }}" in text


def test_responder_validates_untrusted_event_values_before_use():
    text = _responder()
    assert '[[ "$RUN_ID" =~ ^[0-9]{1,20}$ ]]' in text
    assert '[[ -z "$RUN_ATTEMPT" || "$RUN_ATTEMPT" =~ ^[0-9]{1,4}$ ]]' in text
    assert '[[ "$EVENT_REPO" == "$GITHUB_REPOSITORY" ]]' in text
    # Event values reach the script through env only, never interpolated into shell code.
    run_lines = [line for line in text.splitlines() if line.strip().startswith("run:")]
    assert all("${{" not in line for line in run_lines)


def test_responder_records_its_own_failure_without_triage():
    text = _responder()
    assert "if: failure() && inputs.dry_run != 'true'" in text
    assert "failure_debugger.py self-health" in text


def test_probe_is_inert():
    text = PROBE.read_text(encoding="utf-8")
    assert "\npermissions: {}\n" in text
    assert "secrets." not in text
    assert "actions/checkout" not in text
    assert 'branches: ["qa-probe/**"]' in text
    assert "deliberate synthetic failure for the CI self-test" in text


def test_contract_ci_runs_when_intake_files_change():
    text = CONTRACT_CI.read_text(encoding="utf-8")
    for path in ('".github/workflows/causal-engine-failure-responder.yml"', '".github/workflows/qa-coverage-probe.yml"'):
        assert text.count(path) == 2, f"{path} must be in both push and pull_request path filters"
