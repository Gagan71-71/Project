"""Repository-wide failure intake: orchestration tests against an in-memory GitHub.

These are MOCKED tests. GitHub is replaced by ``FakeGitHub`` below; nothing here
talks to the network. Live acceptance on real workflow runs is recorded separately
in docs/ci/REPO_WIDE_FAILURE_INTAKE.md.

Run with:  python -m pytest -q .github/ci
"""
import datetime as dt
import importlib.util
import json
import pathlib
import re
import sys

import pytest

_path = pathlib.Path(__file__).with_name("failure_debugger.py")
if "failure_debugger" in sys.modules:
    fd = sys.modules["failure_debugger"]
else:
    _spec = importlib.util.spec_from_file_location("failure_debugger", _path)
    fd = importlib.util.module_from_spec(_spec)
    sys.modules["failure_debugger"] = fd
    _spec.loader.exec_module(fd)

REPO = "Gagan71-71/Project"
QA = ".github/workflows/causal-engine-autonomous-qa.yml"
RESEARCH = ".github/workflows/ast-rag-real-regression.yml"
SECURITY = ".github/workflows/security-platform-ci.yml"
BRAND_NEW = ".github/workflows/brand-new-workflow-nobody-listed.yml"
SELF = ".github/workflows/causal-engine-failure-responder.yml"

PYTEST_FAIL = """
____________ test_rank ____________
tests/test_ranker.py:42: in test_rank
src/sycophancy_search/ranker.py:120: AssertionError
E       AssertionError: assert False is True
FAILED tests/test_ranker.py::test_rank - AssertionError: assert False is True
"""
TRANSIENT = "curl: (6) Could not resolve host: files.pythonhosted.org\n##[error]Process completed with exit code 6."


class FakeGitHub:
    """Just enough of the REST API for the responder. Records every write."""

    def __init__(self):
        self.runs, self.jobs, self.logs, self.annotations = {}, {}, {}, {}
        self.workflow_names, self.issues, self.writes = {}, [], []
        self.history = {}  # workflow_id -> list of runs (for "later run passed")

    def add_run(self, rid, path, *, conclusion="failure", attempt=1, branch="feature/x", fork=False,
                event="push", log=PYTEST_FAIL, job_conclusion="failure", annotations=(), created="2026-12-15T10:00:00Z",
                updated="2026-12-15T10:05:00Z", step="Run tests", wid=None):
        wid = wid or abs(hash(path)) % 10_000_000
        self.workflow_names[wid] = pathlib.Path(path).stem.replace("-", " ").title()
        self.runs[rid] = {
            "id": rid, "name": self.workflow_names[wid], "path": path, "workflow_id": wid, "status": "completed",
            "conclusion": conclusion, "run_attempt": attempt, "head_branch": branch, "event": event,
            "head_sha": "c" * 40, "html_url": f"https://github.com/{REPO}/actions/runs/{rid}",
            "created_at": created, "updated_at": updated,
            "repository": {"full_name": REPO},
            "head_repository": {"full_name": "attacker/Project" if fork else REPO},
        }
        jid = rid * 10
        self.jobs[rid] = [{"id": jid, "name": "build", "conclusion": job_conclusion, "runner_name": "GitHub Actions 1",
                           "html_url": f"https://github.com/{REPO}/actions/runs/{rid}/job/{jid}",
                           "steps": [{"name": "Set up job", "conclusion": "success"},
                                     {"name": step, "conclusion": job_conclusion}]}]
        self.annotations[jid] = [{"annotation_level": "failure", "message": m} for m in annotations]
        self.logs[jid] = log
        self.history.setdefault(wid, []).append(self.runs[rid])
        return self.runs[rid]

    def __call__(self, path, *args, data=None, raw=False, check=True):
        method = args[args.index("-X") + 1] if "-X" in args else "GET"
        if method != "GET":
            self.writes.append((method, path, data))
            return self._write(method, path, data)
        return self._read(path)

    def _read(self, path):
        m = re.fullmatch(rf"repos/{REPO}/actions/runs/(\d+)", path)
        if m:
            return json.loads(json.dumps(self.runs[int(m.group(1))]))
        m = re.fullmatch(rf"repos/{REPO}/actions/runs/(\d+)/attempts/\d+/jobs\?per_page=100", path)
        if m:
            return {"jobs": json.loads(json.dumps(self.jobs[int(m.group(1))]))}
        m = re.fullmatch(rf"repos/{REPO}/actions/workflows/(\d+)", path)
        if m:
            return {"name": self.workflow_names[int(m.group(1))]}
        m = re.match(rf"repos/{REPO}/actions/workflows/(\d+)/runs\?", path)
        if m:
            return {"workflow_runs": self.history.get(int(m.group(1)), [])}
        if re.match(rf"repos/{REPO}/actions/workflows/causal-engine-repair-agent.yml/runs", path):
            return {"workflow_runs": []}
        m = re.fullmatch(rf"repos/{REPO}/check-runs/(\d+)/annotations\?per_page=50", path)
        if m:
            return self.annotations.get(int(m.group(1)), [])
        m = re.match(rf"repos/{REPO}/actions/runs\?status=(\w+)&per_page=100&page=(\d+)", path)
        if m:
            hits = [r for r in self.runs.values() if r["conclusion"] == m.group(1)]
            return {"workflow_runs": hits if m.group(2) == "1" else []}
        if re.match(rf"repos/{REPO}/issues\?labels=", path):
            label = re.search(r"labels=([\w-]+)", path).group(1)
            items = [i for i in self.issues if label in i["label_names"]]
            if "state=open" in path:
                items = [i for i in items if i["state"] == "open"]
            return [] if re.search(r"[?&]page=([2-9]|\d\d)", path) else json.loads(json.dumps(items))
        if re.match(rf"repos/{REPO}/labels/", path):
            return {}
        raise AssertionError(f"unexpected read {path}")

    def _write(self, method, path, data):
        if method == "POST" and path == f"repos/{REPO}/issues":
            n = len(self.issues) + 1
            self.issues.append({"number": n, "state": "open", "title": data["title"], "body": data["body"],
                                "label_names": list(data.get("labels") or []), "labels": [], "comments": []})
            return {"number": n}
        m = re.fullmatch(rf"repos/{REPO}/issues/(\d+)", path)
        if m and method == "PATCH":
            issue = self.issues[int(m.group(1)) - 1]
            issue.update({k: v for k, v in data.items() if k in ("title", "body", "state")})
            return issue
        m = re.fullmatch(rf"repos/{REPO}/issues/(\d+)/comments", path)
        if m:
            self.issues[int(m.group(1)) - 1]["comments"].append(data["body"])
            return {}
        m = re.fullmatch(rf"repos/{REPO}/issues/(\d+)/labels", path)
        if m:
            self.issues[int(m.group(1)) - 1]["label_names"] += data["labels"]
            return {}
        return {}

    def issue_writes(self):
        return [w for w in self.writes if "/issues" in w[1] and "/labels" not in w[1].split("/issues")[0]]


@pytest.fixture
def gh(monkeypatch):
    fake = FakeGitHub()
    monkeypatch.setattr(fd, "gh", fake)
    monkeypatch.setattr(fd, "download_log", lambda repo, job_id: fake.logs.get(job_id, ""))
    monkeypatch.setattr(fd, "ensure_labels", lambda *a, **k: None)
    monkeypatch.setenv("REPAIR_WORKFLOW", "causal-engine-repair-agent.yml")
    monkeypatch.delenv("ENABLE_CLAUDE_REPAIR", raising=False)
    return fake


def process(rid, **kw):
    return fd.process_run(REPO, "https://github.com", rid, **kw)


# --- coverage: every kind of workflow reaches triage ------------------------------

@pytest.mark.parametrize("path", [QA, RESEARCH, SECURITY, BRAND_NEW])
def test_failure_in_any_workflow_creates_one_incident(gh, path):
    gh.add_run(101, path)
    report = process(101)
    assert report["decision"] == "triage"
    assert report["dedup"] == "created new incident"
    assert len(gh.issues) == 1
    assert fd.marker(101) in gh.issues[0]["body"]
    assert f"`{path}`" in gh.issues[0]["body"]


def test_new_workflow_is_not_named_anywhere_in_the_debugger():
    source = _path.read_text(encoding="utf-8")
    assert "brand-new-workflow" not in source
    assert "qa-coverage-probe" not in source


# --- timeouts --------------------------------------------------------------------

def test_timed_out_conclusion_is_an_incident_never_repaired(gh, monkeypatch):
    monkeypatch.setenv("ENABLE_CLAUDE_REPAIR", "true")
    gh.add_run(102, QA, conclusion="timed_out")
    report = process(102)
    assert report["decision"] == "triage" and len(gh.issues) == 1
    assert not any("dispatches" in w[1] for w in gh.writes)


def test_job_time_limit_reported_as_cancelled_becomes_timeout_incident(gh):
    gh.add_run(103, RESEARCH, conclusion="cancelled", job_conclusion="cancelled", log="",
               annotations=("The job has exceeded the maximum execution time of 1m0s", "The operation was canceled."))
    report = process(103)
    assert report["decision"] == "triage"
    assert report["category"] == "timeout"
    assert "GitHub reported cancelled" in gh.issues[0]["body"]
    assert not any("rerun" in w[1] for w in gh.writes)  # timeouts are never retried


def test_concurrency_cancellation_is_not_an_incident(gh):
    gh.add_run(104, QA, conclusion="cancelled", job_conclusion="cancelled", log="",
               annotations=("Canceling since a higher priority waiting request exists",))
    report = process(104)
    assert report["decision"] == "skip"
    assert gh.writes == []


# --- duplicates, re-runs, simultaneous failures -----------------------------------

def test_duplicate_delivery_updates_instead_of_duplicating(gh):
    gh.add_run(105, SECURITY)
    process(105)
    second = process(105)
    assert len(gh.issues) == 1
    assert second["dedup"] == "updated existing incident (same run)"


def test_rerun_attempt_is_correlated_with_original_incident(gh):
    gh.add_run(106, SECURITY)
    process(106)
    gh.runs[106]["run_attempt"] = 2
    report = process(106, event_attempt=2)
    assert len(gh.issues) == 1
    assert report["attempt"] == 2
    assert "Processed again (attempt 2" in gh.issues[0]["comments"][-1]


def test_passing_rerun_is_recorded_and_never_repairs(gh):
    gh.add_run(107, SECURITY)
    process(107)
    gh.runs[107].update(conclusion="success", run_attempt=2)
    report = process(107, event_attempt=2)
    assert report["decision"] == "record_success"
    assert "passed" in gh.issues[0]["comments"][-1]
    assert not any("dispatches" in w[1] or "rerun" in w[1] for w in gh.writes)


def test_event_attempt_beyond_recorded_attempts_is_refused(gh):
    gh.add_run(108, QA)
    with pytest.raises(RuntimeError, match="outside"):
        process(108, event_attempt=3)


def test_simultaneous_failures_in_different_workflows_get_separate_incidents(gh):
    gh.add_run(109, QA)
    gh.add_run(110, RESEARCH)
    process(109)
    process(110)
    assert len(gh.issues) == 2


def test_recurrence_of_same_failure_correlates_into_one_open_incident(gh):
    gh.add_run(111, RESEARCH, created="2026-12-15T10:00:00Z")
    gh.add_run(112, RESEARCH, created="2026-12-15T11:00:00Z")
    process(111)
    report = process(112)
    assert len(gh.issues) == 1
    assert report["dedup"] == "updated existing incident (same failure group)"
    body = gh.issues[0]["body"]
    assert fd.marker(111) in body and fd.marker(112) in body
    assert "Correlated runs" in body


def test_closed_incident_is_not_reopened_by_a_new_recurrence(gh):
    gh.add_run(113, RESEARCH)
    process(113)
    gh.issues[0]["state"] = "closed"
    gh.add_run(114, RESEARCH)
    process(114)
    assert len(gh.issues) == 2


def test_same_failure_on_another_branch_is_a_separate_incident(gh):
    gh.add_run(115, RESEARCH, branch="feature/a")
    gh.add_run(116, RESEARCH, branch="feature/b")
    process(115)
    process(116)
    assert len(gh.issues) == 2


# --- success, loops, forks, other repositories ------------------------------------

def test_success_triggers_nothing(gh):
    gh.add_run(117, QA, conclusion="success")
    assert process(117)["decision"] == "skip"
    assert gh.writes == []


def test_responder_never_triages_its_own_failure(gh):
    gh.add_run(118, SELF)
    report = process(118)
    assert report["decision"] == "skip"
    assert "loop guard" in report["reason"]
    assert gh.writes == []


def test_fork_failure_is_analysed_without_issue_retry_or_repair(gh, monkeypatch):
    monkeypatch.setenv("ENABLE_CLAUDE_REPAIR", "true")
    gh.add_run(119, QA, fork=True, event="pull_request", log=TRANSIENT, step="Install dependencies")
    report = process(119)
    assert report["decision"] == "record_only"
    assert gh.writes == []
    assert report["category"]


def test_run_from_another_repository_is_rejected(gh):
    gh.add_run(120, QA)["repository"] = {"full_name": "someone/else"}
    assert process(120)["decision"] == "reject"
    assert gh.writes == []


# --- evidence reaches triage and RCA ----------------------------------------------

def test_incident_carries_job_evidence_and_a_complete_rca(gh):
    gh.add_run(121, QA)
    process(121)
    body = gh.issues[0]["body"]
    for heading in ("Primary hypothesis", "Mechanism", "Verification status", "Observed facts",
                    "Supporting evidence", "Contradictory evidence", "Missing evidence",
                    "Alternative hypotheses", "Verification plan", "Recommended action"):
        assert heading in body
    assert "tests/test_ranker.py::test_rank" in body
    assert "AssertionError" in body  # log excerpt reached the incident


def test_rca_states_missing_evidence_instead_of_inventing_it(gh):
    gh.add_run(122, BRAND_NEW, log="", step="Do the thing")
    report = process(122, dry_run=True)
    body = report["incident_body"]
    assert "No log text was available for job 'build'" in body
    assert report["category"] == "unclassified"
    assert "No known failure signature matched" in body


def test_rca_reports_a_later_passing_run_as_contradictory_evidence(gh):
    gh.add_run(123, RESEARCH, created="2026-12-15T10:00:00Z")
    gh.add_run(124, RESEARCH, conclusion="success", created="2026-12-15T12:00:00Z")
    report = process(123, dry_run=True)
    assert report["later_run"] == "passed"
    assert "A later run (124)" in report["incident_body"]


def test_build_rca_has_every_required_field():
    run = {"id": 1, "name": "W", "path": BRAND_NEW, "html_url": "u", "head_sha": "c" * 40,
           "head_branch": "main", "event": "push", "conclusion": "failure"}
    jobs = [{"name": "build", "conclusion": "failure", "steps": [{"name": "Run tests", "conclusion": "failure"}]}]
    result = fd.classify_run(jobs, {"build": PYTEST_FAIL})
    rca = fd.build_rca(run, 1, jobs, {"build": PYTEST_FAIL}, result, {"status": "none"})
    for key in ("workflow", "run_id", "run_url", "head_sha", "classification", "severity", "observed_facts",
                "primary_hypothesis", "causal_mechanism", "confidence", "verification_status",
                "supporting_evidence", "contradictory_evidence", "missing_evidence",
                "alternative_hypotheses", "verification_plan", "recommended_actions", "failed_jobs"):
        assert key in rca
    assert rca["severity"] == "high"  # default branch
    assert rca["verification_status"].startswith("unverified")


# --- retry and repair stay bounded --------------------------------------------------

def test_transient_failure_of_read_only_ci_is_retried_once(gh):
    gh.add_run(125, SECURITY, log=TRANSIENT, step="Install dependencies")
    report = process(125)
    assert report["category"] == "infrastructure_transient"
    assert sum("rerun-failed-jobs" in w[1] for w in gh.writes) == 1


def test_transient_failure_of_a_workflow_with_side_effects_is_never_retried(gh):
    gh.add_run(126, BRAND_NEW, log=TRANSIENT, step="Install dependencies")
    report = process(126)
    assert report["category"] == "infrastructure_transient"
    assert "not on the retry-safe list" in report["action"]
    assert not any("rerun" in w[1] for w in gh.writes)


def test_second_attempt_is_never_retried(gh):
    gh.add_run(127, SECURITY, log=TRANSIENT, step="Install dependencies", attempt=2)
    report = process(127, event_attempt=2)
    assert "already used" in report["action"]
    assert not any("rerun" in w[1] for w in gh.writes)


def test_repair_is_blocked_outside_qa_even_with_every_gate_open(gh, monkeypatch):
    monkeypatch.setenv("ENABLE_CLAUDE_REPAIR", "true")
    gh.add_run(128, RESEARCH)
    report = process(128)
    assert "outside the repair allowlist" in report["action"]
    assert not any("dispatches" in w[1] for w in gh.writes)


def test_repair_is_blocked_for_qa_while_the_gate_is_off(gh):
    gh.add_run(129, QA)
    report = process(129)
    assert "ENABLE_CLAUDE_REPAIR" in report["action"]
    assert not any("dispatches" in w[1] for w in gh.writes)


def test_repair_dispatch_happens_only_when_every_gate_allows_it(gh, monkeypatch):
    monkeypatch.setenv("ENABLE_CLAUDE_REPAIR", "true")
    gh.add_run(130, QA)
    report = process(130)
    assert report["action"].startswith("repair agent dispatched")
    dispatches = [w for w in gh.writes if w[1].endswith("/dispatches")]
    assert len(dispatches) == 1 and "causal-engine-repair-agent.yml" in dispatches[0][1]


def test_nothing_merges_deploys_or_edits_code(gh, monkeypatch):
    monkeypatch.setenv("ENABLE_CLAUDE_REPAIR", "true")
    for i, path in enumerate([QA, RESEARCH, SECURITY, BRAND_NEW]):
        gh.add_run(140 + i, path)
        process(140 + i)
    forbidden = ("/merge", "/deployments", "/contents/", "/git/refs", "/pulls")
    assert not any(any(f in w[1] for f in forbidden) for w in gh.writes)
    source = _path.read_text(encoding="utf-8")
    assert "/merge" not in source and "deployments" not in source


def test_dry_run_writes_nothing(gh, monkeypatch):
    monkeypatch.setenv("ENABLE_CLAUDE_REPAIR", "true")
    gh.add_run(150, QA)
    gh.add_run(151, SECURITY, log=TRANSIENT, step="Install dependencies")
    process(150, dry_run=True)
    process(151, dry_run=True)
    assert gh.writes == []


# --- reconciliation ---------------------------------------------------------------

NOW = dt.datetime(2026, 12, 15, 12, 0, tzinfo=dt.timezone.utc)


def test_select_missed_skips_known_young_fork_and_self_runs():
    def run(i, **kw):
        base = {"id": i, "conclusion": "failure", "path": QA, "created_at": f"2026-12-15T10:{i:02d}:00Z",
                "updated_at": "2026-12-15T11:00:00Z", "repository": {"full_name": REPO},
                "head_repository": {"full_name": REPO}}
        base.update(kw)
        return base
    runs = [run(1), run(2), run(3, updated_at="2026-12-15T11:50:00Z"),
            run(4, head_repository={"full_name": "x/y"}), run(5, path=SELF), run(6, conclusion="cancelled"),
            run(7), run(8), run(9)]
    missed, self_failures = fd.select_missed(runs, {2}, REPO, NOW, limit=3)
    assert [r["id"] for r in missed] == [1, 7, 8]
    assert [r["id"] for r in self_failures] == [5]


def test_reconciliation_catches_a_missed_failure_once(gh):
    gh.add_run(160, BRAND_NEW, updated="2026-12-15T11:00:00Z")
    first = fd.reconcile(REPO, "https://github.com", now=NOW)
    second = fd.reconcile(REPO, "https://github.com", now=NOW)
    assert first["missed_processed"] == [160]
    assert second["missed_processed"] == []
    assert len(gh.issues) == 1
    assert not any("rerun" in w[1] for w in gh.writes)


def test_self_health_keeps_one_open_issue(gh):
    fd.self_health(REPO, "https://github.com", "999")
    gh.issues[0]["label_names"].append(fd.HEALTH_LABEL)
    fd.self_health(REPO, "https://github.com", "1000")
    assert len(gh.issues) == 1
    assert "1000" in gh.issues[0]["comments"][0]
