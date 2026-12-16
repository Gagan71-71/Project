"""One cloud worker pass over the durable queue for an ordinary engineering task.

    claim (lease) -> bundle -> implement -> guard -> deterministic checks
    -> review (Claude -> Ollama -> review_unavailable) -> draft PR -> awaiting CI
    -> merge readiness on the exact PR head -> notification outbox

Every completed step is checkpointed in the queue, so a worker that dies (runner
cancelled, VM lost) is resumed by the next claim after its lease expires instead
of starting over. Nothing here needs the Mac: the Ollama gateway is not called,
and a review backend that is unreachable simply moves the chain on (and, if no
reviewer is reachable, the task waits for a human rather than passing).

The worker, check runner, review backends and PR publisher are injected, so the
same code runs under the deterministic simulation test and, later, from a
workflow step. Nothing here merges, deploys or marks a PR ready.

Publication is idempotent and honest: an optional ``find_existing_pr`` lookup by
the task's deterministic branch reuses a PR that a crashed run already opened
(no second branch or PR on replay), a publisher error ends the attempt (never a
PR-ready notice), and the published result is bound to the task id, the exact
base SHA and the exact PR head SHA (``artifact_binding``). ``settle_after_ci``
refuses a binding that no longer matches the evaluated head.
"""
from __future__ import annotations

import hashlib
from typing import Any, Callable, Iterable

from . import cloud_supervisor as queue
from . import artifact_binding, judge_policy, notification_outbox, review_judge, task_spec

ENG = frozenset({queue.ENGINEERING_KIND})
RUN_ORDER = ("diff_check", "static_checks", "focused_tests", "regression_tests", "security_audit", "package_build")


class WorkerInterrupted(RuntimeError):
    """The worker process died mid-run (simulation of a cancelled runner)."""


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _targets(task: dict[str, Any]) -> list[int]:
    return [n for n in ((task.get("submission") or {}).get("issue_number"), task.get("pr_number"))
            if isinstance(n, int) and n > 0]


def _notify(outbox: dict[str, Any], kind: str, task: dict[str, Any], payload: dict[str, Any], anchor: str,
            now: int) -> None:
    targets = _targets(task)
    if targets:
        notification_outbox.enqueue(outbox, kind, task_id=task["id"], payload=payload, targets=targets,
                                    anchor=anchor, now=now)


def _end_attempt(state, task, run_id, outbox, now, error: str) -> dict[str, Any]:
    queue.finish_task(state, task["id"], run_id, success=False, error=error, now=now)
    task = queue._find(state, task["id"])
    if task["status"] == "failed":
        _notify(outbox, "terminal_failure", task, {
            "what": f"Engineering task {task['id']} failed after {task['attempts']} bounded attempt(s)",
            "error": error, "attempted": [h["event"] for h in task["history"][-12:]],
            "final_state": "failed; nothing was published"}, anchor=f"failed:{task['attempts']}", now=now)
    return {"status": task["status"], "task_id": task["id"], "error": error}


def _block(state, task, run_id, outbox, now, *, what: str, why: str, need: str, kind: str) -> dict[str, Any]:
    blocker = {"kind": kind, "what": what, "error": why, "minimum_action": need}
    queue.finish_task(state, task["id"], run_id, success=False, outcome="blocked", error=why, now=now,
                      blocker=blocker)
    _notify(outbox, "human_intervention", queue._find(state, task["id"]), {
        "what": what, "why": why, "exact_need": need, "can_continue": True,
        "after": "Re-run the engineering task; it resumes from its last checkpoint."}, anchor=kind, now=now)
    return {"status": "blocked", "task_id": task["id"], "reason": kind}


def run_engineering_once(state: dict[str, Any], run_id: str, *, now: int, worker: Any,
                         run_check: Callable[[str, dict[str, Any]], dict[str, Any]],
                         review_backends: Iterable[tuple[str, Any]],
                         publish_draft_pr: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]],
                         outbox: dict[str, Any], lease_seconds: int = queue.ENGINEERING_LEASE_SECONDS,
                         find_existing_pr: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None) -> dict:
    claimed = queue.claim_next(state, run_id, now=now, kinds=ENG, lease_seconds=lease_seconds)
    if not claimed:
        return {"status": "idle"}
    task = queue._find(state, claimed["id"])
    resume = queue.resume_point(task)
    done, digests = set(resume["completed"]), resume["digests"]

    def checkpoint(step: str, digest: str | None = None) -> None:
        if step not in done:
            queue.checkpoint(state, task["id"], run_id, step, digest=digest, now=now)
            done.add(step)

    if not task.get("base_sha"):
        base = worker.resolve_base_sha(task)                         # exact commit, never a branch name
        if not isinstance(base, str) or not judge_policy.SHA40.fullmatch(base):
            return _end_attempt(state, task, run_id, outbox, now, "base commit is not an exact 40-character SHA")
        queue.update_task(state, task["id"], run_id, {"base_sha": base}, now=now)
    if "bundle" not in done:
        checkpoint("bundle", _digest(worker.bundle(task).encode("utf-8")))
    if "implement" in done:
        patch = worker.load_patch(digests["implement"])            # resume: reuse the stored patch
    else:
        patch = worker.implement(task)
        checkpoint("implement", patch["patch_sha256"])
    if patch["patch_sha256"] != _digest(patch["diff"].encode("utf-8")):
        return _end_attempt(state, task, run_id, outbox, now, "patch digest does not match its diff")

    problems = judge_policy.guard_changed_files(patch["changed_files"]) + task_spec.check_changed_files(
        task, patch["changed_files"], patch_bytes=len(patch["diff"].encode("utf-8")))
    guard = {"ok": not problems, "problems": problems}
    if any("protected path" in p for p in problems):
        return _block(state, task, run_id, outbox, now, kind="protected_paths",
                      what="The change needs files the autonomous agent may not modify.",
                      why="; ".join(problems)[:1000], need="Make this change yourself or narrow the request.")
    if problems:
        return _end_attempt(state, task, run_id, outbox, now, "patch guard: " + "; ".join(problems)[:500])
    checkpoint("guard")

    manifest: dict[str, dict[str, Any]] = {"E-patch_guard": {"status": "passed"}}
    logs: dict[str, bytes] = {}
    for name in RUN_ORDER:
        if name not in task.get("required_checks", task_spec.MANDATORY_CHECKS):
            continue
        if name in done:                                            # resume: completed before the interruption
            log = worker.load_log(digests[name])
        else:
            result = run_check(name, patch)
            log = result["log"]
            if result["status"] != "passed":
                return _end_attempt(state, task, run_id, outbox, now, f"{name} failed")
            if name in queue.PIPELINE_STEPS:
                worker.store_log(log)
                checkpoint(name, _digest(log))
        logs[f"{name}.log"] = log
        manifest[f"E-{name}"] = {"status": "passed", "log": f"{name}.log", "sha256": _digest(log)}

    request = review_judge.build_request(
        task_id=task["id"], source_sha=task["base_sha"], patch_sha256=patch["patch_sha256"],
        acceptance_criteria=task["acceptance_criteria"], manifest=manifest, changed_files=patch["changed_files"],
        risk=task.get("risk", "medium"))
    outcome = review_judge.run_review(request, review_backends)
    gates = review_judge.gates_from_manifest(manifest, guard, required_checks=task.get("required_checks", ()),
                                             logs=logs)
    decision = review_judge.final_decision(gates, outcome)
    judge = {"approved": decision["approved"], "patch_sha256": patch["patch_sha256"],
             "accepted_verdict": "ready_for_merge" if decision["approved"] else decision["decision"],
             "reviewer": outcome["reviewer"], "review_status": outcome["status"],
             "attempts": outcome["attempts"], "reasons": decision["reasons"],
             "confidence": (outcome.get("policy") or {}).get("confidence"),
             "judge_verdict": (outcome.get("policy") or {}).get("judge_verdict")}
    queue.update_task(state, task["id"], run_id, {"judge": judge, "patch_sha256": patch["patch_sha256"],
                                                   "evidence": {"gates": gates, "change_summary": task["objective"]}},
                      now=now)
    if decision["decision"] == review_judge.REVIEW_UNAVAILABLE:
        statuses = ", ".join(f"{a['backend']}={a['status']}" for a in outcome["attempts"])
        return _block(state, task, run_id, outbox, now, kind="review_unavailable",
                      what="No independent reviewer could review the change.",
                      why=f"Review chain ended without a review ({statuses}); this is not a pass.",
                      need="Restore CLAUDE_CODE_OAUTH_TOKEN (claude setup-token) or a reachable Ollama reviewer.")
    if decision["decision"] == "blocked":
        return _block(state, task, run_id, outbox, now, kind="deterministic_gate",
                      what="A deterministic gate failed after the checks.",
                      why="; ".join(decision["authoritative_failures"])[:1000],
                      need="Read the gate evidence and decide whether to clarify the request.")
    if not decision["approved"]:
        return _end_attempt(state, task, run_id, outbox, now, f"review: {decision['decision']}")
    checkpoint("judge")

    pr = find_existing_pr(task) if find_existing_pr else None      # replay: reuse, never a second PR
    if pr is not None and (pr.get("branch") != task["branch"] or pr.get("patch_sha256") != patch["patch_sha256"]):
        return _block(state, task, run_id, outbox, now, kind="branch_collision",
                      what=f"Branch {task['branch']} already carries a different change.",
                      why="An existing PR on the task branch does not hold this task's patch.",
                      need="Close the stale PR or delete the branch, then re-run the task.")
    if pr is None:
        try:
            pr = publish_draft_pr(task, patch)
        except WorkerInterrupted:
            raise
        except Exception as exc:  # noqa: BLE001 - a failed publication is a failed attempt, never "ready"
            return _end_attempt(state, task, run_id, outbox, now,
                                f"PR publication failed: {type(exc).__name__}: {str(exc)[:200]}")
    if not isinstance(pr, dict) or pr.get("draft") is not True:
        return _block(state, task, run_id, outbox, now, kind="not_draft",
                      what="The published PR was not a draft.", why="Only draft PRs may be opened automatically.",
                      need="Convert the PR to a draft or close it.")
    if not (isinstance(pr.get("number"), int) and isinstance(pr.get("url"), str)
            and judge_policy.SHA40.fullmatch(str(pr.get("head_sha")))):
        return _end_attempt(state, task, run_id, outbox, now,
                            "PR publication returned no verifiable PR (number, URL and exact head SHA)")
    binding = artifact_binding.bind(task["id"], task["base_sha"], pr["head_sha"],
                                    {"change.patch": patch["diff"].encode("utf-8"),
                                     **{name: log for name, log in logs.items()}})
    queue.update_task(state, task["id"], run_id, {"pr_number": pr["number"], "pr_url": pr["url"],
                                                   "head_sha": pr["head_sha"],
                                                   "evidence": {"binding": binding}}, now=now)
    checkpoint("publish", None)
    queue.finish_task(state, task["id"], run_id, success=True, outcome="published", now=now)
    return {"status": "awaiting_ci", "task_id": task["id"], "pr": pr, "decision": decision["decision"],
            "reviewer": outcome["reviewer"]}


def settle_after_ci(state: dict[str, Any], task_id: str, *, pr: dict[str, Any], runs: list[dict[str, Any]],
                    required_workflows: list[str], outbox: dict[str, Any], now: int) -> dict[str, Any]:
    """Merge readiness on the exact PR head; queue the PR-ready notification when ready."""
    task = queue._find(state, task_id)
    readiness = judge_policy.evaluate_merge_readiness(task, pr, runs, required_workflows)
    if readiness.get("pending") or readiness.get("stale"):
        return readiness
    binding = (task.get("evidence") or {}).get("binding")
    if binding is not None and readiness.get("ready"):
        problems = artifact_binding.verify(binding, task_id=task["id"], base_sha=task.get("base_sha"),
                                           commit_sha=readiness["head_sha"])
        if problems:
            readiness = dict(readiness, ready=False, binding_refused=True,
                             reasons=["artifact binding refused: " + "; ".join(problems)])
    queue.complete_readiness(state, task_id, ready=readiness["ready"], reason="; ".join(readiness["reasons"]),
                             head_sha=readiness["head_sha"], now=now)
    task = queue._find(state, task_id)
    gates = (task.get("evidence") or {}).get("gates") or {}
    if readiness["ready"]:
        judge = task.get("judge") or {}
        _notify(outbox, "pr_ready", task, {
            "pr_url": pr["html_url"], "objective": task["objective"],
            "summary": (task.get("evidence") or {}).get("change_summary") or task["title"],
            "source_sha": readiness["head_sha"],
            "tests": [f"{name}: {status}" for name, status in sorted(gates.items())]
            + [f"CI {name}: success" for name in required_workflows],
            "security": f"security gate {gates.get('security', 'missing')}; protected paths "
                        f"{gates.get('protected_paths', 'missing')}",
            "rca": "not applicable: feature task, no failure to analyse",
            "limits": [f"reviewed by {judge.get('reviewer')} (review status {judge.get('review_status')})",
                       "PR is a draft; nothing was merged or deployed"],
            "merge_recommendation": "human_review_recommended"}, anchor=readiness["head_sha"], now=now)
    else:
        what = (f"Evidence is not bound to the evaluated commit {readiness['head_sha'][:12]}; quarantined"
                if readiness.get("binding_refused") else f"Required CI did not pass on {readiness['head_sha'][:12]}")
        _notify(outbox, "human_intervention", task, {
            "what": what,
            "why": "; ".join(readiness["reasons"])[:1500], "exact_need": "Read the CI result and decide.",
            "can_continue": True, "after": "Other queued tasks continue."}, anchor=f"ci:{readiness['head_sha']}",
            now=now)
    return readiness
