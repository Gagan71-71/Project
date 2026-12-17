"""The one-file launcher (formidable.sh) must fail closed and never print secrets."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "formidable.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")


def _run(args, proxy, tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.upper().endswith("_PROXY")}
    env["SYCO_PUBLIC_EGRESS_PROXY"] = proxy
    env["HOME"] = str(tmp_path)
    return subprocess.run(["bash", str(LAUNCHER), *args], capture_output=True, text=True,
                          env=env, cwd=tmp_path, timeout=120, check=False, stdin=subprocess.DEVNULL)


@pytest.mark.parametrize("proxy", ["", "http://user:s3cretpw@proxy.example:3128", "socks5://proxy.example:1080"])
def test_unusable_proxy_stops_before_any_network_step(proxy, tmp_path):
    p = _run(["--check", "--no-update"], proxy, tmp_path)
    out = p.stdout + p.stderr
    assert p.returncode == 2
    assert "STOP" in out
    assert "One live search" not in out  # the network search step never starts
    assert "s3cretpw" not in out


def test_unknown_option_is_refused(tmp_path):
    p = _run(["--open-everything"], "", tmp_path)
    assert p.returncode == 64


def test_launchers_are_executable_and_windows_file_uses_crlf():
    assert os.access(LAUNCHER, os.X_OK)
    assert os.access(ROOT / "Formidable.command", os.X_OK)
    assert b"\r\n" in (ROOT / "formidable.cmd").read_bytes()


def test_squid_sync_step_is_mac_only_and_can_be_skipped(tmp_path):
    p = _run(["--check", "--no-update"], "", tmp_path)
    out = p.stdout + p.stderr
    assert "Step 2 of 5" in out
    if os.uname().sysname != "Darwin":
        assert "only runs on the Mac that hosts Squid" in out
    q = _run(["--check", "--no-update", "--no-squid-sync"], "", tmp_path)
    assert "Skipped (--no-squid-sync)." in q.stdout


def test_launcher_runs_the_reviewed_allowlist_script_with_backup_and_start():
    text = LAUNCHER.read_text()
    assert "bash scripts/ops/configure_research_egress.sh --apply --start" in text
    assert (ROOT / "scripts" / "ops" / "configure_research_egress.sh").is_file()
