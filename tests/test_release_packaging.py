import ast
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def test_application_and_service_entrypoints_parse():
    for filename in ("app.py", "api_server.py", "mcp_server.py"):
        ast.parse((ROOT / filename).read_text(encoding="utf-8"), filename=filename)


def test_cross_platform_launchers_and_environment_template_exist():
    mac = ROOT / "RUN_RESEARCH_WORKSPACE.command"
    win = ROOT / "RUN_RESEARCH_WORKSPACE_WINDOWS.bat"
    env = ROOT / ".env.example"
    monitor_mac = ROOT / "scripts" / "install_daily_monitor_macos.sh"
    monitor_win = ROOT / "scripts" / "install_daily_monitor_windows.ps1"
    assert mac.is_file() and win.is_file() and env.is_file() and monitor_mac.is_file() and monitor_win.is_file()
    assert "python -m streamlit run app.py" in mac.read_text(encoding="utf-8")
    bat = win.read_text(encoding="utf-8")
    assert "py -3" in bat and "python -m streamlit run app.py" in bat
    assert "RESEARCH_LLM_ENDPOINT" in env.read_text(encoding="utf-8")
    assert os.access(mac, os.X_OK)
    assert os.access(ROOT / "CONTROL_CENTER.command", os.X_OK)
    assert 'pip install -e ".[app,test]"' in (ROOT / "README.md").read_text(encoding="utf-8")


def test_macos_launcher_has_valid_shell_syntax():
    result = subprocess.run(["bash", "-n", str(ROOT / "RUN_RESEARCH_WORKSPACE.command")],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_gitignore_excludes_local_build_state_and_secrets_but_keeps_template():
    rules=(ROOT/".gitignore").read_text(encoding="utf-8")
    assert ".env.*" in rules and "!.env.example" in rules
    for rule in (".venv/", "__pycache__/", "build/", "dist/", "*.egg-info/", "*.log", ".aws/", ".ssh/"):
        assert rule in rules
    assert "benchmark/" not in rules.splitlines()
    assert "tests/" not in rules.splitlines()
    assert "data/" not in rules.splitlines()


def test_blinded_reviewer_key_is_not_in_distributable_workspace():
    key = ROOT / "benchmark" / "equal_top50_review" / "reviewer_blinding_key_DO_NOT_SHARE.csv"
    assert not key.exists(), "Private reviewer unblinding key must not ship in the application package"
