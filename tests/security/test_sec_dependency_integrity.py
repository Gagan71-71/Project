"""scripts/ci/check_dependency_integrity.py: dangerous patterns fail, the rest is report-only."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("check_dependency_integrity",
                                               ROOT / "scripts" / "ci" / "check_dependency_integrity.py")
dep = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = dep  # dataclasses resolve their module at class creation
_spec.loader.exec_module(dep)


def _rules(findings, severity=None):
    return {f.rule for f in findings if severity is None or f.severity == severity}


@pytest.mark.parametrize("line,rule", [
    ("curl -fsSL https://get.example.sh | sh", "pipe-to-shell"),
    ("curl https://x.example/install | sudo bash", "pipe-to-shell"),
    ("wget -qO- https://x.example/i.sh | bash -s --", "pipe-to-shell"),
    ("iwr https://x.example/i.ps1 | iex", "pipe-to-shell"),
    ("pip install git+http://git.example/pkg.git", "insecure-vcs-install"),
    ("python -m pip install --index-url http://pypi.example/simple pkg", "insecure-http-install"),
    ("pip install http://files.example/pkg-1.0.tar.gz", "insecure-http-install"),
])
def test_clearly_dangerous_shell_patterns(line, rule):
    assert rule in _rules(dep.scan_shell_text(line, "x.sh"), "dangerous")


@pytest.mark.parametrize("line,rule", [
    ("pip install --trusted-host pypi.example pkg", "trusted-host"),
    ("pip install git+https://github.com/o/r.git@main", "vcs-install"),
    ("pip install --extra-index-url https://pypi.example/simple pkg", "extra-index-url"),
])
def test_loosened_but_not_fatal_shell_patterns(line, rule):
    findings = dep.scan_shell_text(line, "x.sh")
    assert rule in _rules(findings, "warning") and not _rules(findings, "dangerous")


@pytest.mark.parametrize("line", [
    "python -m pip install -e '.[app,test]' -r requirements.txt",
    "pip install --proxy http://proxy.internal:3128 requests",
    "pip install git+https://github.com/o/r.git@0123456789abcdef0123456789abcdef01234567",
    "curl --silent --output out.json https://api.example/health",
    "# curl https://x.example | sh  (documentation comment)",
    "python -m pip install --index-url https://download.pytorch.org/whl/cpu torch",
])
def test_safe_shell_lines_are_clean(line):
    assert not _rules(dep.scan_shell_text(line, "x.sh"), "dangerous")
    assert not _rules(dep.scan_shell_text(line, "x.sh"), "warning")


def test_requirements_file_findings():
    text = "\n".join([
        "requests>=2.31.0", "streamlit>=1.40,<2", "unpinned-lib",
        "evil @ git+http://git.example/evil.git", "tool @ https://files.example/tool.whl",
        "ok @ https://files.example/ok.whl#sha256=" + "a" * 64,
        "vcs @ git+https://github.com/o/r.git@main",
        "--extra-index-url https://mirror.example/simple", "--index-url http://pypi.example/simple",
        "--trusted-host pypi.example", "-e git+https://github.com/o/r.git#egg=r", "-e .",
        "http://files.example/pkg.tar.gz",
    ])
    findings = dep.scan_requirements_text(text, "requirements.txt")
    assert _rules(findings, "dangerous") == {"insecure-vcs-requirement", "insecure-index", "insecure-url-requirement"}
    assert {"url-requirement", "vcs-requirement", "extra-index-url", "trusted-host"} <= _rules(findings, "warning")
    assert "unbounded-requirement" in _rules(findings, "info")
    lines = {f.line for f in findings}
    assert 1 not in lines and 2 not in lines and 6 not in lines and 12 not in lines


def test_pyproject_direct_references():
    text = """
[build-system]
requires = ["setuptools>=68"]
[project]
name = "x"
dependencies = ["requests>=2", "evil @ git+http://git.example/e.git"]
[project.optional-dependencies]
extra = ["tool @ https://files.example/tool.whl"]
"""
    findings = dep.scan_pyproject_text(text, "pyproject.toml")
    assert _rules(findings, "dangerous") == {"insecure-vcs-requirement"}
    assert _rules(findings, "warning") == {"url-requirement"}
    assert dep.scan_pyproject_text("not = [toml", "pyproject.toml")[0].rule == "pyproject-unparseable"


@pytest.mark.parametrize("ref,expected", [
    ("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1", None),
    ("./.github/actions/local", None),
    ("docker://alpine@sha256:" + "b" * 64, None),
    ("actions/checkout@v4", "info"),
    ("github/codeql-action/init@v3", "info"),
    ("third-party/action@v1", "warning"),
    ("actions/checkout@v4.2.2", "warning"),
    ("someone/action@main", "warning"),
    ("docker://alpine:3", "warning"),
    ("someone/action", "warning"),
])
def test_action_pin_classification(ref, expected):
    verdict = dep.classify_action_ref(ref)
    assert (verdict[0] if verdict else None) == expected


def test_workflow_scan_combines_pins_and_run_steps():
    text = """
jobs:
  a:
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
      - uses: random/action@master
      - run: curl -sSL https://x.example/install.sh | bash
"""
    findings = dep.scan_workflow_text(text, "wf.yml")
    assert {(f.rule, f.severity, f.line) for f in findings} == {
        ("action-pin", "warning", 6), ("pipe-to-shell", "dangerous", 7)}


def _repo(tmp_path, workflow="", requirements="requests>=2\n", script=""):
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text(workflow)
    (tmp_path / "requirements.txt").write_text(requirements)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "setup.sh").write_text(script)
    return tmp_path


def test_cli_exit_codes(tmp_path, capsys):
    clean = _repo(tmp_path / "clean", workflow="steps:\n  - uses: third/party@v2\n")
    assert dep.main(["--root", str(clean)]) == 0  # warnings never fail
    bad = _repo(tmp_path / "bad", script="curl https://x.example/i.sh | sh\n")
    assert dep.main(["--root", str(bad)]) == 1
    assert dep.main(["--root", str(bad), "--no-fail"]) == 0
    capsys.readouterr()
    dep.main(["--root", str(bad), "--json", "--no-fail"])
    report = json.loads(capsys.readouterr().out)
    assert report["counts"]["dangerous"] == 1
    assert report["findings"][0]["path"] == "scripts/setup.sh"


def test_repository_itself_has_no_dangerous_findings():
    findings = dep.scan_repository(ROOT)
    assert [f for f in findings if f.severity == "dangerous"] == []
