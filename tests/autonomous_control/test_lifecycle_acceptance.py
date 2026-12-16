"""Lifecycle acceptance simulations: AI-06, CL-08, RP-09 (and the replay side of AI-07).

Reuses the deterministic cloud simulation (Mac offline, sockets refused) from
``test_cloud_lifecycle_simulation``. AI-07 (resume from checkpoint), RP-10
(rollback) and RP-11 (bounded retries) are covered by existing tests named in
``docs/AUTONOMY_WIRING_AND_ACCEPTANCE.md``.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_cloud_lifecycle_simulation as sim  # noqa: E402
from test_cloud_lifecycle_simulation import mac_offline  # noqa: E402,F401  (autouse: Mac and network off)

from autonomous_control import artifact_binding  # noqa: E402
from autonomous_control import cloud_lifecycle as life  # noqa: E402
from autonomous_control import cloud_supervisor as queue  # noqa: E402
from autonomous_control import notification_outbox as outbox_mod  # noqa: E402

BACKENDS = [("claude", sim.claude_unavailable), ("ollama", sim.fake_ollama)]
T0 = sim.T0


def fresh_task():
    state = queue.initial_state({"schema_version": 1, "queue_id": "sim", "tasks": []})
    return state, sim.enqueue_from_issue(state, sim.intake_issue())["task_id"]


class GitHubPRs:
    """Stand-in for the PR list: what exists on GitHub survives a worker crash."""

    def __init__(self, crash_after_publish=False):
        self.prs, self.crash = [], crash_after_publish

    def publish(self, task, patch):
        pr = sim.Publisher()(task, patch)
        self.prs.append(pr)
        if self.crash:
            self.crash = False
            raise life.WorkerInterrupted("runner lost right after the draft PR was opened")
        return pr

    def find(self, task):
        return next((p for p in self.prs if p["branch"] == task["branch"]), None)


def run(state, run_id, now, github, *, worker=None, find=True, publisher=None):
    return life.run_engineering_once(
        state, run_id, now=now, worker=worker or sim.FakeWorker({}), run_check=sim.Checks(),
        review_backends=BACKENDS, publish_draft_pr=publisher or github.publish, outbox=outbox_mod.new_outbox(),
        lease_seconds=1800, find_existing_pr=github.find if find else None)


# ---------------------------------------------------------------- AI-06 / AI-07
def test_ai06_replay_after_a_crash_reuses_the_pr_instead_of_opening_a_second(tmp_path):
    state, task_id = fresh_task()
    github, store = GitHubPRs(crash_after_publish=True), {}
    with pytest.raises(life.WorkerInterrupted):
        run(state, "6001", T0, github, worker=sim.FakeWorker(store))
    path = tmp_path / "queue.json"
    queue.save(path, state)
    restarted = queue.load(path)
    worker = sim.FakeWorker(store)
    result = run(restarted, "6002", T0 + 1801, github, worker=worker)       # after the lease expires
    assert result["status"] == "awaiting_ci" and result["pr"]["number"] == 31
    assert len(github.prs) == 1                                             # one PR, one branch
    assert worker.implement_calls == 0                                      # resumed from the checkpoint
    task = queue._find(restarted, task_id)
    assert task["pr_number"] == 31 and task["attempts"] == 2
    assert queue.verify_execution_ledger(restarted) == []


def test_ai06_a_foreign_change_on_the_task_branch_blocks_instead_of_overwriting():
    state, task_id = fresh_task()
    github = GitHubPRs()
    github.prs.append({"number": 9, "url": "https://github.com/x/y/pull/9", "draft": True, "head_sha": "9" * 40,
                       "branch": queue._find(state, task_id)["branch"], "patch_sha256": "f" * 64})
    result = run(state, "6101", T0, github)
    assert result == {"status": "blocked", "task_id": task_id, "reason": "branch_collision"}
    assert len(github.prs) == 1 and queue._find(state, task_id)["pr_number"] is None


# ---------------------------------------------------------------- CL-08
def test_cl08_binding_ties_artifacts_to_task_base_and_commit():
    base, head = "1" * 40, "2" * 40
    binding = artifact_binding.bind("ENG-1", base, head, {"change.patch": b"diff", "regression_tests.log": b"ok"})
    assert artifact_binding.verify(binding, task_id="ENG-1", base_sha=base, commit_sha=head,
                                   artifacts={"change.patch": b"diff"}) == []
    checks = {
        "stale": dict(task_id="ENG-1", base_sha=base, commit_sha="3" * 40),
        "other task": dict(task_id="ENG-2", base_sha=base, commit_sha=head),
        "other base": dict(task_id="ENG-1", base_sha="4" * 40, commit_sha=head),
        "a ref": dict(task_id="ENG-1", base_sha=base, commit_sha="main"),
    }
    for label, kwargs in checks.items():
        assert artifact_binding.verify(binding, **kwargs), label
    assert artifact_binding.verify(binding, task_id="ENG-1", base_sha=base, commit_sha=head,
                                   artifacts={"change.patch": b"other diff"})
    tampered = dict(binding, commit_sha="3" * 40)
    assert "tampered" in " ".join(artifact_binding.verify(tampered, task_id="ENG-1", base_sha=base,
                                                          commit_sha="3" * 40))
    with pytest.raises(artifact_binding.BindingError):
        artifact_binding.bind("ENG-1", "main", head, {"a": b"x"})


def test_cl08_published_task_records_a_binding_to_the_exact_pr_head():
    state, task_id = fresh_task()
    run(state, "8001", T0, GitHubPRs())
    task = queue._find(state, task_id)
    binding = task["evidence"]["binding"]
    assert binding["commit_sha"] == sim.HEAD_SHA and binding["base_sha"] == sim.BASE_SHA
    assert set(binding["artifacts"]) == {"change.patch", "diff_check.log", "static_checks.log",
                                         "regression_tests.log"}
    assert artifact_binding.verify(binding, task_id=task_id, base_sha=sim.BASE_SHA, commit_sha=sim.HEAD_SHA) == []


def test_cl08_evidence_bound_elsewhere_is_quarantined_and_never_announced_as_ready():
    state, task_id = fresh_task()
    run(state, "8101", T0, GitHubPRs())
    task = queue._find(state, task_id)
    # Evidence that was produced for another commit is swapped in (e.g. a stale artifact upload).
    task["evidence"]["binding"] = artifact_binding.bind(task_id, sim.BASE_SHA, "7" * 40, {"change.patch": b"x"})
    outbox = outbox_mod.new_outbox()
    readiness = life.settle_after_ci(state, task_id, pr=sim.pr_view(), runs=sim.ci_runs(),
                                     required_workflows=sim.REQUIRED_CI, outbox=outbox, now=T0 + 3600)
    assert readiness["ready"] is False and readiness["binding_refused"] is True
    assert queue._find(state, task_id)["status"] == "blocked"
    assert [i["kind"] for i in outbox["items"]] == ["human_intervention"]
    assert "quarantined" in outbox["items"][0]["payload"]["what"]


# ---------------------------------------------------------------- RP-09
@pytest.mark.parametrize("behaviour,expected", [
    ("raise", "PR publication failed: RuntimeError"),
    ("no_number", "no verifiable PR"),
    ("short_sha", "no verifiable PR"),
])
def test_rp09_a_failed_publication_is_never_reported_as_pr_ready(behaviour, expected):
    state, task_id = fresh_task()
    outbox = outbox_mod.new_outbox()

    def publisher(task, patch):
        if behaviour == "raise":
            raise RuntimeError("HTTP 502 from the pulls API")
        pr = sim.Publisher()(task, patch)
        if behaviour == "no_number":
            pr.pop("number")
        else:
            pr["head_sha"] = "2" * 12
        return pr

    for attempt, run_id in enumerate(("9001", "9002"), 1):
        result = life.run_engineering_once(
            state, run_id, now=T0 + attempt, worker=sim.FakeWorker({}), run_check=sim.Checks(),
            review_backends=BACKENDS, publish_draft_pr=publisher, outbox=outbox)
        assert expected in result["error"]
    task = queue._find(state, task_id)
    assert task["status"] == "failed" and task["pr_number"] is None and task["head_sha"] is None
    assert [i["kind"] for i in outbox["items"]] == ["terminal_failure"]    # never pr_ready
    assert "nothing was published" in outbox["items"][0]["payload"]["final_state"]


def test_rp09_a_non_draft_pr_is_blocked_not_announced():
    state, task_id = fresh_task()
    outbox = outbox_mod.new_outbox()

    def publisher(task, patch):
        return sim.Publisher()(task, patch) | {"draft": False}

    result = life.run_engineering_once(state, "9101", now=T0, worker=sim.FakeWorker({}), run_check=sim.Checks(),
                                       review_backends=BACKENDS, publish_draft_pr=publisher, outbox=outbox)
    assert result["reason"] == "not_draft"
    assert [i["kind"] for i in outbox["items"]] == ["human_intervention"]
