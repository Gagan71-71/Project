#!/usr/bin/env python3
"""Report-only supply-chain integrity check for dependency pins and CI actions.

Scans requirements*.txt, pyproject.toml, .github/workflows/*.yml and shell /
PowerShell scripts under scripts/ for patterns that let unreviewed code into a
build:

* dependencies pulled from arbitrary URLs or VCS refs (``git+``, ``name @ url``),
  extra package indexes and ``--trusted-host``;
* workflow ``uses:`` actions that are not pinned to a full commit SHA (a major
  tag from GitHub's own ``actions/`` / ``github/`` owners is tolerated);
* piping a download straight into a shell and installing over plain HTTP.

Severity: ``dangerous`` (exit 1 — e.g. ``curl ... | sh``, ``pip install
git+http://``, a plain-HTTP index), ``warning`` (should be tightened, never
fails the run), ``info``. ``--no-fail`` always exits 0. Output is a text table
or ``--json``. The scan reads files only; it performs no network access.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 and older
    tomllib = None

TRUSTED_TAG_OWNERS = {"actions", "github"}
_SHA = re.compile(r"[0-9a-f]{40}")
_USES = re.compile(r"^\s*(?:-\s*)?uses:\s*['\"]?([^'\"#\s]+)")
_REQ_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(\[[^\]]*\])?")

# (severity, rule id, pattern, message) applied to every line of shell-like text.
_SHELL_RULES = (
    ("dangerous", "pipe-to-shell",
     re.compile(r"\b(?:curl|wget|iwr|Invoke-WebRequest|irm|Invoke-RestMethod)\b[^\n|]*\|\s*(?:sudo\s+)?"
                r"(?:ba|z|da|k)?sh\b|\b(?:iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^\n|]*\|\s*iex\b", re.I),
     "Download piped straight into a shell; download, verify a checksum, then run."),
    ("dangerous", "insecure-vcs-install", re.compile(r"\bpip3?\b[^\n]*\binstall\b[^\n]*\bgit\+(?:http|git)://", re.I),
     "pip install from an unauthenticated VCS URL (git+http/git+git)."),
    ("dangerous", "insecure-http-install",
     re.compile(r"\bpip3?\b[^\n]*\binstall\b[^\n]*(?:--(?:extra-)?index-url[ =]|-i\s+|--find-links[ =]|-f\s+|(?<!--proxy)\s)http://", re.I),
     "pip install from a plain-HTTP index, link or archive."),
    ("warning", "trusted-host", re.compile(r"--trusted-host\b", re.I),
     "--trusted-host disables TLS verification for an index."),
    ("warning", "vcs-install", re.compile(r"\bpip3?\b[^\n]*\binstall\b[^\n]*\bgit\+https://(?![^\s@]+@[0-9a-f]{40}\b)", re.I),
     "pip install from a VCS ref that is not pinned to a commit SHA."),
    ("warning", "extra-index-url", re.compile(r"--extra-index-url\b", re.I),
     "--extra-index-url mixes indexes (dependency-confusion risk); prefer --index-url."),
)


@dataclass(frozen=True)
class Finding:
    severity: str
    rule: str
    path: str
    line: int
    detail: str


def _rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def scan_shell_text(text: str, path: str) -> list[Finding]:
    findings = []
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        for severity, rule, pattern, message in _SHELL_RULES:
            if pattern.search(line):
                findings.append(Finding(severity, rule, path, number, message))
    return findings


def _requirement_findings(spec: str, path: str, number: int) -> list[Finding]:
    spec = spec.strip()
    lowered = spec.lower()
    if re.match(r"(?:git|hg|svn|bzr)\+(?:http|git|svn)://", lowered) or re.search(r"@\s*(?:git|hg|svn|bzr)\+(?:http|git|svn)://", lowered):
        return [Finding("dangerous", "insecure-vcs-requirement", path, number,
                        "Requirement from an unauthenticated VCS URL.")]
    if re.match(r"http://", lowered) or re.search(r"@\s*http://", lowered):
        return [Finding("dangerous", "insecure-url-requirement", path, number,
                        "Requirement downloaded over plain HTTP.")]
    if re.match(r"(?:git|hg|svn|bzr)\+", lowered) or re.search(r"@\s*(?:git|hg|svn|bzr)\+", lowered):
        pinned = bool(re.search(r"@[0-9a-f]{40}(?:#|$)", lowered))
        return [] if pinned else [Finding("warning", "vcs-requirement", path, number,
                                          "VCS requirement not pinned to a commit SHA.")]
    if re.match(r"https://", lowered) or re.search(r"\s@\s*https://", lowered) or re.search(r"^[\w.\[\],-]+@https://", lowered):
        hashed = "#sha256=" in lowered
        return [] if hashed else [Finding("warning", "url-requirement", path, number,
                                          "Requirement from a direct URL without a #sha256= hash.")]
    name = _REQ_NAME.match(spec)
    if name and not re.search(r"[<>=!~]", spec[name.end():].split(";", 1)[0]):
        return [Finding("info", "unbounded-requirement", path, number,
                        "Requirement has no version specifier.")]
    return []


def scan_requirements_text(text: str, path: str) -> list[Finding]:
    findings = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("-"):
            option = line.split(None, 1)
            flag = option[0].split("=", 1)[0]
            value = (option[0].split("=", 1)[1] if "=" in option[0] else (option[1] if len(option) > 1 else "")).strip()
            if flag in {"-i", "--index-url", "--extra-index-url", "-f", "--find-links"} and value.lower().startswith("http://"):
                findings.append(Finding("dangerous", "insecure-index", path, number, "Plain-HTTP package index or link."))
            elif flag == "--trusted-host":
                findings.append(Finding("warning", "trusted-host", path, number, "--trusted-host disables TLS verification."))
            elif flag == "--extra-index-url":
                findings.append(Finding("warning", "extra-index-url", path, number, "Extra index (dependency-confusion risk)."))
            elif flag in {"-e", "--editable"} and value not in {".", "./"} and not value.startswith(("./", "../")):
                findings.extend(_requirement_findings(value, path, number) or
                                [Finding("warning", "editable-remote", path, number, "Editable install from a remote source.")])
            continue
        findings.extend(_requirement_findings(line, path, number))
    return findings


def scan_pyproject_text(text: str, path: str) -> list[Finding]:
    if tomllib is None:
        return [Finding("info", "pyproject-skipped", path, 0, "tomllib unavailable; pyproject not scanned.")]
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return [Finding("warning", "pyproject-unparseable", path, 0, "pyproject.toml could not be parsed.")]
    project = data.get("project", {})
    specs = list(data.get("build-system", {}).get("requires", []))
    specs += list(project.get("dependencies", []))
    for group in project.get("optional-dependencies", {}).values():
        specs += list(group)
    findings = []
    for spec in specs:
        for finding in _requirement_findings(str(spec), path, 0):
            if finding.rule != "unbounded-requirement":
                findings.append(Finding(finding.severity, finding.rule, path, 0, f"{finding.detail} ({spec})"))
    return findings


def classify_action_ref(ref: str) -> tuple[str, str] | None:
    """Return (severity, message) for a workflow ``uses:`` value, or None if acceptable."""
    if ref.startswith("./"):
        return None
    if ref.startswith("docker://"):
        return None if "@sha256:" in ref else ("warning", "Docker action not pinned to an image digest.")
    if "@" not in ref:
        return ("warning", "Action reference has no version.")
    target, version = ref.rsplit("@", 1)
    if _SHA.fullmatch(version):
        return None
    owner = target.split("/", 1)[0].lower()
    if owner in TRUSTED_TAG_OWNERS and re.fullmatch(r"v\d+", version):
        return ("info", "Trusted first-party action on a major tag; a SHA pin is stronger.")
    if version in {"main", "master", "HEAD", "latest"}:
        return ("warning", "Action pinned to a moving branch.")
    return ("warning", "Action pinned to a tag, not a commit SHA.")


def scan_workflow_text(text: str, path: str) -> list[Finding]:
    findings = scan_shell_text(text, path)
    for number, line in enumerate(text.splitlines(), 1):
        match = _USES.match(line)
        if not match:
            continue
        verdict = classify_action_ref(match.group(1))
        if verdict:
            findings.append(Finding(verdict[0], "action-pin", path, number, f"{verdict[1]} ({match.group(1)})"))
    return findings


def scan_repository(root: Path) -> list[Finding]:
    root = root.resolve()
    findings: list[Finding] = []
    requirement_files = sorted(set(root.glob("requirements*.txt")) | set(root.glob("requirements/**/*.txt")))
    for path in requirement_files:
        findings += scan_requirements_text(path.read_text(encoding="utf-8", errors="replace"), _rel(path, root))
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        findings += scan_pyproject_text(pyproject.read_text(encoding="utf-8"), _rel(pyproject, root))
    workflows = root / ".github" / "workflows"
    for path in sorted(list(workflows.glob("*.yml")) + list(workflows.glob("*.yaml"))):
        findings += scan_workflow_text(path.read_text(encoding="utf-8", errors="replace"), _rel(path, root))
    for pattern in ("scripts/**/*.sh", "scripts/**/*.ps1"):
        for path in sorted(root.glob(pattern)):
            findings += scan_shell_text(path.read_text(encoding="utf-8", errors="replace"), _rel(path, root))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument("--no-fail", action="store_true", help="always exit 0 (pure report)")
    parser.add_argument("--min-severity", choices=("info", "warning", "dangerous"), default="warning",
                        help="lowest severity to print (all severities are counted)")
    args = parser.parse_args(argv)
    findings = scan_repository(args.root)
    counts = {level: sum(f.severity == level for f in findings) for level in ("dangerous", "warning", "info")}
    order = {"info": 0, "warning": 1, "dangerous": 2}
    shown = [f for f in findings if order[f.severity] >= order[args.min_severity]]
    if args.json:
        print(json.dumps({"counts": counts, "findings": [asdict(f) for f in shown]}, indent=2))
    else:
        for f in sorted(shown, key=lambda f: (-order[f.severity], f.path, f.line)):
            print(f"{f.severity.upper():9} {f.rule:26} {f.path}:{f.line}  {f.detail}")
        print(f"dependency integrity: {counts['dangerous']} dangerous, {counts['warning']} warning, "
              f"{counts['info']} info")
    return 1 if counts["dangerous"] and not args.no_fail else 0


if __name__ == "__main__":
    sys.exit(main())
