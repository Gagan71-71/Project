#!/usr/bin/env python3
"""Event-triggered CI failure debugger for Causal Engine Autonomous QA.

Runs from the protected default branch (``workflow_run``) or by manual dispatch
with an explicit run ID. It never checks out or executes the failing code.

For one workflow run it:
  1. reads the run, its jobs for the triggering attempt, failed steps and logs;
  2. classifies the failure (pure function ``classify`` -- unit tested);
  3. creates ONE durable GitHub issue per run ID (later attempts update it);
  4. acts within strict bounds:
       infrastructure_transient -> re-run failed jobs once (attempt 1 only)
       product_code_defect / test_defect -> dispatch the repair agent only when
         ENABLE_CLAUDE_REPAIR == "true", same-repo, not a repair/** branch,
         once per commit and below a daily cap
       everything else -> recorded for human review
  5. when a re-run attempt later succeeds, records that on the incident but
     keeps it open: a passing retry is not evidence of a fix.

All log text, branch names and commit messages are untrusted data. They are
only ever written inside fenced code blocks, never interpreted.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.parse
from dataclasses import dataclass, field

MARKER_PREFIX = "ci-incident:run="
INCIDENT_LABEL = "ci-incident"
CATEGORIES = (
    "synthetic_test_failure",
    "product_code_defect",
    "test_defect",
    "dependency_environment",
    "infrastructure_transient",
    "configuration_permission",
    "timeout",
    "unclassified",
)
REPAIRABLE = {"product_code_defect", "test_defect"}
REPAIR_EVENTS = {"push", "pull_request", "schedule", "workflow_dispatch"}

# --------------------------------------------------------------------------
# Repository-wide intake policy
# --------------------------------------------------------------------------
# The responder listens to every workflow in the repository. These constants are
# policy, not a coverage list: a new workflow is triaged and recorded the moment it
# fails, but it is only retried or repaired after someone adds it here on purpose.
SELF_WORKFLOW_PATH = ".github/workflows/causal-engine-failure-responder.yml"
QA_WORKFLOW_PATH = ".github/workflows/causal-engine-autonomous-qa.yml"
GROUP_PREFIX = "ci-incident:group="
HEALTH_MARKER = "<!-- ci-responder-health -->"
HEALTH_LABEL = "ci-responder-health"
# Conclusions that open or update an incident. "cancelled" is deliberately absent:
# almost every cancellation here is concurrency superseding an older run.
INCIDENT_CONCLUSIONS = ("failure", "timed_out", "startup_failure")
# Only the QA workflow can reach the repair agent (matches autonomous_control/repair_policy.py).
REPAIR_WORKFLOW_PATHS = frozenset({QA_WORKFLOW_PATH})
# Re-running repeats a workflow's side effects, so only read-only CI that builds and
# tests the checked-out revision is retried. Anything that writes state, talks to the
# Mac, the tailnet or a paid API is never re-run automatically.
RETRY_SAFE_WORKFLOW_PATHS = frozenset({
    QA_WORKFLOW_PATH,
    ".github/workflows/research-workspace-ci.yml",
    ".github/workflows/browser-e2e.yml",
    ".github/workflows/security-platform-ci.yml",
    ".github/workflows/workflow-lint.yml",
    ".github/workflows/autonomy-control-contract-ci.yml",
})

# --------------------------------------------------------------------------
# Classification (pure; no I/O)
# --------------------------------------------------------------------------

_CONFIG = [
    r"spending limit needs to be increased",
    r"recent account payments have failed",
    r"Resource not accessible by integration",
    r"Bad credentials",
    r"HTTP 40[13]\b",
    r"Permission denied \(publickey\)",
    r"secret [A-Z_]+ is not set",
    r"Unrecognized named-value",
    r"workflow is not valid",
    r"The workflow is not valid",
    r"Invalid workflow file",
    r"requires (?:the )?[A-Z_]+ (?:secret|variable)",
]
_INFRA = [
    r"The runner has received a shutdown signal",
    r"lost communication with the server",
    r"The operation was canceled",
    r"ECONNRESET",
    r"Connection reset by peer",
    r"\b50[234] (?:Bad Gateway|Service Unavailable|Gateway Time-?out)",
    r"Temporary failure in name resolution",
    r"Could not resolve host",
    r"Read timed out",
    r"TLS handshake timeout",
    r"No space left on device",
    r"Failed to download action",
    r"Unable to download artifact",
    r"(?:ConnectionError|ConnectTimeout|ReadTimeout).{0,120}(?:Max retries exceeded|timed out)",
]
# GitHub reports a job that hits timeout-minutes as a *cancelled* job and run (observed
# live on 2026-12-15, run 49617313205), with this annotation as the only evidence.
_TIMEOUT = re.compile(r"has exceeded the maximum execution time", re.I)
_SYNTHETIC_SELFTEST = re.compile(
    r"(?:deliberate synthetic failure for the CI self-test|synthetic (?:persistent|transient) failure for CI self-test|"
    r"tests?/test_qa_selftest_(?:synthetic|persistent)\.py::)", re.I)

_DEPENDENCY = [
    r"No matching distribution found",
    r"ResolutionImpossible",
    r"Could not find a version that satisfies",
    r"error: subprocess-exited-with-error",
    r"Found \d+ known vulnerabilit",
    r"E: Unable to locate package",
    r"Executable doesn't exist at .*ms-playwright",
    r"ModuleNotFoundError: No module named '(?!sycophancy_search)",
]
_SETUP_STEP = re.compile(
    r"^(set up job|checkout|run actions/checkout|set up python|run actions/setup-python|"
    r"download|upload|post |complete job)", re.I)
_INSTALL_STEP = re.compile(r"install|dependenc|apt|playwright|pip", re.I)
_SECURITY_STEP = re.compile(r"audit|bandit|secret|security", re.I)
_TEST_STEP = re.compile(r"pytest|test|regression|apptest|browser|e2e|smoke|compile|build|wheel|package", re.I)

_PYTEST_RESULT = re.compile(r"^(?:[\d:TZ.\-]+\s+)?(FAILED|ERROR)\s+(\S+?)(?:\s+-\s+(.*))?$", re.M)
_FRAME = re.compile(r'^(?:[\d:TZ.\-]+\s+)?(\S+\.py):(\d+): (\w+)', re.M)
_COLLECTION = re.compile(r"ERROR collecting (\S+)|fixture '[^']+' not found|ImportError while importing test module", re.I)


def _any(patterns: list[str], text: str) -> str | None:
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            return m.group(0)
    return None


@dataclass
class Classification:
    category: str
    rationale: str
    confidence: str
    failing_tests: list[str] = field(default_factory=list)


def classify(jobs: list[dict], logs: dict[str, str]) -> Classification:
    """Classify a failed run.

    ``jobs``: failed jobs, each ``{"name", "runner_name", "steps": [{"name","conclusion"}], "annotations": [str]}``
    ``logs``: job name -> log text (may be empty).
    First matching rule wins; the order encodes which evidence is most decisive.
    """
    failed_steps = [s.get("name", "") for j in jobs for s in (j.get("steps") or [])
                    if s.get("conclusion") in ("failure", "timed_out")]
    annotations = "\n".join(a for j in jobs for a in (j.get("annotations") or []))
    text = annotations + "\n" + "\n".join(logs.values())
    tests = sorted({m.group(2) for m in _PYTEST_RESULT.finditer(text) if "::" in m.group(2) or m.group(2).endswith(".py")})

    if not jobs:
        return Classification("unclassified", "GitHub returned no failed job records for this attempt.", "low")

    no_runner = all(not j.get("runner_name") and not (j.get("steps") or []) for j in jobs)
    hit = _any(_CONFIG, text)
    if hit or no_runner:
        why = f"matched configuration/permission signature: {hit!r}" if hit else \
            "no runner was assigned and no step executed (billing, quota, policy or workflow configuration)"
        return Classification("configuration_permission", why, "high" if hit else "medium", tests)

    # A deliberately failing CI self-test is neither an application defect nor a transient outage.
    # Detect its explicit marker before broad network and assertion heuristics.
    synthetic = _SYNTHETIC_SELFTEST.search(text)
    if synthetic:
        return Classification("synthetic_test_failure",
                              f"explicit synthetic CI self-test marker: {synthetic.group(0)!r}; no retry or repair",
                              "high", tests)

    timeout = _TIMEOUT.search(text)
    if timeout:
        return Classification("timeout", "a job exceeded its time limit (a hang, a slow test or a slow runner); "
                              "the cancellation that follows is a consequence, not a network fault", "high", tests)

    hit = _any(_INFRA, text)
    if hit or (failed_steps and all(_SETUP_STEP.match(s) for s in failed_steps)):
        why = f"matched transient infrastructure signature: {hit!r}" if hit else \
            "only runner setup/checkout/artifact steps failed: " + ", ".join(failed_steps)
        return Classification("infrastructure_transient", why, "high" if hit else "medium", tests)

    hit = _any(_DEPENDENCY, text)
    if hit or (failed_steps and all(_INSTALL_STEP.search(s) or _SECURITY_STEP.search(s) for s in failed_steps)):
        why = f"matched dependency/environment signature: {hit!r}" if hit else \
            "only dependency installation or audit steps failed: " + ", ".join(failed_steps)
        return Classification("dependency_environment", why, "high" if hit else "medium", tests)

    if tests or any(_TEST_STEP.search(s) for s in failed_steps):
        coll = _COLLECTION.search(text)
        frames = [(f, int(n), exc) for f, n, exc in _FRAME.findall(text)]
        last_frames = _last_frame_per_failure(text)
        test_side = [f for f in last_frames if _is_test_path(f)]
        src_side = [f for f in last_frames if not _is_test_path(f)]
        only_errors = tests and all(m.group(1) == "ERROR" for m in _PYTEST_RESULT.finditer(text))
        if coll or (last_frames and not src_side and not _has_assertion(text)) or (only_errors and not src_side):
            why = "the failure is raised inside test code or test collection/fixtures, not product code"
            if coll:
                why += f" ({coll.group(0)!r})"
            return Classification("test_defect", why + "; provisional until reviewed", "medium", tests)
        if not tests and not frames:
            # Outside pytest (smoke checks, scripts, builds) a step named like a test failing is weak evidence.
            return Classification("product_code_defect",
                                  "a build or test step failed (" + ", ".join(failed_steps) + ") but no failing "
                                  "test identifier or traceback was found; provisional and low confidence",
                                  "low", tests)
        where = src_side[-1] if src_side else (frames[-1][0] if frames else "test assertions")
        why = (f"tests executed and failed; deepest failing frame is in {where}. An assertion or exception "
               "from application behaviour points to product code; provisional until reviewed")
        return Classification("product_code_defect", why, "medium", tests)

    return Classification("unclassified", "no known signature matched; failed steps: " +
                          (", ".join(failed_steps) or "none recorded"), "low", tests)


# When failed jobs disagree, the most actionable/decisive category wins. A transient
# signature in one job never masks a deterministic defect in another job, so a retry
# happens only when EVERY failed job looks transient.
_PRIORITY = ["configuration_permission", "synthetic_test_failure", "product_code_defect", "test_defect",
             "dependency_environment", "timeout", "infrastructure_transient", "unclassified"]


def classify_run(jobs: list[dict], logs: dict[str, str]) -> Classification:
    """Classify each failed job on its own evidence, then aggregate."""
    if not jobs:
        return classify(jobs, logs)
    per_job = [(j["name"], classify([j], {j["name"]: logs.get(j["name"], "")})) for j in jobs]
    best = min(per_job, key=lambda x: _PRIORITY.index(x[1].category))[1]
    tests = sorted({t for _, c in per_job for t in c.failing_tests})
    detail = "; ".join(f"{name}: {c.category}" for name, c in per_job)
    rationale = best.rationale if len(per_job) == 1 else f"{best.rationale}. Per job -> {detail}"
    return Classification(best.category, rationale, best.confidence, tests)


def failure_fingerprint(result: Classification, logs: dict[str, str]) -> str:
    """Stable, content-derived failure key; excludes timestamps and volatile line numbers."""
    signatures = []
    for name in sorted(logs):
        lines = (logs[name] or "").splitlines()
        selected = [line for line in lines if re.search(
            r"(FAILED|ERROR|Traceback|AssertionError|Exception|ModuleNotFoundError|SyntaxError|"
            r"ConnectionError|ConnectionResetError|HTTP [45][0-9]{2})", line, re.I
        )]
        for line in selected[:12]:
            value = sanitize(line, limit=1200).lower()
            value = re.sub(r"\d{4}-\d{2}-\d{2}[t ][^ ]+", "<timestamp>", value)
            # Elapsed times differ on every run ("1 failed, 14 passed in 1.43s").
            value = re.sub(r"\b\d+(?:\.\d+)?\s*(?:ms|s|sec|secs|seconds)\b", "<duration>", value)
            value = re.sub(r"\b\d+:\d{2}(?::\d{2})?(?:\.\d+)?\b", "<duration>", value)
            value = re.sub(r"(?<=:)\d+(?=[: ])", "#", value)
            value = re.sub(r"\b[0-9a-f]{12,64}\b", "<hash>", value)
            signatures.append(value)
    material = "\n".join([
        result.category,
        *sorted(result.failing_tests),
        *signatures,
    ])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _is_test_path(path: str) -> bool:
    return bool(re.search(r"(^|/)(tests?|conftest)(/|\.py$)|(^|/)test_[^/]*\.py$", path))


def _has_assertion(text: str) -> bool:
    return bool(re.search(r"^(?:[\d:TZ.\-]+\s+)?E\s+(?:AssertionError|assert )", text, re.M))


def _last_frame_per_failure(text: str) -> list[str]:
    """For each pytest traceback block, the file of the deepest ``path:line: Exc`` frame."""
    out: list[str] = []
    for block in re.split(r"^(?:[\d:TZ.\-]+\s+)?_{5,} .* _{5,}$", text, flags=re.M)[1:]:
        frames = _FRAME.findall(block)
        if frames:
            out.append(frames[-1][0])
    return out


# --------------------------------------------------------------------------
# Untrusted-text handling
# --------------------------------------------------------------------------

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_SECRETISH = re.compile(
    r"(sk-ant-[A-Za-z0-9_\-]{8,}|sk-[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,})")


def sanitize(text: str, limit: int = 6000) -> str:
    """Make untrusted log text safe to embed in a fenced Markdown block."""
    text = _ANSI.sub("", text or "")
    text = _SECRETISH.sub("[REDACTED]", text)
    text = text.replace("```", "'''").replace("@", "@\u200b")  # no fence breaks, no mentions
    text = "".join(ch for ch in text if ch in "\n\t" or ord(ch) >= 32)
    if len(text) > limit:
        text = "...[truncated]...\n" + text[-limit:]
    return text


def excerpt(log: str) -> str:
    """Keep the informative tail: pytest summary / tracebacks / error lines."""
    lines = (log or "").splitlines()
    keep = [i for i, ln in enumerate(lines) if re.search(
        r"(FAILED|ERROR|Error|error:|Traceback|^\S*\s*E\s|short test summary|passed|failed|##\[error\])", ln)]
    if not keep:
        return "\n".join(lines[-80:])
    start = max(0, keep[0] - 5)
    return "\n".join(lines[start:][-200:])


# --------------------------------------------------------------------------
# Incident rendering (pure)
# --------------------------------------------------------------------------

def marker(run_id: int | str) -> str:
    return f"<!-- {MARKER_PREFIX}{run_id} -->"


def group_marker(key: str) -> str:
    return f"<!-- {GROUP_PREFIX}{key} -->"


_RUN_MARKER_RE = re.compile(r"<!-- " + re.escape(MARKER_PREFIX) + r"(\d{1,20}) -->")


def run_ids_in(body: str) -> list[int]:
    """Run IDs recorded on an incident body (its own run plus correlated recurrences)."""
    return sorted({int(m) for m in _RUN_MARKER_RE.findall(body or "")})


def workflow_path(run: dict) -> str:
    return (run.get("path") or "").split("@", 1)[0]


def is_fork(run: dict, repo: str) -> bool:
    return (run.get("head_repository") or {}).get("full_name") != repo


def intake_decision(run: dict, repo: str) -> tuple[str, str]:
    """Decide what the responder does with one completed run (pure).

    Returns (decision, reason). Decisions: ``reject`` (not this repository),
    ``skip``, ``triage`` (durable incident), ``record_only`` (analyse in the run
    log only), ``record_success`` (a passing re-run or repair-branch QA).
    """
    if (run.get("repository") or {}).get("full_name") != repo:
        return "reject", "run belongs to another repository"
    if run.get("status") != "completed":
        return "skip", f"run status is {run.get('status')!r}, not completed"
    if workflow_path(run) == SELF_WORKFLOW_PATH:
        return "skip", ("the responder never triages its own runs (loop guard); its failures are "
                        "recorded by its self-health step and listed by reconciliation")
    conclusion = run.get("conclusion")
    if conclusion == "cancelled":
        # A job that hits timeout-minutes is reported as cancelled; only its jobs' annotations tell.
        return "inspect_cancelled", "cancelled run: inspect jobs for a time-limit cancellation"
    if conclusion == "success":
        attempt = int(run.get("run_attempt") or 1)
        if attempt > 1 or (run.get("head_branch") or "").startswith("repair/claude-"):
            return "record_success", "successful re-run or repair-branch QA: record outcome, never repair"
        return "skip", "successful run; nothing to do"
    if conclusion not in INCIDENT_CONCLUSIONS:
        return "skip", f"conclusion {conclusion!r} is not an incident conclusion"
    if is_fork(run, repo):
        return "record_only", ("run comes from a fork: evidence is analysed in this run's log only; "
                               "no public issue, retry or repair is driven by untrusted code")
    return "triage", f"{conclusion} run from this repository"


def retry_block_reasons(run: dict, repo: str, attempt: int, allow_retry: bool) -> list[str]:
    reasons = []
    if not allow_retry:
        reasons.append("retries are disabled for this invocation")
    if workflow_path(run) not in RETRY_SAFE_WORKFLOW_PATHS:
        reasons.append("workflow is not on the retry-safe list (a re-run could repeat side effects)")
    if is_fork(run, repo):
        reasons.append("fork runs are never re-run")
    if attempt != 1:
        reasons.append(f"the single transient retry was already used (attempt {attempt})")
    return reasons


def group_key(run: dict, fingerprint: str) -> str:
    """Correlates recurrences of the same failure on the same workflow and branch."""
    material = "\n".join([workflow_path(run), run.get("head_branch") or "", fingerprint])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def severity(run: dict, result: Classification, default_branch: str) -> str:
    if result.category == "synthetic_test_failure":
        return "low"
    if result.category == "configuration_permission" or (run.get("head_branch") or "") == default_branch:
        return "high"
    return "medium"


def candidate_categories(jobs: list[dict], logs: dict[str, str]) -> list[tuple[str, str]]:
    """Every category the evidence supports, most decisive first (pure)."""
    out: list[tuple[str, str]] = []
    failed_steps = [s.get("name", "") for j in jobs for s in (j.get("steps") or [])
                    if s.get("conclusion") in ("failure", "timed_out")]
    text = "\n".join(a for j in jobs for a in (j.get("annotations") or [])) + "\n" + "\n".join(logs.values())
    hit = _any(_CONFIG, text)
    if hit:
        out.append(("configuration_permission", f"signature {hit!r}"))
    elif jobs and all(not j.get("runner_name") and not (j.get("steps") or []) for j in jobs):
        out.append(("configuration_permission", "no runner assigned and no step executed"))
    m = _SYNTHETIC_SELFTEST.search(text)
    if m:
        out.append(("synthetic_test_failure", f"marker {m.group(0)!r}"))
    tests = [t for _, t, _ in _PYTEST_RESULT.findall(text)]
    if tests or any(_TEST_STEP.search(s) for s in failed_steps):
        out.append(("product_code_defect", "tests or build/test steps failed"))
        out.append(("test_defect", "the failure may sit in test code or fixtures"))
    hit = _any(_DEPENDENCY, text)
    if hit or (failed_steps and all(_INSTALL_STEP.search(s) or _SECURITY_STEP.search(s) for s in failed_steps)):
        out.append(("dependency_environment", f"signature {hit!r}" if hit else "only install/audit steps failed"))
    m = _TIMEOUT.search(text)
    if m:
        out.append(("timeout", "a job exceeded its time limit"))
    hit = _any(_INFRA, text)
    if hit or (failed_steps and all(_SETUP_STEP.match(s) for s in failed_steps)):
        out.append(("infrastructure_transient", f"signature {hit!r}" if hit else "only setup steps failed"))
    seen, ranked = set(), []
    for cat, why in sorted(out, key=lambda x: _PRIORITY.index(x[0])):
        if cat not in seen:
            seen.add(cat)
            ranked.append((cat, why))
    return ranked


_HYPOTHESIS = {
    "configuration_permission": "The run could not do its work because of repository, account, token or workflow configuration.",
    "synthetic_test_failure": "A deliberate CI self-test or coverage probe failed as designed.",
    "product_code_defect": "Application behaviour changed in this commit and tests caught it.",
    "test_defect": "The test code, fixtures or collection are broken rather than the application.",
    "dependency_environment": "A dependency, package index or tool installation failed or changed.",
    "infrastructure_transient": "A runner, network or hosted-service problem interrupted the run.",
    "timeout": "A job ran past its time limit: something hung, a test got slower or the runner was slow.",
    "unclassified": "No known failure signature matched; the cause is not established.",
}
_PLAN = {
    "configuration_permission": ["Read the failed step's error against the workflow's permissions, secrets and variables.",
                                 "Check billing, runner availability and token scopes for this repository.",
                                 "Re-run once only after the configuration is corrected."],
    "synthetic_test_failure": ["Confirm the run was started on purpose (probe branch or self-test).",
                               "No product action is needed."],
    "product_code_defect": ["Check out the exact commit and run the failing test identifiers.",
                            "Compare with the parent commit to isolate the change.",
                            "Confirm the deepest failing frame points at application code."],
    "test_defect": ["Run test collection on the exact commit.", "Inspect the fixture or import named in the error."],
    "dependency_environment": ["Re-run the install step locally with the same lock or requirements files.",
                               "Check whether the failing package or index changed upstream."],
    "infrastructure_transient": ["Check whether a later run of the same workflow on this branch passed.",
                                 "If it recurs, compare runner, region and failing host across runs."],
    "timeout": ["Find the step that was running when the limit hit.",
                "Compare its duration with recent successful runs of the same workflow.",
                "Run that step on the exact commit with a longer limit to see whether it finishes."],
    "unclassified": ["Read the failed step's full log.", "Reproduce the step on the exact commit."],
}
_ACTIONS = {
    "configuration_permission": "Fix the configuration by hand; nothing is retried or repaired automatically.",
    "synthetic_test_failure": "None. Close the incident once the probe's purpose is served.",
    "product_code_defect": "Human fix, or the gated repair agent for QA failures only when every repair gate allows it.",
    "test_defect": "Fix the test or fixture; the gated repair agent may propose a patch for QA failures only.",
    "dependency_environment": "Pin, update or restore the dependency; re-run after the fix.",
    "infrastructure_transient": "Wait for one bounded retry where policy allows it; investigate if it recurs.",
    "timeout": "Human review: fix the hang or raise the limit deliberately; timeouts are never retried or repaired.",
    "unclassified": "Human review of the failed step's log.",
}


def build_rca(run: dict, attempt: int, jobs: list[dict], logs: dict[str, str], result: Classification,
              later: dict, default_branch: str = "main") -> dict:
    """Evidence-grounded root-cause analysis built only from what was fetched (pure).

    ``later`` is ``{"status": "passed"|"none"|"unknown", "run_id": ..., "url": ...}``:
    whether a later run of the same workflow on the same branch passed.
    """
    failed_jobs = []
    for j in jobs:
        steps = [s["name"] for s in (j.get("steps") or []) if s.get("conclusion") in ("failure", "timed_out")]
        failed_jobs.append({"name": j.get("name"), "conclusion": j.get("conclusion"),
                            "failed_steps": steps, "runner": j.get("runner_name") or None,
                            "url": j.get("html_url")})
    with_logs = [j["name"] for j in jobs if (logs.get(j["name"]) or "").strip()
                 and not (logs.get(j["name"]) or "").startswith("(log download failed")]
    facts = [
        f"Workflow {run.get('name')!r} ({workflow_path(run) or 'path unknown'}) run {run.get('id')} attempt "
        f"{attempt} concluded {run.get('conclusion')!r} after a {run.get('event')!r} event.",
        f"Branch {run.get('head_branch')!r} at commit {run.get('head_sha')}.",
        f"{len(jobs)} failed job record(s); logs were retrieved for {len(with_logs)}.",
        f"{len(result.failing_tests)} failing test identifier(s) were parsed from the logs.",
    ]
    supporting = [f"Classifier: {result.rationale}"]
    supporting += [f"Job {fj['name']!r} failed at: {', '.join(fj['failed_steps']) or 'no step recorded'}"
                   for fj in failed_jobs]
    supporting += [f"Failing test: {t}" for t in result.failing_tests[:10]]
    candidates = candidate_categories(jobs, logs)
    contradictory = []
    if later.get("status") == "passed":
        contradictory.append(f"A later run ({later.get('run_id')}) of the same workflow on the same branch "
                             "passed, so the failure did not persist.")
    if len(jobs) > 1:
        cats = {classify([j], {j["name"]: logs.get(j["name"], "")}).category for j in jobs}
        if len(cats) > 1:
            contradictory.append("Failed jobs disagree: " + ", ".join(sorted(cats)) + ".")
    missing = []
    if not jobs:
        missing.append("GitHub returned no failed job records for this attempt.")
    for j in jobs:
        if j["name"] not in with_logs:
            missing.append(f"No log text was available for job {j['name']!r}.")
    if jobs and not any(j.get("annotations") for j in jobs):
        missing.append("No failure annotations were recorded.")
    if result.category in REPAIRABLE and not result.failing_tests:
        missing.append("No failing test identifiers, so the defect cannot be reproduced by test ID.")
    if run.get("conclusion") == "timed_out":
        missing.append("The run hit a time limit; there is no failing assertion to inspect.")
    if later.get("status") == "unknown":
        missing.append("Could not check whether a later run on this branch passed.")
    if result.category == "unclassified":
        missing.append("No known failure signature matched the available evidence.")
    alternatives = [{"category": c, "evidence": why} for c, why in candidates if c != result.category]
    return {
        "schema": "ci-rca-v1",
        "workflow": {"name": run.get("name"), "path": workflow_path(run)},
        "run_id": run.get("id"), "run_attempt": attempt, "run_url": run.get("html_url"),
        "head_sha": run.get("head_sha"), "head_branch": run.get("head_branch"), "event": run.get("event"),
        "conclusion": run.get("conclusion"),
        "failed_jobs": failed_jobs,
        "classification": result.category,
        "severity": severity(run, result, default_branch),
        "observed_facts": facts,
        "primary_hypothesis": _HYPOTHESIS[result.category],
        "causal_mechanism": result.rationale,
        "confidence": result.confidence,
        "verification_status": ("unverified: deterministic log-signature classification; nothing was "
                                "re-executed or reproduced by the responder"),
        "supporting_evidence": supporting,
        "contradictory_evidence": contradictory,
        "missing_evidence": missing,
        "alternative_hypotheses": alternatives,
        "verification_plan": _PLAN[result.category],
        "recommended_actions": _ACTIONS[result.category],
    }


def _bullets(items: list[str], empty: str) -> list[str]:
    return [f"- {_md(i)}" for i in items] or [f"- _{empty}_"]


def render_rca(rca: dict) -> list[str]:
    alts = [f"{a['category']} ({a['evidence']})" for a in rca["alternative_hypotheses"]]
    return [
        "### Root-cause analysis",
        f"**Primary hypothesis ({rca['confidence']} confidence, severity {rca['severity']}):** "
        f"{_md(rca['primary_hypothesis'])}",
        "",
        f"**Mechanism:** {_md(rca['causal_mechanism'])}",
        "",
        f"**Verification status:** {rca['verification_status']}",
        "",
        "**Observed facts**", *_bullets(rca["observed_facts"], "none"),
        "", "**Supporting evidence**", *_bullets(rca["supporting_evidence"], "none"),
        "", "**Contradictory evidence**", *_bullets(rca["contradictory_evidence"], "none found"),
        "", "**Missing evidence**", *_bullets(rca["missing_evidence"], "none identified"),
        "", "**Alternative hypotheses (ranked)**", *_bullets(alts, "none supported by the evidence"),
        "", "**Verification plan**", *[f"{i}. {_md(s)}" for i, s in enumerate(rca["verification_plan"], 1)],
        "", f"**Recommended action:** {_md(rca['recommended_actions'])}",
    ]


def render_incident(run: dict, attempt: int, jobs: list[dict], logs: dict[str, str],
                    result: Classification, action: str, server: str, repo: str,
                    rca: dict | None = None, group: str | None = None,
                    correlated: list[int] | None = None) -> str:
    sha = run["head_sha"]
    rows = []
    for j in jobs:
        failed = [s["name"] for s in (j.get("steps") or []) if s.get("conclusion") in ("failure", "timed_out")]
        rows.append(f"| [{_md(j['name'])}]({j.get('html_url', '')}) | {j.get('conclusion')} | "
                    f"{_md(', '.join(failed) or 'none recorded')} | {_md(j.get('runner_name') or 'not assigned')} |")
    tests = "\n".join(f"- `{_md(t)}`" for t in result.failing_tests[:50]) or "_none parsed from logs_"
    repro_ids = " ".join(result.failing_tests[:20])
    sections = []
    for j in jobs:
        log = logs.get(j["name"], "")
        ann = "\n".join(j.get("annotations") or [])
        body = sanitize((ann + "\n" if ann else "") + excerpt(log)) if (log or ann) else "(log unavailable)"
        sections.append(f"<details><summary>{_md(j['name'])}</summary>\n\n```text\n{body}\n```\n</details>")
    if workflow_path(run) == QA_WORKFLOW_PATH:
        repro = ["```bash", f"git fetch origin {sha} && git checkout {sha}",
                 'python -m pip install -e ".[app,test,pdf,ocr,browser]" -r requirements.txt',
                 f"DISABLE_EMBEDDINGS=1 python -m pytest -q {repro_ids}".rstrip(), "```"]
    else:
        repro = ["```bash", f"git fetch origin {sha} && git checkout {sha}", "```",
                 f"Then repeat the failed steps of `{_md(workflow_path(run))}` listed above."]
    ids = sorted(set(correlated or []) | {int(run["id"])})
    markers = [marker(i) for i in ids] + ([group_marker(group)] if group else [])
    correlated_lines = []
    if len(ids) > 1:
        correlated_lines = ["", "### Correlated runs (same workflow, branch and failure fingerprint)",
                            *[f"- {server}/{repo}/actions/runs/{i}" for i in ids]]
    return "\n".join([
        *markers,
        f"## CI incident: {_md(run['name'])} run {run['id']}",
        "",
        "| Field | Value |", "|---|---|",
        f"| Workflow | `{_md(workflow_path(run))}` |",
        f"| Run | {run['html_url']} (attempt {attempt}) |",
        f"| Source commit | [`{sha}`]({server}/{repo}/commit/{sha}) |",
        f"| Branch | `{_md(run.get('head_branch') or '')}` |",
        f"| Event | `{run.get('event')}` |",
        f"| Conclusion | **{run.get('conclusion')}**"
        + (f" (GitHub reported {run['reported_conclusion']})" if run.get("reported_conclusion") else "") + " |",
        f"| Classification | **{result.category}** ({result.confidence} confidence) |",
        f"| Automated action | {_md(action)} |",
        "",
        f"**Why:** {_md(result.rationale)}",
        "",
        "### Failed jobs and steps",
        "| Job | Conclusion | Failed steps | Runner |", "|---|---|---|---|",
        *rows,
        "",
        "### Failing tests",
        tests,
        "",
        *(render_rca(rca) + [""] if rca else []),
        "### Reproduce",
        *repro,
        *correlated_lines,
        "",
        "### Log evidence (untrusted text, sanitized)",
        *sections,
        "",
        "_Automated incident. A passing re-run does not close it: a human confirms root cause. "
        "The debugger never merges, deploys or edits code._",
    ])


def _md(s: str) -> str:
    return (s or "").replace("|", "\\|").replace("\n", " ").replace("@", "@\u200b")[:300]


# --------------------------------------------------------------------------
# GitHub API (via the gh CLI preinstalled on hosted runners)
# --------------------------------------------------------------------------

def gh(*args: str, data: dict | None = None, raw: bool = False, check: bool = True):
    cmd = ["gh", "api", "-H", "Accept: application/vnd.github+json", *args]
    if data is not None:
        cmd += ["--input", "-"]
    p = subprocess.run(cmd, input=json.dumps(data) if data is not None else None,
                       capture_output=True, text=True)
    if p.returncode != 0:
        if check:
            raise RuntimeError(f"gh api {' '.join(args[:2])} failed: {p.stderr.strip()[:500]}")
        print(f"::warning::gh api {args[0]} failed: {p.stderr.strip()[:300]}", file=sys.stderr)
        return None
    if raw:
        return p.stdout
    return json.loads(p.stdout) if p.stdout.strip() else {}


def ensure_labels(repo: str, names: dict[str, str]) -> None:
    for name, color in names.items():
        if gh(f"repos/{repo}/labels/{name}", check=False) is None:
            gh(f"repos/{repo}/labels", "-X", "POST", data={"name": name, "color": color}, check=False)


def find_incident(repo: str, run_id: int) -> dict | None:
    mk = marker(run_id)
    page = 1
    while page <= 10:
        items = gh(f"repos/{repo}/issues?labels={INCIDENT_LABEL}&state=all&per_page=100&page={page}")
        for it in items:
            if mk in (it.get("body") or ""):
                return it
        if len(items) < 100:
            return None
        page += 1
    return None


SUMMARY_JOBS = {"QA summary"}  # aggregate jobs: their failure only mirrors other jobs


def download_log(repo: str, job_id: int) -> str:
    # Job logs contain ANSI colour codes; sanitize() strips them before anything is rendered.
    for extra in (["--allow-escape-sequences"], []):
        p = subprocess.run(["gh", "api", *extra, f"repos/{repo}/actions/jobs/{job_id}/logs"],
                           capture_output=True, text=True)
        if p.returncode == 0 and p.stdout:
            return p.stdout
    return f"(log download failed: {p.stderr.strip()[:200]})"


def collect(repo: str, run_id: int, attempt: int) -> tuple[list[dict], dict[str, str]]:
    jobs = gh(f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100")["jobs"]
    for j in jobs:
        if j.get("conclusion") in ("failure", "timed_out", "cancelled"):
            ann = gh(f"repos/{repo}/check-runs/{j['id']}/annotations?per_page=50", check=False) or []
            j["annotations"] = [a.get("message", "") for a in ann
                                if a.get("annotation_level") in ("failure", "warning")]
    failed = [j for j in jobs if j.get("conclusion") in ("failure", "timed_out") or job_timed_out(j)]
    if any(j["name"] not in SUMMARY_JOBS for j in failed):
        failed = [j for j in failed if j["name"] not in SUMMARY_JOBS]
    logs: dict[str, str] = {}
    for j in failed:
        logs[j["name"]] = download_log(repo, j["id"]) if j.get("steps") else ""
    return failed, logs


def job_timed_out(job: dict) -> bool:
    return any(_TIMEOUT.search(a or "") for a in (job.get("annotations") or []))


def repair_block_reasons(repo: str, run: dict, incident: dict | None, cap: int,
                         fingerprint: str, failing_tests: list[str]) -> list[str]:
    reasons = []
    if workflow_path(run) not in REPAIR_WORKFLOW_PATHS:
        # Checked first and final: the repair agent and repair_policy.py accept QA failures only.
        return ["workflow is outside the repair allowlist (only Causal Engine Autonomous QA failures "
                "can reach the repair agent)"]
    if os.environ.get("ENABLE_CLAUDE_REPAIR", "").lower() != "true":
        reasons.append("repair agent disabled (repository variable ENABLE_CLAUDE_REPAIR is not 'true')")
    if (run.get("head_repository") or {}).get("full_name") != repo:
        reasons.append("run comes from a fork; untrusted code never reaches agent credentials")
    if (run.get("head_branch") or "").startswith("repair/"):
        reasons.append("failure is on a repair/** branch (no repair-of-repair loops)")
    if run.get("event") not in REPAIR_EVENTS:
        reasons.append(f"event {run.get('event')} is not eligible")
    if run.get("conclusion") != "failure":
        reasons.append("only reproducible failed conclusions, not timeouts, are repair eligible")
    if not isinstance(failing_tests, list) or not failing_tests:
        reasons.append("no deterministic failing test identifiers were recovered; refusing source repair")
        return reasons
    if incident and any(l["name"] == "repair-dispatched" for l in incident.get("labels", [])):
        reasons.append("a repair was already dispatched for this incident")
    history_path = f"repos/{repo}/actions/workflows/{os.environ['REPAIR_WORKFLOW']}/runs?per_page=100"
    year_ago = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    all_runs = gh(history_path + f"&created={urllib.parse.quote('>=' + year_ago)}",
                  check=False)
    if not isinstance(all_runs, dict) or not isinstance(all_runs.get("workflow_runs"), list):
        reasons.append("unable to verify lifetime repair history; refusing autonomous repair")
        return reasons
    prior = all_runs["workflow_runs"]
    if any(run["head_sha"] in (item.get("display_title") or "") for item in prior):
        reasons.append(f"a repair already ran for commit {run['head_sha'][:7]}")
    fingerprint_runs = [
        item for item in prior if fingerprint in (item.get("display_title") or "")
    ]
    if len(fingerprint_runs) >= 2:
        reasons.append("maximum two repair attempts for this failure fingerprint reached")
    elif len(prior) >= 100:
        reasons.append("repair history is truncated at 100 runs; fingerprint attempt count is uncertain")
    day_ago = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    daily_runs = gh(history_path + f"&created={urllib.parse.quote('>=' + day_ago)}",
                    check=False)
    if not isinstance(daily_runs, dict) or not isinstance(daily_runs.get("workflow_runs"), list):
        reasons.append("unable to verify daily repair history; refusing autonomous repair")
    elif len(daily_runs["workflow_runs"]) >= cap:
        reasons.append(f"daily repair cap of {cap} reached")
    return reasons



def reconcile_repair_pull_request(repo: str, run: dict, action: str) -> str:
    """Keep repair PR state truthful after its independent QA workflow completes."""
    branch = run.get("head_branch") or ""
    if not re.fullmatch(r"repair/claude-[0-9a-f]{7}-run-[0-9]{1,20}", branch):
        return "not a managed repair branch"
    owner = repo.split("/", 1)[0]
    pulls = gh(f"repos/{repo}/pulls?head={owner}:{urllib.parse.quote(branch, safe='/')}&state=open")
    if not isinstance(pulls, list):
        raise RuntimeError("GitHub returned an invalid repair PR listing")
    if not pulls:
        return "no open repair PR found"
    if len(pulls) != 1:
        raise RuntimeError("multiple open PRs share one repair branch; refusing automated reconciliation")
    pr = pulls[0]
    number = int(pr["number"])
    ensure_labels(repo, {
        "repair-validation-passed": "0e8a16",
        "repair-validation-pending-retry": "fbca04",
        "repair-validation-failed": "b60205",
    })
    if run.get("conclusion") == "success":
        gh(f"repos/{repo}/issues/{number}/labels", "-X", "POST",
           data={"labels": ["repair-validation-passed"]})
        gh(f"repos/{repo}/issues/{number}/comments", "-X", "POST", data={"body":
           f"Independent QA passed for repair branch {branch} at {run.get('head_sha')}. "
           "The PR remains a draft and still requires human review; no merge or deployment was performed."})
        return "QA passed; draft PR retained for human review"
    if action.startswith("re-ran failed jobs once"):
        gh(f"repos/{repo}/issues/{number}/labels", "-X", "POST",
           data={"labels": ["repair-validation-pending-retry"]})
        gh(f"repos/{repo}/issues/{number}/comments", "-X", "POST", data={"body":
           f"Repair QA attempt {run.get('run_attempt')} failed with a transient infrastructure classification. "
           "One bounded retry was requested. The draft PR remains blocked and will not be merged."})
        return "transient retry pending; draft PR remains blocked"
    gh(f"repos/{repo}/issues/{number}/labels", "-X", "POST",
       data={"labels": ["repair-validation-failed"]})
    gh(f"repos/{repo}/issues/{number}/comments", "-X", "POST", data={"body":
       f"Repair QA did not pass after the permitted retry policy (conclusion: {run.get('conclusion')}, "
       f"attempt: {run.get('run_attempt')}). This repair is rejected. The draft PR is being closed and "
       "its repair branch removed; no merge or deployment occurred."})
    closed = gh(f"repos/{repo}/pulls/{number}", "-X", "PATCH", data={"state": "closed"})
    if not isinstance(closed, dict) or closed.get("state") != "closed":
        raise RuntimeError("repair PR could not be confirmed closed; repair branch retained")
    gh(f"repos/{repo}/git/refs/heads/{urllib.parse.quote(branch, safe='/')}",
       "-X", "DELETE", check=False)
    return "QA failed; PR closed and repair branch cleanup attempted"


def later_run_status(repo: str, run: dict) -> dict:
    """Did a later run of the same workflow on the same branch pass? Read-only."""
    branch, wid = run.get("head_branch") or "", run.get("workflow_id")
    if not branch or not wid:
        return {"status": "unknown"}
    data = gh(f"repos/{repo}/actions/workflows/{wid}/runs?branch={urllib.parse.quote(branch, safe='')}"
              "&status=completed&per_page=30", check=False)
    if not isinstance(data, dict) or not isinstance(data.get("workflow_runs"), list):
        return {"status": "unknown"}
    for r in data["workflow_runs"]:
        if (r.get("conclusion") == "success" and r.get("id") != run.get("id")
                and (r.get("created_at") or "") > (run.get("created_at") or "")):
            return {"status": "passed", "run_id": r.get("id"), "url": r.get("html_url")}
    return {"status": "none"}


def incident_index(repo: str) -> list[dict]:
    """All ci-incident issues (open and closed), newest first, at most 1000."""
    out: list[dict] = []
    for page in range(1, 11):
        items = gh(f"repos/{repo}/issues?labels={INCIDENT_LABEL}&state=all&per_page=100&page={page}")
        out += [i for i in items if "pull_request" not in i]
        if len(items) < 100:
            break
    return out


def match_incident(index: list[dict], run_id: int, group: str | None) -> tuple[dict | None, str]:
    """Same run (any state) wins; otherwise an OPEN incident for the same failure group (pure)."""
    mk = marker(run_id)
    for it in index:
        if mk in (it.get("body") or ""):
            return it, "same run"
    if group:
        gm = group_marker(group)
        for it in index:
            if it.get("state") == "open" and gm in (it.get("body") or ""):
                return it, "same failure group"
    return None, ""


class Writer:
    """Every GitHub write goes through here, so dry-run mode provably writes nothing."""

    def __init__(self, dry_run: bool):
        self.dry_run = dry_run
        self.planned: list[str] = []

    def __call__(self, path: str, method: str, data: dict | None = None):
        if self.dry_run:
            self.planned.append(f"{method} {path}")
            return {"number": 0}
        return gh(path, "-X", method, data=data if data is not None else {})


def process_run(repo: str, server: str, run_id: int, *, event_attempt: int | None = None,
                allow_retry: bool = True, dry_run: bool = False, default_branch: str = "main",
                summary=None, index: list[dict] | None = None) -> dict:
    summary = summary or open(os.devnull, "w")
    write = Writer(dry_run)
    run = gh(f"repos/{repo}/actions/runs/{run_id}")
    if int(run.get("id") or 0) != int(run_id):
        raise RuntimeError("GitHub returned a different run than requested; refusing")
    wf = gh(f"repos/{repo}/actions/workflows/{run['workflow_id']}", check=False) or {}
    run["name"] = wf.get("name") or run.get("name")
    attempt = int(run.get("run_attempt") or 1)
    if event_attempt is not None:
        if not 1 <= event_attempt <= attempt:
            raise RuntimeError("event run_attempt is outside the run's recorded attempts; refusing")
        attempt = event_attempt
        run["run_attempt"] = attempt
    decision, reason = intake_decision(run, repo)
    report = {"run_id": run_id, "attempt": attempt, "workflow": workflow_path(run), "decision": decision,
              "reason": reason, "dry_run": dry_run}
    summary.write(f"## Failure intake\n- Run: {run.get('html_url')} (attempt {attempt})\n"
                  f"- Workflow: `{workflow_path(run)}`\n- Decision: **{decision}** ({reason})\n")
    if decision in ("reject", "skip"):
        return report

    if decision == "record_success":
        index = index if index is not None else incident_index(repo)
        if (run.get("head_branch") or "").startswith("repair/claude-") and not dry_run:
            summary.write(f"- Repair PR outcome: {reconcile_repair_pull_request(repo, run, 'QA passed')}\n")
        incident, _ = match_incident(index, run_id, None)
        if incident and attempt > 1:
            write(f"repos/{repo}/issues/{incident['number']}/comments", "POST", {"body":
                  f"Re-run attempt {attempt} of run {run['html_url']} **passed**. The incident stays open "
                  "until a human confirms the cause; a passing retry is not treated as a fix."})
            write(f"repos/{repo}/issues/{incident['number']}/labels", "POST", {"labels": ["retry-passed"]})
            report["incident"] = incident["number"]
        report["action"] = "recorded passing re-run" if incident else "no incident to update"
        return report

    jobs, logs = collect(repo, run_id, attempt)
    if decision == "inspect_cancelled":
        if not any(job_timed_out(j) for j in jobs):
            report.update(decision="skip", reason="cancelled without a job time limit "
                          "(superseded by a newer run or stopped by hand)")
            summary.write(f"- Re-decision: **skip** ({report['reason']})\n")
            return report
        run = dict(run, conclusion="timed_out", reported_conclusion="cancelled")
        decision = "record_only" if is_fork(run, repo) else "triage"
        report["decision"] = decision
        report["reason"] = "a job exceeded its time limit (GitHub reported the run as cancelled)"

    result = classify_run(jobs, logs)
    fingerprint = failure_fingerprint(result, logs)
    later = later_run_status(repo, run)
    rca = build_rca(run, attempt, jobs, logs, result, later, default_branch)
    report.update(category=result.category, confidence=result.confidence, fingerprint=fingerprint,
                  severity=rca["severity"], later_run=later.get("status"))

    if decision == "record_only":
        report["action"] = "analysed only (fork run): no issue, retry or repair"
        summary.write("\n".join(["", *render_rca(rca), ""]))
        return report

    group = group_key(run, fingerprint)
    index = index if index is not None else incident_index(repo)
    incident, how = match_incident(index, run_id, group)

    action = "recorded for human review; no automatic action for this class"
    extra_labels = [f"ci:{result.category}"]
    if result.category == "infrastructure_transient":
        blocked = retry_block_reasons(run, repo, attempt, allow_retry)
        if not blocked:
            write(f"repos/{repo}/actions/runs/{run_id}/rerun-failed-jobs", "POST", {})
            action = "re-ran failed jobs once (transient retry 1 of 1); a pass will NOT close this incident"
            extra_labels.append("retry-requested")
        else:
            action = "no retry: " + "; ".join(blocked)
    elif result.category in REPAIRABLE:
        reasons = repair_block_reasons(repo, run, incident, int(os.environ.get("REPAIR_DAILY_CAP", "3")),
                                       fingerprint, result.failing_tests)
        action = ("repair agent not dispatched: " + "; ".join(reasons)) if reasons else \
            "repair agent dispatched (bounded: one attempt per commit, opens a PR, never merges)"
    if not dry_run:
        ensure_labels(repo, {INCIDENT_LABEL: "b60205", "retry-requested": "fbca04", "retry-passed": "0e8a16",
                             "repair-dispatched": "5319e7", **{f"ci:{c}": "c5def5" for c in CATEGORIES}})

    correlated = run_ids_in(incident.get("body") or "") if incident else []
    body = render_incident(run, attempt, jobs, logs, result, action, server, repo, rca, group, correlated)
    title = f"[CI incident] {run['name']} run {run_id}: {result.category}"
    if incident:
        write(f"repos/{repo}/issues/{incident['number']}", "PATCH", {"title": title, "body": body})
        for old in incident.get("labels", []):  # a re-classification replaces the category label
            if old["name"].startswith("ci:") and old["name"] != f"ci:{result.category}" and not dry_run:
                gh(f"repos/{repo}/issues/{incident['number']}/labels/{urllib.parse.quote(old['name'])}",
                   "-X", "DELETE", check=False)
        note = (f"Processed again (attempt {attempt}, conclusion **{run['conclusion']}**)" if how == "same run" else
                f"Recurrence: run {run['html_url']} failed with the same fingerprint on the same branch")
        write(f"repos/{repo}/issues/{incident['number']}/comments", "POST", {"body":
              f"{note}; the incident was updated in place instead of opening a duplicate. Action: {action}"})
        number = incident["number"]
        dedup = f"updated existing incident ({how})"
    else:
        number = write(f"repos/{repo}/issues", "POST",
                       {"title": title, "body": body, "labels": [INCIDENT_LABEL]})["number"]
        dedup = "created new incident"
        index.insert(0, {"number": number, "state": "open", "body": body, "labels": []})
    write(f"repos/{repo}/issues/{number}/labels", "POST", {"labels": extra_labels})

    if (run.get("head_branch") or "").startswith("repair/claude-") and not dry_run:
        summary.write(f"- Repair PR outcome: {reconcile_repair_pull_request(repo, run, action)}\n")
    if action.startswith("repair agent dispatched") and not dry_run:
        gh(f"repos/{repo}/actions/workflows/{os.environ['REPAIR_WORKFLOW']}/dispatches", "-X", "POST", data={
            "ref": os.environ.get("REPAIR_REF") or "main",
            "inputs": {"incident": str(number), "failed_run_id": str(run_id),
                       "head_sha": run["head_sha"], "head_branch": run.get("head_branch") or "",
                       "failure_fingerprint": fingerprint,
                       "failed_tests_json": json.dumps(result.failing_tests[:30])}})
        gh(f"repos/{repo}/issues/{number}/labels", "-X", "POST", data={"labels": ["repair-dispatched"]})

    report.update(action=action, incident=number, dedup=dedup, group=group)
    if dry_run:
        report["planned_writes"] = write.planned
        report["incident_body"] = body
    summary.write(f"- Classification: **{result.category}** ({result.confidence}), severity {rca['severity']}\n"
                  f"- Action: {action}\n- Incident: {server}/{repo}/issues/{number} ({dedup})\n")
    return report


# --------------------------------------------------------------------------
# Coverage reconciliation: catch failed runs that never produced an incident
# --------------------------------------------------------------------------

def _ts(value: str) -> dt.datetime | None:
    try:
        return dt.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def select_missed(runs: list[dict], known_run_ids: set[int], repo: str, now: dt.datetime,
                  min_age_minutes: int = 30, limit: int = 3) -> tuple[list[dict], list[dict]]:
    """Failed runs older than ``min_age_minutes`` with no incident, oldest first (pure).

    Returns (missed_to_process, responder_self_failures). Forks, the responder's
    own runs and non-incident conclusions are never processed here.
    """
    missed, self_failures, seen = [], [], set()
    for r in sorted(runs, key=lambda x: x.get("created_at") or ""):
        rid = int(r.get("id") or 0)
        if rid in seen or r.get("conclusion") not in INCIDENT_CONCLUSIONS:
            continue
        seen.add(rid)
        finished = _ts(r.get("updated_at") or "")
        if finished is None or now - finished < dt.timedelta(minutes=min_age_minutes):
            continue
        if workflow_path(r) == SELF_WORKFLOW_PATH:
            self_failures.append(r)
            continue
        if (r.get("repository") or {}).get("full_name") != repo or is_fork(r, repo) or rid in known_run_ids:
            continue
        missed.append(r)
    return missed[:limit], self_failures


def reconcile(repo: str, server: str, *, now: dt.datetime | None = None, lookback_hours: int = 3,
              limit: int = 3, dry_run: bool = False, default_branch: str = "main", summary=None) -> dict:
    summary = summary or open(os.devnull, "w")
    now = now or dt.datetime.now(dt.timezone.utc)
    since = (now - dt.timedelta(hours=lookback_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    runs: list[dict] = []
    truncated = False
    for status in INCIDENT_CONCLUSIONS:
        for page in (1, 2):
            data = gh(f"repos/{repo}/actions/runs?status={status}&per_page=100&page={page}"
                      f"&created={urllib.parse.quote('>=' + since)}", check=False)
            batch = (data or {}).get("workflow_runs") or []
            runs += batch
            if len(batch) < 100:
                break
            truncated = truncated or page == 2
    index = incident_index(repo)
    known = {rid for it in index for rid in run_ids_in(it.get("body") or "")}
    missed, self_failures = select_missed(runs, known, repo, now, limit=limit)
    processed = []
    for r in missed:
        try:
            processed.append(process_run(repo, server, int(r["id"]), allow_retry=False, dry_run=dry_run,
                                         default_branch=default_branch, summary=summary, index=index))
        except Exception as exc:  # one bad run must not hide the rest
            processed.append({"run_id": r.get("id"), "error": str(exc)[:300]})
    report = {"window_start": since, "failed_runs_seen": len({r.get("id") for r in runs}),
              "missed_processed": [p.get("run_id") for p in processed],
              "responder_self_failures": [r.get("html_url") for r in self_failures],
              "listing_truncated": truncated, "dry_run": dry_run}
    summary.write("\n## Coverage reconciliation\n"
                  f"- Window: since {since}; failed runs seen: {report['failed_runs_seen']}\n"
                  f"- Runs with no incident, processed now: {report['missed_processed'] or 'none'}\n"
                  f"- Responder self-failures (recorded, never re-triaged): "
                  f"{report['responder_self_failures'] or 'none'}\n")
    if truncated:
        summary.write("- Warning: the failed-run listing was truncated; older misses may remain.\n")
    return report


def self_health(repo: str, server: str, run_id: str) -> int:
    """Record a failure of the responder itself on one open issue (no triage, no loop)."""
    url = f"{server}/{repo}/actions/runs/{run_id}"
    items = gh(f"repos/{repo}/issues?labels={HEALTH_LABEL}&state=open&per_page=20", check=False) or []
    ensure_labels(repo, {HEALTH_LABEL: "d93f0b"})
    existing = next((i for i in items if HEALTH_MARKER in (i.get("body") or "")), None)
    if existing:
        gh(f"repos/{repo}/issues/{existing['number']}/comments", "-X", "POST",
           data={"body": f"The failure responder failed again: {url}"})
        return 0
    gh(f"repos/{repo}/issues", "-X", "POST", data={
        "title": "[CI responder] the failure responder itself failed",
        "labels": [HEALTH_LABEL],
        "body": f"{HEALTH_MARKER}\nThe failure responder run {url} failed. The responder never triages "
                "its own runs (that would loop), so this issue is the record. Later failures are added "
                "as comments. Read the run log, fix the cause, then close this issue."})
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    repo = os.environ["GITHUB_REPOSITORY"]
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    if argv[:1] == ["self-health"]:
        return self_health(repo, server, os.environ["SELF_RUN_ID"])
    dry_run = os.environ.get("DRY_RUN", "false") == "true"
    default_branch = os.environ.get("DEFAULT_BRANCH") or "main"
    summary = open(os.environ.get("GITHUB_STEP_SUMMARY", os.devnull), "a", encoding="utf-8")
    out: dict = {}
    target = os.environ.get("TARGET_RUN_ID", "")
    if target and target != "0":
        if not re.fullmatch(r"[0-9]{1,20}", target):
            raise SystemExit("TARGET_RUN_ID must be digits")
        attempt_env = os.environ.get("EVENT_RUN_ATTEMPT", "")
        if attempt_env and not re.fullmatch(r"[0-9]{1,4}", attempt_env):
            raise SystemExit("EVENT_RUN_ATTEMPT must be digits")
        out["run"] = process_run(repo, server, int(target), event_attempt=int(attempt_env) if attempt_env else None,
                                 allow_retry=os.environ.get("ALLOW_RETRY", "true") == "true",
                                 dry_run=dry_run, default_branch=default_branch, summary=summary)
    if os.environ.get("RECONCILE", "true") == "true":
        out["reconcile"] = reconcile(repo, server, dry_run=dry_run, default_branch=default_branch,
                                     summary=summary)
    print(json.dumps(out, indent=2 if dry_run else None, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
