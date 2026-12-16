"""Pipeline steps and an offline end-to-end simulation of one synthetic task.

The simulation drives the same CLI subcommands the workflows call: intake -> durable
queue -> lease -> brief -> deterministic synthetic change in a sandbox repository ->
guard -> evidence manifest -> judge gate -> publish record -> merge readiness on the
exact head -> READY notification (dry run) -> a new commit voids the approval.
The LLM judge itself is replaced by a fixture verdict here; live runs use Claude.
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import cloud_supervisor as q  # noqa: E402
from autonomous_control import engineering_pipeline as ep  # noqa: E402
from autonomous_control import notifications as n  # noqa: E402

REPO = "Gagan71-71/Project"


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def sandbox(tmp_path, name="repo"):
    repo = tmp_path / name
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    git(repo, "config", "user.email", "t@example.invalid"); git(repo, "config", "user.name", "t")
    (repo / "docs").mkdir(); (repo / "docs" / "index.md").write_text("# Docs\n")
    (repo / "tests").mkdir(); (repo / "tests" / "test_x.py").write_text("def test_x():\n    assert 1 == 1\n")
    git(repo, "add", "."); git(repo, "commit", "-q", "-m", "base")
    return repo


def cli(*args):
    return ep.main([str(a) for a in args])


def sup(*args):
    out = subprocess.run([sys.executable, "-m", "autonomous_control.cloud_supervisor", *map(str, args)],
                         cwd=ROOT, capture_output=True, text=True, check=True)
    return json.loads(out.stdout) if out.stdout.strip() not in ("true", "false") else out.stdout.strip()


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def synthetic_issue(number=11, sid="chatgpt-e2e-0001"):
    payload = {"schema": "project.prompt-submission/v1", "submission_id": sid, "submitted_at": now(),
               "source": "chatgpt-action", "title": "Synthetic end-to-end check",
               "prompt": "Append one line to the synthetic log.", "mode": "synthetic_e2e",
               "acceptance_criteria": ["The synthetic log gains exactly one line for this task."]}
    return {"number": number, "title": "[project-task] Synthetic end-to-end check", "created_at": now(),
            "body": "```project-submission\n" + json.dumps(payload) + "\n```", "author_association": "OWNER",
            "html_url": f"https://github.com/{REPO}/issues/{number}", "user": {"login": "gagan", "type": "User"}}


def fixture_judge(task, meta, manifest, *, verdict="ready_for_merge", claim_ok=True):
    return {"schema_version": 1, "task_id": task["id"], "base_sha": task["base_sha"],
            "patch_sha256": meta["patch_sha256"], "verdict": verdict, "confidence": "high",
            "criteria": [{"criterion": c, "satisfied": claim_ok,
                          "evidence_refs": ["E-patch_guard", "E-regression_tests"]}
                         for c in task["acceptance_criteria"]],
            "findings": [], "rejected_claims": [], "reasons": "The synthetic line was added and all gates passed.",
            "reviewed_files": meta["changed_files"], "security_review": "Documentation only; no secrets.",
            "unrelated_impact": False}


def prepare(tmp_path):
    state = tmp_path / "queue.json"
    q.save(state, q.initial_state({"schema_version": 1, "queue_id": "t", "tasks": []}))
    event = tmp_path / "event.json"; event.write_text(json.dumps({"issue": synthetic_issue()}))
    assert cli("intake", "--event-file", event, "--state", state, "--repository", REPO,
               "--allowed-logins", "gagan", "--output", tmp_path / "d.json", "--state-dry-run") == 0
    decision = json.loads((tmp_path / "d.json").read_text())
    assert decision["accepted"], decision
    return state, decision["task_id"]


def implement(tmp_path, state, task_id, run_id="100", regression="passed"):
    claimed = sup("claim", "--state", state, "--run-id", run_id, "--kinds", "engineering_prompt")
    assert claimed["id"] == task_id
    repo = sandbox(tmp_path, f"repo-{run_id}")
    base = git(repo, "rev-parse", "HEAD")
    (tmp_path / "upd.json").write_text(json.dumps({"phase": "implementing", "base_sha": base}))
    sup("update", "--state", state, "--run-id", run_id, "--task-id", task_id, "--json-file", tmp_path / "upd.json")
    task_file = tmp_path / "task.json"
    task_file.write_text(json.dumps(sup("get", "--state", state, "--task-id", task_id)))
    work = tmp_path / f"work-{run_id}"
    assert cli("bundle", "--task-json", task_file, "--out-dir", work) == 0
    assert "<<<BEGIN UNTRUSTED REQUEST>>>" in (work / "task.md").read_text()
    assert cli("synthetic", "--task-json", task_file, "--repo-dir", repo) == 0
    assert cli("guard", "--repo-dir", repo, "--out-dir", work) == 0
    meta = json.loads((work / "patch-metadata.json").read_text())
    assert meta["ok"] and meta["changed_files"] == [ep.SYNTHETIC_LOG]
    for name in ("static", "regression"):
        (work / f"{name}.log").write_text(f"{name} {regression}\n")
    assert cli("manifest", "--out-dir", work, "--gate", f"patch_guard=passed:{work}/patch-metadata.json",
               "--gate", f"diff_check=passed:{work}/diff-check.txt",
               "--gate", f"static_checks=passed:{work}/static.log",
               "--gate", f"regression_tests={regression}:{work}/regression.log") == 0
    return repo, base, work, task_file, meta


def test_end_to_end_synthetic_task_reaches_ready_for_merge_and_new_commit_voids_it(tmp_path):
    state, task_id = prepare(tmp_path)
    repo, base, work, task_file, meta = implement(tmp_path, state, task_id)
    task = json.loads(task_file.read_text())
    manifest = json.loads((work / "evidence-manifest.json").read_text())
    (work / "judge.json").write_text(json.dumps(fixture_judge(task, meta, manifest)))
    out = tmp_path / "gh-out.txt"
    assert cli("judge-gate", "--task-json", task_file, "--out-dir", work, "--github-output", out) == 0
    assert "verdict=ready_for_merge" in out.read_text() and "approved=true" in out.read_text()
    judge = json.loads((work / "judge-result.json").read_text())

    # publish: commit the exact patch on the task branch (what the publish job does)
    git(repo, "checkout", "-q", "-B", task["branch"]); git(repo, "commit", "-q", "-m", "task")
    head = git(repo, "rev-parse", "HEAD")
    (tmp_path / "pub.json").write_text(json.dumps({"pr_number": 99, "head_sha": head, "phase": "awaiting_ci",
                                                   "patch_sha256": meta["patch_sha256"], "judge": judge,
                                                   "evidence": {"change_summary": "1 file"}}))
    sup("update", "--state", state, "--run-id", "100", "--task-id", task_id, "--json-file", tmp_path / "pub.json")
    sup("finish", "--state", state, "--run-id", "100", "--task-id", task_id, "--outcome", "published")
    assert sup("get", "--state", state, "--task-id", task_id)["status"] == "awaiting_ci"
    assert sup("find-branch", "--state", state, "--branch", task["branch"])["id"] == task_id

    # required CI on the exact head -> READY
    task_file.write_text(json.dumps(sup("get", "--state", state, "--task-id", task_id)))
    pr = {"number": 99, "title": "Project task: Synthetic", "html_url": f"https://github.com/{REPO}/pull/99",
          "state": "open", "merged": False, "head": {"sha": head}}
    runs = {"workflow_runs": [{"name": w, "head_sha": head, "status": "completed", "conclusion": "success",
                               "created_at": "2026-12-16T03:00:00Z"} for w in ep.REQUIRED_WORKFLOWS]}
    (tmp_path / "pr.json").write_text(json.dumps(pr)); (tmp_path / "runs.json").write_text(json.dumps(runs))
    assert cli("readiness", "--task-json", task_file, "--pr-json", tmp_path / "pr.json",
               "--runs-json", tmp_path / "runs.json", "--output", tmp_path / "ready.json") == 0
    readiness = json.loads((tmp_path / "ready.json").read_text())
    assert readiness["ready"], readiness
    sup("readiness", "--state", state, "--task-id", task_id, "--ready", "true", "--head-sha", head, "--error", "green")
    task_file.write_text(json.dumps(sup("get", "--state", state, "--task-id", task_id)))
    assert cli("notify", "--outcome", "ready", "--task-json", task_file, "--pr-json", tmp_path / "pr.json",
               "--readiness-json", tmp_path / "ready.json", "--runs-json", tmp_path / "runs.json",
               "--output", tmp_path / "notify.json", "--dry-run") == 0
    note = json.loads((tmp_path / "notify.json").read_text())
    assert "READY FOR MERGE" in note["body"] and head in note["body"] and note["targets"] == [11, 99]
    assert "No merge or deployment occurred" in note["body"]
    final = sup("get", "--state", state, "--task-id", task_id)
    assert final["status"] == "succeeded" and final["disposition"] == "ready_for_merge"

    # someone pushes a new commit: the approval is void and the task is re-judged
    (repo / "docs" / "index.md").write_text("# Docs\nchanged\n")
    git(repo, "commit", "-qam", "new"); new_head = git(repo, "rev-parse", "HEAD")
    pr["head"]["sha"] = new_head; (tmp_path / "pr.json").write_text(json.dumps(pr))
    assert cli("readiness", "--task-json", task_file, "--pr-json", tmp_path / "pr.json",
               "--runs-json", tmp_path / "runs.json", "--output", tmp_path / "ready.json") == 0
    assert json.loads((tmp_path / "ready.json").read_text())["stale"] is True
    sup("reevaluate", "--state", state, "--task-id", task_id, "--head-sha", new_head, "--error", "new commit")
    after = sup("get", "--state", state, "--task-id", task_id)
    assert after["status"] == "queued" and after["phase"] == "reevaluate" and after["head_sha"] == new_head


def test_judge_that_claims_success_over_failed_tests_is_overruled(tmp_path):
    state, task_id = prepare(tmp_path)
    repo, base, work, task_file, meta = implement(tmp_path, state, task_id, regression="failed")
    task = json.loads(task_file.read_text())
    manifest = json.loads((work / "evidence-manifest.json").read_text())
    (work / "judge.json").write_text(json.dumps(fixture_judge(task, meta, manifest)))
    out = tmp_path / "o.txt"
    cli("judge-gate", "--task-json", task_file, "--out-dir", work, "--github-output", out)
    result = json.loads((work / "judge-result.json").read_text())
    assert result["approved"] is False and result["accepted_verdict"] == "insufficient_evidence"
    assert "approved=false" in out.read_text()


def test_missing_judge_output_is_insufficient_evidence(tmp_path):
    state, task_id = prepare(tmp_path)
    repo, base, work, task_file, meta = implement(tmp_path, state, task_id)
    cli("judge-gate", "--task-json", task_file, "--out-dir", work)
    result = json.loads((work / "judge-result.json").read_text())
    assert result["accepted_verdict"] == "insufficient_evidence" and result["judge_unavailable"] is True


def test_judge_bound_to_a_different_patch_is_rejected(tmp_path):
    state, task_id = prepare(tmp_path)
    repo, base, work, task_file, meta = implement(tmp_path, state, task_id)
    task = json.loads(task_file.read_text())
    stale = fixture_judge(task, {**meta, "patch_sha256": "0" * 64}, {})
    (work / "judge.json").write_text(json.dumps(stale))
    cli("judge-gate", "--task-json", task_file, "--out-dir", work)
    assert json.loads((work / "judge-result.json").read_text())["approved"] is False


def test_manifest_downgrades_a_pass_without_its_log(tmp_path):
    cli("manifest", "--out-dir", tmp_path, "--gate", f"regression_tests=passed:{tmp_path}/missing.log")
    assert json.loads((tmp_path / "evidence-manifest.json").read_text())["E-regression_tests"]["status"] == "failed"
    with pytest.raises(SystemExit):
        cli("manifest", "--out-dir", tmp_path, "--gate", "Bad Name=passed")


def test_guard_blocks_protected_paths_secrets_skips_and_deleted_tests(tmp_path):
    repo = sandbox(tmp_path)
    (repo / ".github").mkdir(); (repo / ".github" / "x.yml").write_text("on: push\n")
    (repo / "docs" / "key.md").write_text("token ghp_" + "a1B2" * 9 + "\n")
    (repo / "tests" / "test_x.py").write_text("import pytest\n@pytest.mark.skip\ndef test_x():\n    pass\n")
    result = ep.guard_patch(repo, tmp_path / "w")
    problems = " | ".join(result["problems"])
    assert not result["ok"]
    for part in ("protected path changed: .github/x.yml", "credential-like material", "skip/xfail",
                 "removes test assertions"):
        assert part in problems
    repo2 = sandbox(tmp_path, "r2"); (repo2 / "tests" / "test_x.py").unlink()
    assert "deletes test files" in " ".join(ep.guard_patch(repo2, tmp_path / "w2")["problems"])
    assert "changes no files" in " ".join(ep.guard_patch(sandbox(tmp_path, "r3"), tmp_path / "w3")["problems"])


def test_synthetic_executor_refuses_real_engineering_tasks(tmp_path):
    t = tmp_path / "t.json"; t.write_text(json.dumps({"submission": {"mode": "engineering"}}))
    with pytest.raises(SystemExit):
        cli("synthetic", "--task-json", t, "--repo-dir", tmp_path)


def test_claude_outcome_detects_a_refused_subscription_credential(tmp_path):
    refused = tmp_path / "refused.json"   # the shape seen in the Dec 15 OAuth smoke run
    refused.write_text(json.dumps([{"type": "system"}, {"type": "result", "is_error": True, "num_turns": 1,
                                                         "duration_ms": 370, "modelUsage": {}}]))
    assert ep.classify_claude_run(refused, "failure") == "credential_invalid"
    worked = tmp_path / "worked.json"
    worked.write_text(json.dumps([{"type": "result", "is_error": True, "num_turns": 30,
                                   "modelUsage": {"claude": {"outputTokens": 900}}}]))
    assert ep.classify_claude_run(worked, "failure") == "agent_error"
    assert ep.classify_claude_run(None, "success") == "ok"
    assert ep.classify_claude_run(tmp_path / "missing.json", "failure") == "agent_error"


def test_every_blocker_answers_the_six_questions():
    for kind in ep.BLOCKERS:
        b = ep.build_blocker(kind, error="e", attempted=["a"], evidence=["x"])
        assert all(b.get(k) not in (None, "") for k in ("what", "attempted", "error", "why_unsafe",
                                                         "minimum_action")) and "other_work_continues" in b


def test_recovery_finds_undelivered_final_notifications(tmp_path):
    s = q.initial_state({"schema_version": 1, "queue_id": "t", "tasks": []})
    for i, status in enumerate(["blocked", "failed", "succeeded", "awaiting_ci"]):
        t = q._base_task(f"ENG-00000000000{i}", q.ENGINEERING_KIND, "t", status, 2)
        t.update({"submission": {"issue_number": 5 + i}, "notification": {}, "head_sha": "a" * 40,
                  "last_error": "boom", "blocker": None, "evidence": {"run_url": f"https://run/{i}"}})
        s["tasks"].append(t)
    pending = ep.pending_notifications(s)
    assert [x["task"]["id"] for x in pending["intervention"]] == ["ENG-000000000000", "ENG-000000000001"]
    assert [x["task_id"] for x in pending["ready"]] == ["ENG-000000000002"]
    blocked = pending["intervention"][0]
    assert blocked["blocker"]["evidence"] == ["https://run/0"]  # rebuilt notices link the run
    q.record_notification(s, blocked["task"]["id"], key=blocked["key"], status="delivered")
    assert [x["task"]["id"] for x in ep.pending_notifications(s)["intervention"]] == ["ENG-000000000001"]
    state = tmp_path / "s.json"; q.save(state, s)
    assert cli("recover-notifications", "--state", state, "--output", tmp_path / "r.json", "--dry-run") == 0
    report = json.loads((tmp_path / "r.json").read_text())
    assert report["ready_tasks"] == ["ENG-000000000002"] and len(report["intervention"]) == 1


def test_ready_notice_retries_are_capped():
    s = q.initial_state({"schema_version": 1, "queue_id": "t", "tasks": []})
    t = q._base_task("ENG-000000000009", q.ENGINEERING_KIND, "t", "succeeded", 2)
    t.update({"submission": {"issue_number": 9}, "notification": {}, "head_sha": "c" * 40})
    s["tasks"].append(t)
    key = ep.pending_notifications(s)["ready"][0]["key"]
    for _ in range(ep.MAX_READY_ATTEMPTS):
        assert [x["task_id"] for x in ep.pending_notifications(s)["ready"]] == ["ENG-000000000009"]
        q.record_notification(s, "ENG-000000000009", key=key, status="failed")
    assert ep.pending_notifications(s)["ready"] == []


def test_ready_notification_refuses_a_head_that_was_not_judged(tmp_path):
    t = tmp_path / "t.json"; t.write_text(json.dumps({"id": "ENG-0", "head_sha": "a" * 40, "submission": {}}))
    r = tmp_path / "r.json"; r.write_text(json.dumps({"ready": True, "head_sha": "b" * 40}))
    p = tmp_path / "p.json"; p.write_text("{}")
    with pytest.raises(SystemExit, match="refusing READY"):
        cli("notify", "--outcome", "ready", "--task-json", t, "--pr-json", p, "--readiness-json", r,
            "--output", tmp_path / "o.json", "--dry-run")
