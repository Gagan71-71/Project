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
    "unclassified",
)
REPAIRABLE = {"product_code_defect", "test_defect"}
REPAIR_EVENTS = {"push", "pull_request", "schedule", "workflow_dispatch"}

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
             "dependency_environment", "infrastructure_transient", "unclassified"]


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


def render_incident(run: dict, attempt: int, jobs: list[dict], logs: dict[str, str],
                    result: Classification, action: str, server: str, repo: str) -> str:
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
    return "\n".join([
        marker(run["id"]),
        f"## CI incident: {_md(run['name'])} run {run['id']}",
        "",
        "| Field | Value |", "|---|---|",
        f"| Run | {run['html_url']} (attempt {attempt}) |",
        f"| Source commit | [`{sha}`]({server}/{repo}/commit/{sha}) |",
        f"| Branch | `{_md(run.get('head_branch') or '')}` |",
        f"| Event | `{run.get('event')}` |",
        f"| Conclusion | **{run.get('conclusion')}** |",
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
        "### Reproduce",
        "```bash",
        f"git fetch origin {sha} && git checkout {sha}",
        'python -m pip install -e ".[app,test,pdf,ocr,browser]" -r requirements.txt',
        f"DISABLE_EMBEDDINGS=1 python -m pytest -q {repro_ids}".rstrip(),
        "```",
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
    failed = [j for j in jobs if j.get("conclusion") in ("failure", "timed_out")]
    if any(j["name"] not in SUMMARY_JOBS for j in failed):
        failed = [j for j in failed if j["name"] not in SUMMARY_JOBS]
    logs: dict[str, str] = {}
    for j in failed:
        ann = gh(f"repos/{repo}/check-runs/{j['id']}/annotations?per_page=50", check=False) or []
        j["annotations"] = [a.get("message", "") for a in ann if a.get("annotation_level") in ("failure", "warning")]
        logs[j["name"]] = download_log(repo, j["id"]) if j.get("steps") else ""
    return failed, logs


def repair_block_reasons(repo: str, run: dict, incident: dict | None, cap: int,
                         fingerprint: str, failing_tests: list[str]) -> list[str]:
    reasons = []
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
    workflow_path = f"repos/{repo}/actions/workflows/{os.environ['REPAIR_WORKFLOW']}/runs?per_page=100"
    year_ago = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    all_runs = gh(workflow_path + f"&created={urllib.parse.quote('>=' + year_ago)}",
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
    daily_runs = gh(workflow_path + f"&created={urllib.parse.quote('>=' + day_ago)}",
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


def main() -> int:
    repo = os.environ["GITHUB_REPOSITORY"]
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    run_id = int(os.environ["TARGET_RUN_ID"])
    run = gh(f"repos/{repo}/actions/runs/{run_id}")
    run["name"] = (gh(f"repos/{repo}/actions/workflows/{run['workflow_id']}", check=False) or {}).get("name") or run["name"]
    attempt = int(run.get("run_attempt") or 1)
    summary = open(os.environ.get("GITHUB_STEP_SUMMARY", os.devnull), "a", encoding="utf-8")
    labels = {INCIDENT_LABEL: "b60205", "retry-requested": "fbca04", "retry-passed": "0e8a16",
              "repair-dispatched": "5319e7", **{f"ci:{c}": "c5def5" for c in CATEGORIES}}

    if run.get("conclusion") == "success":
        if (run.get("head_branch") or "").startswith("repair/claude-"):
            outcome = reconcile_repair_pull_request(repo, run, "QA passed")
            summary.write(f"Repair PR outcome: {outcome}\n")
        # A re-run attempt succeeded: record it, keep the incident open.
        incident = find_incident(repo, run_id)
        if incident and attempt > 1:
            gh(f"repos/{repo}/issues/{incident['number']}/comments", "-X", "POST", data={"body":
               f"Re-run attempt {attempt} of run {run['html_url']} **passed**. The original failure stays "
               "classified as transient and this incident stays open until a human confirms the cause; "
               "a passing retry is not treated as a fix."})
            gh(f"repos/{repo}/issues/{incident['number']}/labels", "-X", "POST", data={"labels": ["retry-passed"]})
            summary.write(f"Recorded passing re-run on incident #{incident['number']}\n")
        else:
            summary.write("Run succeeded and has no incident; nothing to do.\n")
        return 0
    if run.get("conclusion") not in ("failure", "timed_out"):
        summary.write(f"Run conclusion {run.get('conclusion')!r} is not a failure; nothing to do.\n")
        return 0

    jobs, logs = collect(repo, run_id, attempt)
    result = classify_run(jobs, logs)
    fingerprint = failure_fingerprint(result, logs)
    ensure_labels(repo, labels)
    incident = find_incident(repo, run_id)

    action = "recorded for human review; no automatic action for this class"
    extra_labels = [f"ci:{result.category}"]
    if result.category == "infrastructure_transient":
        if attempt == 1 and os.environ.get("ALLOW_RETRY", "true") == "true":
            gh(f"repos/{repo}/actions/runs/{run_id}/rerun-failed-jobs", "-X", "POST", data={})
            action = "re-ran failed jobs once (transient retry 1 of 1); a pass will NOT close this incident"
            extra_labels.append("retry-requested")
        else:
            action = f"no retry: the single transient retry was already used (attempt {attempt})"
    elif result.category in REPAIRABLE:
        reasons = repair_block_reasons(
            repo, run, incident, int(os.environ.get("REPAIR_DAILY_CAP", "3")),
            fingerprint, result.failing_tests
        )
        if reasons:
            action = "repair agent not dispatched: " + "; ".join(reasons)
        else:
            action = "repair agent dispatched (bounded: one attempt per commit, opens a PR, never merges)"

    body = render_incident(run, attempt, jobs, logs, result, action, server, repo)
    title = f"[CI incident] {run['name']} run {run_id}: {result.category}"
    if incident:
        gh(f"repos/{repo}/issues/{incident['number']}", "-X", "PATCH", data={"title": title, "body": body})
        for old in incident.get("labels", []):  # a re-classification replaces the category label
            if old["name"].startswith("ci:") and old["name"] != f"ci:{result.category}":
                gh(f"repos/{repo}/issues/{incident['number']}/labels/{urllib.parse.quote(old['name'])}",
                   "-X", "DELETE", check=False)
        gh(f"repos/{repo}/issues/{incident['number']}/comments", "-X", "POST", data={"body":
           f"Processed again (attempt {attempt}, conclusion **{run['conclusion']}**); the incident body was "
           f"updated in place instead of opening a duplicate. Action: {action}"})
        number = incident["number"]
        dedup = "updated existing incident (deduplicated by run ID)"
    else:
        number = gh(f"repos/{repo}/issues", "-X", "POST",
                    data={"title": title, "body": body, "labels": [INCIDENT_LABEL]})["number"]
        dedup = "created new incident"
    gh(f"repos/{repo}/issues/{number}/labels", "-X", "POST", data={"labels": extra_labels})

    if (run.get("head_branch") or "").startswith("repair/claude-"):
        outcome = reconcile_repair_pull_request(repo, run, action)
        summary.write(f"Repair PR outcome: {outcome}\n")

    if action.startswith("repair agent dispatched"):
        gh(f"repos/{repo}/actions/workflows/{os.environ['REPAIR_WORKFLOW']}/dispatches", "-X", "POST", data={
            "ref": os.environ.get("REPAIR_REF") or "main",
            "inputs": {"incident": str(number), "failed_run_id": str(run_id),
                       "head_sha": run["head_sha"], "head_branch": run.get("head_branch") or "",
                       "failure_fingerprint": fingerprint,
                       "failed_tests_json": json.dumps(result.failing_tests[:30])}})
        gh(f"repos/{repo}/issues/{number}/labels", "-X", "POST", data={"labels": ["repair-dispatched"]})

    summary.write(f"## Failure debugger\n- Run: {run['html_url']} (attempt {attempt})\n"
                  f"- Classification: **{result.category}** ({result.confidence})\n- Action: {action}\n"
                  f"- Incident: {server}/{repo}/issues/{number} ({dedup})\n")
    print(json.dumps({"incident": number, "dedup": dedup, "category": result.category, "action": action}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
