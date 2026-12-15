from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ops" / "bootstrap_gateway_launchagent.py"


def fake_launchctl(tmp_path: Path, *, gui=True, user=True, stuck=False, delay_polls=0, bootstrap_fails=False):
    state = tmp_path / "state"
    calls = tmp_path / "calls"
    pending = tmp_path / "pending"
    state.write_text("loaded\n")
    program = tmp_path / "launchctl"
    program.write_text(f'''#!/usr/bin/env python3
import os, pathlib, sys
state=pathlib.Path({str(state)!r}); calls=pathlib.Path({str(calls)!r}); pending=pathlib.Path({str(pending)!r})
a=sys.argv[1:]; calls.write_text(calls.read_text() + " ".join(a) + "\\n" if calls.exists() else " ".join(a)+"\\n")
if a[:1] == ["print"]:
    target=a[1]
    if target.endswith("com.project.autonomy.ollama-gateway") and pending.exists():
        count=int(pending.read_text())
        if count > 0: pending.write_text(str(count-1))
        else: state.write_text("unloaded\\n"); pending.unlink()
    if target == "gui/{os.getuid()}" and {gui!r}: print("gui domain OLLAMA_GATEWAY_TOKEN=" + os.environ.get("OLLAMA_GATEWAY_TOKEN", "")); raise SystemExit(0)
    if target == "user/{os.getuid()}" and {user!r}: print("user domain"); raise SystemExit(0)
    if target.endswith("com.project.autonomy.ollama-gateway") and state.read_text().strip() == "loaded": print("service loaded"); raise SystemExit(0)
    raise SystemExit(113)
if a[:1] == ["bootout"]:
    if {delay_polls!r}: pending.write_text(str({delay_polls!r}))
    elif not {stuck!r}: state.write_text("unloaded\\n")
    raise SystemExit(0)
if a[:1] == ["bootstrap"]:
    if {bootstrap_fails!r}: print("simulated bootstrap error", file=sys.stderr); raise SystemExit(5)
    state.write_text("loaded\\n"); raise SystemExit(0)
if a[:1] == ["print-disabled"]: print("disabled services: none"); raise SystemExit(0)
raise SystemExit(0)
''')
    program.chmod(0o755)
    return program, calls


def run_helper(tmp_path: Path, launchctl: Path, *, wait="0.03", poll="0.005"):
    report = tmp_path / "report"
    env = os.environ.copy()
    env.update({"LAUNCHCTL_BIN": str(launchctl), "LAUNCHD_REMOVE_WAIT_SECONDS": wait,
                "LAUNCHD_POLL_INTERVAL_SECONDS": poll, "OLLAMA_GATEWAY_TOKEN": "s" * 48})
    result = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path / "agent.plist"), str(report)],
                            text=True, capture_output=True, env=env)
    return result, report


def test_prefers_gui_domain_and_orders_bootout_before_bootstrap(tmp_path):
    launchctl, calls = fake_launchctl(tmp_path)
    result, report = run_helper(tmp_path, launchctl)
    assert result.returncode == 0, result.stderr
    assert (report / "launchd-domain.txt").read_text() == f"service_domain=gui/{os.getuid()}\n"
    lines = calls.read_text().splitlines()
    bootout = next(i for i, line in enumerate(lines) if line.startswith("bootout gui/"))
    bootstrap = next(i for i, line in enumerate(lines) if line.startswith("bootstrap gui/"))
    assert bootout < bootstrap
    assert not any(line.startswith("bootstrap user/") for line in lines)


def test_waits_for_asynchronous_teardown_before_bootstrap(tmp_path):
    launchctl, calls = fake_launchctl(tmp_path, delay_polls=2)
    result, _ = run_helper(tmp_path, launchctl, wait="60")
    assert result.returncode == 0, result.stderr
    lines = calls.read_text().splitlines()
    bootout = next(i for i, line in enumerate(lines) if line.startswith("bootout gui/"))
    bootstrap = next(i for i, line in enumerate(lines) if line.startswith("bootstrap gui/"))
    assert bootstrap - bootout >= 4


def test_uses_user_domain_only_when_gui_domain_is_unavailable(tmp_path):
    launchctl, _ = fake_launchctl(tmp_path, gui=False, user=True)
    result, report = run_helper(tmp_path, launchctl)
    assert result.returncode == 0, result.stderr
    assert (report / "launchd-domain.txt").read_text() == f"service_domain=user/{os.getuid()}\n"


def test_refuses_bootstrap_if_old_service_never_disappears(tmp_path):
    launchctl, calls = fake_launchctl(tmp_path, stuck=True)
    result, report = run_helper(tmp_path, launchctl, wait="0.02")
    assert result.returncode != 0
    assert (report / "launchd-removal-error.txt").exists()
    assert not any(line.startswith("bootstrap ") for line in calls.read_text().splitlines())


def test_bootstrap_failure_captures_diagnostics_and_redacts_secret(tmp_path):
    launchctl, _ = fake_launchctl(tmp_path, bootstrap_fails=True)
    result, report = run_helper(tmp_path, launchctl)
    assert result.returncode == 5
    assert "simulated bootstrap error" in (report / "launchd-bootstrap-error.txt").read_text()
    assert (report / "launchd-domain-state.txt").exists()
    assert "[REDACTED]" in (report / "launchd-domain-state.txt").read_text()
    assert "s" * 48 not in "".join(p.read_text(errors="replace") for p in report.glob("*.txt"))
