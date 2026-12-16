"""RS-02 / RS-06 / RS-09 and CI-LIVE-FACET: the live acceptance command and its manual workflow.

Nothing here contacts a provider: the offline mode replays synthetic fixtures,
and the "live" tests run without an egress proxy, so every cell is blocked
before a socket could open (the no_network fixture would fail the test if one did).
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest
import yaml

from sycophancy_search import providers

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/scholarly-provider-live-acceptance.yml"
spec = importlib.util.spec_from_file_location("scholarly_live_acceptance",
                                              ROOT / "scripts/providers/scholarly_live_acceptance.py")
acceptance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acceptance)
SECRET = "do-not-leak-0123456789abcdef"
RECORD_FIELDS = {"request_id", "run_id", "provider", "scenario", "query", "started_at", "elapsed_ms", "status",
                 "status_group", "status_label", "error_class", "error", "records"}


def _records(out_dir):
    return [json.loads(line) for line in (out_dir / "execution_records.jsonl").read_text().splitlines()]


def test_offline_run_writes_one_record_per_provider_per_frozen_query(tmp_path, no_network, capsys):
    assert acceptance.main(["--offline", "--out-dir", str(tmp_path)]) == 0
    records = _records(tmp_path)
    assert len(records) == 6 * 5
    assert {(r["provider"], r["scenario"]) for r in records} == {
        (p, s) for p in acceptance._load_runner().PROVIDER_NAMES for s in ("P01", "P02", "P03", "P04", "P05")}
    assert all(RECORD_FIELDS <= set(r) for r in records)
    assert len({r["request_id"] for r in records}) == 30 and len({r["run_id"] for r in records}) == 1
    summary = json.loads((tmp_path / "acceptance_summary.json").read_text())
    assert summary["verdict"] == "OFFLINE_REPLAY_ONLY" and summary["data_origin"] == "synthetic_offline_fixture"
    for name in ("provider_metrics.json", "provider_metrics.md", "provider_scenarios_offline.json",
                 "acceptance_summary.md"):
        assert (tmp_path / name).exists()
    crossref_p05 = next(r for r in records if (r["provider"], r["scenario"]) == ("Crossref", "P05"))
    assert crossref_p05["status"] == "provider_unavailable" and crossref_p05["retries"] == 3


def test_live_without_egress_is_blocked_external_with_exit_3_and_no_secrets(tmp_path, no_network, monkeypatch,
                                                                              capsys):
    monkeypatch.delenv("SYCO_PUBLIC_EGRESS_PROXY", raising=False)
    monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", SECRET)
    monkeypatch.setenv("NCBI_API_KEY", SECRET + "x")
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)
    summary_file = tmp_path / "step_summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_file))
    code = acceptance.main(["--live", "--out-dir", str(tmp_path / "out"), "--per-provider", "5"])
    assert code == 3
    records = _records(tmp_path / "out")
    assert len(records) == 30 and {r["status"] for r in records} == {"blocked_egress_not_configured"}
    assert all(r["records"] == 0 and r["data_origin"] == "live_provider_api" for r in records)
    summary = json.loads((tmp_path / "out" / "acceptance_summary.json").read_text())
    assert summary["verdict"] == "BLOCKED_EXTERNAL"
    assert any("SYCO_PUBLIC_EGRESS_PROXY" in need for need in summary["needs"])
    assert summary["environment"]["SEMANTIC_SCHOLAR_API_KEY"] == "set"
    assert "BLOCKED_EXTERNAL" in summary_file.read_text()
    everything = "".join(p.read_text() for p in (tmp_path / "out").iterdir()) + capsys.readouterr().out
    assert SECRET not in everything


@pytest.mark.parametrize("statuses,expected", [
    ({"success"}, "PASS"),
    ({"success", "zero_results"}, "PASS"),
    ({"success", "provider_timeout"}, "FAIL"),
    ({"success", "provider_malformed_response"}, "FAIL"),
    ({"success", "rate_limited"}, "FAIL"),
    ({"success", "blocked_egress_host_not_allowed"}, "BLOCKED_EXTERNAL"),
    ({"success", "blocked_invalid_credential"}, "BLOCKED_EXTERNAL"),
])
def test_verdict_rules(statuses, expected):
    cells = []
    for i, status in enumerate(sorted(statuses)):
        for provider in ("OpenAlex", "PubMed"):
            cells.append({"provider": provider, "scenario": f"P0{i}", "status": status,
                          "status_group": providers.STATUS_GROUPS[status],
                          "records": 3 if status == "success" else 0, "error_class": ""})
    decided = acceptance.verdict({"mode": "live", "machine_diagnostics": {"cells": cells}})
    assert decided["verdict"] == expected
    assert acceptance.EXIT_CODES[expected] == {"PASS": 0, "FAIL": 1, "BLOCKED_EXTERNAL": 3}[expected]


def test_a_provider_that_never_returns_records_fails():
    cells = [{"provider": "arXiv", "scenario": "P01", "status": "zero_results", "status_group": "success_empty",
              "records": 0}, {"provider": "PubMed", "scenario": "P01", "status": "success",
                              "status_group": "success", "records": 2}]
    decided = acceptance.verdict({"mode": "live", "machine_diagnostics": {"cells": cells}})
    assert decided["verdict"] == "FAIL" and "arXiv: no records for any frozen query" in decided["reasons"]


# --------------------------------------------------------------------------- workflow (CI-LIVE-FACET)

def _workflow():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_workflow_is_manual_only_and_read_only():
    document = _workflow()
    triggers = document.get("on", document.get(True))
    assert set(triggers) == {"workflow_dispatch"}
    assert document["permissions"] == {"contents": "read"}
    job = document["jobs"]["live-acceptance"]
    assert job["permissions"] == {"contents": "read", "id-token": "write"}
    assert job["env"]["ENABLE_CLAUDE_REPAIR"] == "false"


def test_workflow_pins_actions_and_uses_only_existing_secret_names():
    text = WORKFLOW.read_text(encoding="utf-8")
    for action in re.findall(r"uses:\s*([^\s#]+)", text):
        assert re.search(r"@[0-9a-f]{40}$", action), action
    used = set(re.findall(r"secrets\.([A-Z0-9_]+)", text))
    existing = set()
    for other in (ROOT / ".github/workflows").glob("*.yml"):
        if other != WORKFLOW:
            existing |= set(re.findall(r"secrets\.([A-Z0-9_]+)", other.read_text(encoding="utf-8")))
    assert used and used <= existing, used - existing


def test_workflow_never_prints_secret_values_and_runs_the_acceptance_command():
    document = _workflow()
    steps = document["jobs"]["live-acceptance"]["steps"]
    for step in steps:
        run = step.get("run", "")
        for line in run.splitlines():
            assert not re.search(r"(echo|printf|cat).*\$\{?(SYCO_PUBLIC_EGRESS_PROXY|SEMANTIC_SCHOLAR_API_KEY|"
                                 r"OPENALEX_API_KEY|OPENALEX_MAILTO|CROSSREF_MAILTO|TS_OIDC_CLIENT_ID|TS_OIDC_AUDIENCE)",
                                 line), line
        assert "set -x" not in run
    runs = "\n".join(s.get("run", "") for s in steps)
    assert "scripts/providers/scholarly_live_acceptance.py --live" in runs
    upload = next(s for s in steps if "upload-artifact" in s.get("uses", ""))
    assert upload["if"] == "always()" and upload["with"]["path"] == "${{ env.RESULTS_DIR }}"


def test_workflow_ends_blocked_or_failed_runs_as_failed_jobs():
    steps = _workflow()["jobs"]["live-acceptance"]["steps"]
    verdict = next(s for s in steps if s["name"] == "Verdict")
    assert verdict["if"] == "always()"
    assert "BLOCKED_EXTERNAL" in verdict["run"] and verdict["run"].count("exit 1") >= 4
    prereq = next(s for s in steps if s.get("id") == "prereq")
    assert "BLOCKED_EXTERNAL" in prereq["run"]
    gated = [s for s in steps if s.get("if") == "steps.prereq.outputs.ready == 'true'"]
    assert any("scholarly_live_acceptance" in s.get("run", "") for s in gated)
    assert any("tailscale/github-action" in s.get("uses", "") for s in gated)
