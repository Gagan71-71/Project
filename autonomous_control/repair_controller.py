"""Bounded repair controller state machine — simulation (dry-run) only.

Stages, in order:

    detect -> evidence -> normalise -> triage -> rca -> eligibility -> reproduce
    -> bounded_patch -> focused_tests -> full_regression -> security -> review
    -> correct -> re_qa -> draft_pr -> post_publication_qa -> notify

Limits (``LIMITS``): at most 2 attempts per failure fingerprint, 1 concurrent
repair per branch, 3 per UTC day, 1 per source commit; the failure must be
reproduced on the exact source SHA before any patch; repair branches never
trigger another repair; the controller has no merge or deploy operation and a PR
that is not a draft is rolled back.

Rollback paths: patch failure, regression failure, security failure, review
rejection (including ``review_unavailable``), PR publication failure and
post-publication QA failure each undo exactly what the attempt created.

This module never performs live repair. ``RepairController`` only accepts
``mode="simulation"``; ``ENABLE_CLAUDE_REPAIR`` is reported but not honoured
here, and stays off by default in the repair workflow. Every side effect goes
through an injected effects object (``SimulatedEffects`` records them), so the
state machine can be exercised end to end without touching git or GitHub.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Protocol

from . import event_ledger, notification_outbox, rca_contract, review_judge
from .event_contract import EventContractError
from .event_normalizer import normalize_workflow_run
from .judge_policy import is_protected
from .repair_policy import ALLOWED_REPAIR_ROOT_FILES

STAGES = ("detect", "evidence", "normalise", "triage", "rca", "eligibility", "reproduce", "bounded_patch",
          "diff_check", "static_checks", "focused_tests", "full_regression", "security", "review", "correct",
          "re_qa", "draft_pr", "post_publication_qa", "notify")
LIMITS = {"max_attempts_per_fingerprint": 2, "max_concurrent_per_branch": 1, "max_per_day": 3,
          "max_per_source_commit": 1}
REPAIRABLE = frozenset({"product_code_defect", "test_defect"})
ROLLBACKS = ("patch_failure", "regression_failure", "security_failure", "review_rejection",
             "pr_publication_failure", "post_publication_qa_failure")
MAX_REPAIR_FILES = 10
MAX_REPAIR_PATCH_BYTES = 100_000
CONSUMER = "repair"
_ADDED_SKIP = re.compile(r"^\+.*(pytest\.mark\.(skip|xfail)|pytest\.skip\(|pytest\.xfail\()", re.M)
_REMOVED_ASSERT = re.compile(r"^-\s*assert\b", re.M)


class LiveRepairDisabled(RuntimeError):
    """Live repair is not available from this controller."""


def repair_flag_state(env: dict[str, str] | None = None) -> dict[str, Any]:
    """Report ENABLE_CLAUDE_REPAIR without honouring it: this controller only simulates."""
    value = (os.environ if env is None else env).get("ENABLE_CLAUDE_REPAIR", "false")
    return {"ENABLE_CLAUDE_REPAIR": value or "false", "honoured_by_controller": False, "live_repair": False}


def fingerprint(classification: str, failing_tests: list[str], error_signature: str) -> str:
    material = json.dumps({"c": classification, "t": sorted(failing_tests), "e": error_signature.strip()[:500]},
                          sort_keys=True)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


class RepairBudget:
    """Durable attempt ledger that enforces the repair limits."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else None
        self.data = {"attempts": []}
        if self.path and self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))

    def _save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(self.data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            temp.replace(self.path)

    def check(self, *, fingerprint: str, branch: str, source_sha: str, day: str) -> list[str]:
        attempts = self.data["attempts"]
        reasons = []
        if sum(a["fingerprint"] == fingerprint for a in attempts) >= LIMITS["max_attempts_per_fingerprint"]:
            reasons.append("maximum two repair attempts per failure fingerprint reached")
        if sum(a["branch"] == branch and a["status"] == "active" for a in attempts) >= \
                LIMITS["max_concurrent_per_branch"]:
            reasons.append("another repair is active for this branch")
        if sum(a["day"] == day for a in attempts) >= LIMITS["max_per_day"]:
            reasons.append("maximum three repair attempts per day reached")
        if sum(a["source_sha"] == source_sha for a in attempts) >= LIMITS["max_per_source_commit"]:
            reasons.append("a repair was already attempted for this source commit")
        return reasons

    def start(self, *, fingerprint: str, branch: str, source_sha: str, day: str, event_id: str) -> str:
        attempt_id = hashlib.sha256(f"{event_id}\n{fingerprint}\n{len(self.data['attempts'])}".encode()).hexdigest()[:16]
        self.data["attempts"].append({"id": attempt_id, "fingerprint": fingerprint, "branch": branch,
                                      "source_sha": source_sha, "day": day, "event_id": event_id,
                                      "status": "active"})
        self._save()
        return attempt_id

    def finish(self, attempt_id: str, status: str) -> None:
        for attempt in self.data["attempts"]:
            if attempt["id"] == attempt_id:
                attempt["status"] = status
        self._save()


class Effects(Protocol):
    def create_branch(self, name: str, base_sha: str) -> None: ...
    def apply_patch(self, branch: str, patch: dict[str, Any]) -> None: ...
    def discard_patch(self, branch: str) -> None: ...
    def delete_branch(self, name: str) -> bool: ...
    def pr_exists(self, branch: str) -> bool: ...
    def close_pr(self, number: int) -> bool: ...


class SimulatedEffects:
    """Records every side effect; there is deliberately no merge or deploy method."""

    def __init__(self, *, close_pr_works: bool = True):
        self.actions: list[tuple[str, Any]] = []
        self.branches: set[str] = set()
        self.prs: dict[str, int] = {}
        self.close_pr_works = close_pr_works

    def create_branch(self, name: str, base_sha: str) -> None:
        self.actions.append(("create_branch", name))
        self.branches.add(name)

    def apply_patch(self, branch: str, patch: dict[str, Any]) -> None:
        self.actions.append(("apply_patch", patch.get("patch_sha256")))

    def discard_patch(self, branch: str) -> None:
        self.actions.append(("discard_patch", branch))

    def delete_branch(self, name: str) -> bool:
        self.actions.append(("delete_branch", name))
        self.branches.discard(name)
        return True

    def pr_exists(self, branch: str) -> bool:
        return branch in self.prs

    def record_pr(self, branch: str, number: int) -> None:
        self.prs[branch] = number

    def close_pr(self, number: int) -> bool:
        self.actions.append(("close_pr", number))
        if self.close_pr_works:
            self.prs = {b: n for b, n in self.prs.items() if n != number}
        return self.close_pr_works


# QA stages run after the patch guard and diff check, each mapped to the judge_policy
# gate it evidences. A stage that fails rolls back before any review happens.
QA_STAGES = (("static_checks", "regression_failure"), ("focused_tests", "regression_failure"),
             ("full_regression", "regression_failure"), ("security", "security_failure"))
GATE_EVIDENCE = {"patch_guard": "E-patch_guard", "diff_check": "E-diff_check",
                 "static_checks": "E-static_checks", "focused_tests": "E-focused_tests",
                 "full_regression": "E-regression_tests", "security": "E-security_audit"}


def _diff_check(diff: str) -> list[str]:
    """The ``git diff --check`` rules on added lines: no trailing whitespace, no conflict markers."""
    problems = []
    for number, line in enumerate(diff.splitlines(), start=1):
        if not line.startswith("+") or line.startswith("+++"):
            continue
        body = line[1:]
        if body != body.rstrip(" \t"):
            problems.append(f"diff line {number}: trailing whitespace")
        if body.startswith(("<<<<<<< ", ">>>>>>> ")) or body.rstrip() == "=======":
            problems.append(f"diff line {number}: conflict marker")
    return problems[:20]


def _review_manifest(record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Evidence manifest for the judge: redacted log evidence plus the gates this attempt passed.

    Review only happens after the guard, diff check and every QA stage passed, so each
    gate entry here records a stage that actually ran on this patch.
    """
    manifest = {e["evidence_id"]: {"status": "info"} for e in record["evidence"]}
    manifest.update({entry: {"status": "passed"} for entry in GATE_EVIDENCE.values()})
    return manifest


def _check_patch(patch: Any) -> list[str]:
    if not isinstance(patch, dict) or not isinstance(patch.get("diff"), str) \
            or not isinstance(patch.get("changed_files"), list):
        return ["patch is malformed"]
    problems = []
    diff, files = patch["diff"], patch["changed_files"]
    if patch.get("patch_sha256") != hashlib.sha256(diff.encode("utf-8")).hexdigest():
        problems.append("patch digest does not match the diff")
    if not files or len(files) > MAX_REPAIR_FILES:
        problems.append(f"patch must change 1..{MAX_REPAIR_FILES} files")
    for path in files:
        allowed = isinstance(path, str) and (path.startswith(("src/", "tests/")) or path in ALLOWED_REPAIR_ROOT_FILES)
        if not allowed or is_protected(path):
            problems.append(f"path outside the repair allowlist: {path}")
    if len(diff.encode("utf-8")) > MAX_REPAIR_PATCH_BYTES:
        problems.append("patch exceeds the repair size bound")
    if _ADDED_SKIP.search(diff):
        problems.append("patch adds skip/xfail markers")
    if _REMOVED_ASSERT.search(diff):
        problems.append("patch removes assertions")
    return problems


def _ok(result: Any) -> bool:
    return isinstance(result, dict) and result.get("ok") is True


class RepairController:
    def __init__(self, *, hooks: Any, ledger: event_ledger.LocalEventLedger, budget: RepairBudget,
                 effects: Effects, outbox: dict[str, Any], notify_targets: list[int],
                 mode: str = "simulation", env: dict[str, str] | None = None):
        if mode != "simulation":
            raise LiveRepairDisabled("this controller only simulates repair; live repair stays disabled")
        self.hooks, self.ledger, self.budget, self.effects = hooks, ledger, budget, effects
        self.outbox, self.targets = outbox, notify_targets
        self.flags = repair_flag_state(env)

    # ------------------------------------------------------------------ helpers
    def _result(self, timeline, status, **extra) -> dict[str, Any]:
        stages = [entry["stage"] for entry in timeline]
        if stages != list(STAGES[: len(stages)]):  # the order can never be skipped or reordered
            raise RuntimeError(f"repair stages out of order: {stages}")
        return {"status": status, "timeline": timeline, "simulation": True, "flags": self.flags,
                "merge_authorized": False, "deploy_authorized": False, **extra}

    def _notify(self, kind: str, task_id: str, payload: dict[str, Any], anchor: str, now: int) -> None:
        notification_outbox.enqueue(self.outbox, kind, task_id=task_id, payload=payload,
                                    targets=self.targets, anchor=anchor, now=now)

    def _rollback(self, kind: str, ctx: dict[str, Any], timeline, now: int, detail: str) -> dict[str, Any]:
        branch, actions = ctx["branch"], []
        if kind in ("patch_failure", "regression_failure", "security_failure", "review_rejection"):
            if ctx.get("branch_created"):
                self.effects.discard_patch(branch)
                actions += ["discard_patch"]
                if self.effects.delete_branch(branch):
                    actions.append("delete_branch")
        elif kind == "pr_publication_failure":
            if self.effects.pr_exists(branch):
                actions.append("retain_branch_pr_exists")  # never delete a branch that backs a PR
            elif self.effects.delete_branch(branch):
                actions.append("delete_orphan_branch")
        elif kind == "post_publication_qa_failure":
            if self.effects.close_pr(ctx["pr"]["number"]):
                actions.append("close_draft_pr")
                if self.effects.delete_branch(branch):
                    actions.append("delete_branch")
            else:
                actions.append("retain_branch_close_unconfirmed")
        self.budget.finish(ctx["attempt_id"], f"rolled_back:{kind}")
        self.ledger.complete(ctx["event_id"], CONSUMER, ctx["run_key"],
                             result_sha256=hashlib.sha256(f"rollback:{kind}".encode()).hexdigest(), now=now)
        notified = "terminal_failure"
        if "retain_branch_close_unconfirmed" in actions:
            notified = "human_intervention"
            self._notify("human_intervention", ctx["task_id"], {
                "what": f"Repair draft PR #{ctx['pr']['number']} failed post-publication QA and could not be closed",
                "why": "Closing the PR was not confirmed, so its branch was kept (fail closed).",
                "exact_need": f"Close PR #{ctx['pr']['number']} and delete branch {branch}.",
                "can_continue": True, "after": "No further repair runs for this fingerprint without you."},
                anchor=ctx["attempt_id"], now=now)
        else:
            self._notify("terminal_failure", ctx["task_id"], {
                "what": f"Automated repair attempt for {ctx['event_id']} was rolled back ({kind})",
                "error": detail[:1500], "attempted": [e["stage"] for e in timeline],
                "final_state": f"rolled back: {', '.join(actions) or 'nothing to undo'}"},
                anchor=ctx["attempt_id"], now=now)
        return self._result(timeline, "rolled_back", rollback={"kind": kind, "actions": actions, "detail": detail},
                            branch=branch, attempt_id=ctx["attempt_id"], notification=notified)

    # --------------------------------------------------------------------- run
    def run(self, payload: Any, *, now: int | None = None, run_key: str = "sim-1") -> dict[str, Any]:
        now = int(time.time()) if now is None else int(now)
        timeline: list[dict[str, Any]] = []

        def step(stage: str, status: str, detail: Any = None) -> None:
            timeline.append({"stage": stage, "status": status, "detail": detail})

        run = (payload or {}).get("workflow_run") if isinstance(payload, dict) else None
        if not isinstance(run, dict) or payload.get("action") != "completed" or run.get("conclusion") != "failure":
            step("detect", "ignored", "not a completed failed workflow run")
            return self._result(timeline, "ignored")
        step("detect", "passed")

        evidence = self.hooks.collect_evidence(payload)
        step("evidence", "passed", f"{len(evidence)} redacted evidence items")
        try:
            event = normalize_workflow_run(payload, expected_repository=self.ledger.repository,
                                           workflow_allowlist=self.ledger.allowlist)
            record = self.ledger.record(event, evidence=evidence, now=now)["record"]
            event_id = record["event_id"]
            self.ledger.begin(event_id, CONSUMER, run_key, now=now)
        except event_ledger.ReplayRejected as exc:
            step("normalise", "ignored", f"replay: {exc}")
            return self._result(timeline, "ignored")
        except (EventContractError, event_ledger.EventLedgerError) as exc:
            step("normalise", "rejected", str(exc)[:200])
            return self._result(timeline, "ignored")
        source_sha = record["event"]["head_sha"]
        task_id = f"REPAIR-{event['run_id']}-{event['run_attempt']}"
        step("normalise", "passed", {"event_id": event_id, "source_sha": source_sha})

        records = [{"evidence_id": e["evidence_id"], "kind": "log_excerpt",
                    "sha256": hashlib.sha256(e["text"].encode("utf-8")).hexdigest()} for e in record["evidence"]]
        extra = list(self.hooks.extra_evidence(record))
        records += extra
        extra_ids = [e.get("evidence_id") for e in extra if isinstance(e, dict)]
        try:
            triage = rca_contract.validate_triage(self.hooks.triage(record), records)
            event_ledger.bind_diagnosis(record, triage, extra_evidence_ids=extra_ids)
            step("triage", "passed", triage["classification"])
            rca = rca_contract.validate_rca(self.hooks.rca(record, triage), records, triage=triage)
            event_ledger.bind_diagnosis(record, rca, extra_evidence_ids=extra_ids)
            step("rca", "passed", rca["recommended_action"]["action"])
        except (rca_contract.RCARejected, event_ledger.EventLedgerError) as exc:
            step("triage" if len(timeline) == 3 else "rca", "rejected", str(exc)[:200])
            self.ledger.complete(event_id, CONSUMER, run_key, result_sha256=hashlib.sha256(b"rejected").hexdigest())
            return self._result(timeline, "ineligible", reasons=[str(exc)[:200]])

        failing = list(self.hooks.failing_tests(record))
        fp = fingerprint(triage["classification"], failing, rca["mechanism"])
        branch = f"repair/claude-{source_sha[:12]}-run-{event['run_id']}"
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        reasons = []
        if event["head_branch"].startswith("repair/"):
            reasons.append("repair branches cannot trigger another repair")
        if triage["classification"] not in REPAIRABLE:
            reasons.append(f"classification {triage['classification']} is not repairable")
        if triage["severity"] == "critical":
            reasons.append("critical-severity failures are escalated")
        if not rca_contract.is_repair_candidate(rca):
            reasons.append(f"RCA recommends {rca['recommended_action']['action']}")
        budget_reasons = self.budget.check(fingerprint=fp, branch=event["head_branch"], source_sha=source_sha, day=day)
        reasons += budget_reasons
        if reasons:
            step("eligibility", "rejected", reasons)
            self.ledger.complete(event_id, CONSUMER, run_key, result_sha256=hashlib.sha256(b"ineligible").hexdigest())
            if budget_reasons or rca["recommended_action"]["action"] == "escalate_to_human":
                self._notify("human_intervention", task_id, {
                    "what": f"Failure {event_id} on {source_sha[:12]} was not repaired automatically",
                    "why": "; ".join(reasons)[:1500],
                    "exact_need": "Review the RCA and fix the failure, or decide it needs no fix.",
                    "can_continue": True, "after": "Other work continues; this failure stays open."},
                    anchor=fp, now=now)
            return self._result(timeline, "ineligible", reasons=reasons, fingerprint=fp)
        attempt_id = self.budget.start(fingerprint=fp, branch=event["head_branch"], source_sha=source_sha,
                                       day=day, event_id=event_id)
        step("eligibility", "passed", {"fingerprint": fp, "attempt_id": attempt_id})
        ctx = {"branch": branch, "attempt_id": attempt_id, "event_id": event_id, "run_key": run_key,
               "task_id": task_id, "branch_created": False}

        repro = self.hooks.reproduce(record, failing)
        if not (_ok(repro) and repro.get("source_sha") == source_sha and repro.get("reproduced") is True):
            step("reproduce", "failed", "failure not reproduced on the exact source SHA; no patch is written")
            self.budget.finish(attempt_id, "not_reproduced")
            self.ledger.complete(event_id, CONSUMER, run_key, result_sha256=hashlib.sha256(b"norepro").hexdigest())
            self._notify("human_intervention", task_id, {
                "what": f"Failure {event_id} could not be reproduced on {source_sha[:12]}",
                "why": "Repair requires a reproduction before any patch is written.",
                "exact_need": "Check whether the failure is flaky or environment-specific.",
                "can_continue": True, "after": "No patch was written; nothing to undo."}, anchor=attempt_id, now=now)
            return self._result(timeline, "not_reproducible", attempt_id=attempt_id)
        step("reproduce", "passed", repro.get("evidence_id"))

        patch = self.hooks.patch(record, rca)
        if not isinstance(patch, dict) or patch.get("ok") is False:
            step("bounded_patch", "failed", "no patch was produced")
            return self._rollback("patch_failure", ctx, timeline, now, "patch generation failed")
        self.effects.create_branch(branch, source_sha)
        ctx["branch_created"] = True
        self.effects.apply_patch(branch, patch)
        problems = _check_patch(patch)  # the guard runs on the applied change, like guard_patch
        if problems:
            step("bounded_patch", "failed", problems)
            return self._rollback("patch_failure", ctx, timeline, now, "; ".join(problems))
        step("bounded_patch", "passed", patch["patch_sha256"])

        problems = _diff_check(patch["diff"])
        if problems:
            step("diff_check", "failed", problems)
            return self._rollback("patch_failure", ctx, timeline, now, "; ".join(problems))
        step("diff_check", "passed")
        for stage, kind in QA_STAGES:
            outcome = getattr(self.hooks, stage)(patch)
            if not _ok(outcome):
                step(stage, "failed", (outcome or {}).get("detail"))
                return self._rollback(kind, ctx, timeline, now, f"{stage} failed")
            step(stage, "passed")

        decision = self._review(record, rca, patch, failing)
        step("review", decision["decision"], decision["reasons"])
        if decision["decision"] == "changes_required":
            patch = self.hooks.correct(patch, decision)
            problems = _check_patch(patch) + (_diff_check(patch["diff"]) if isinstance(patch, dict)
                                              and isinstance(patch.get("diff"), str) else [])
            if problems:
                step("correct", "failed", problems)
                return self._rollback("patch_failure", ctx, timeline, now, "; ".join(problems))
            self.effects.apply_patch(branch, patch)
            step("correct", "passed", patch["patch_sha256"])
            for stage, kind in QA_STAGES:
                if not _ok(getattr(self.hooks, stage)(patch)):
                    step("re_qa", "failed", f"{stage} failed after correction")
                    return self._rollback(kind, ctx, timeline, now, f"re-QA {stage} failed")
            again = self._review(record, rca, patch, failing)
            if not again["approved"]:
                step("re_qa", again["decision"], again["reasons"])
                return self._rollback("review_rejection", ctx, timeline, now, f"re-QA review: {again['decision']}")
            step("re_qa", "passed")
        elif decision["approved"]:
            step("correct", "skipped", "review approved without changes")
            step("re_qa", "skipped", "no correction to re-check")
        else:
            return self._rollback("review_rejection", ctx, timeline, now, f"review: {decision['decision']}")

        try:
            pr = self.hooks.publish_draft_pr(branch, patch)
        except Exception as exc:  # noqa: BLE001 - any publication error rolls back
            step("draft_pr", "failed", f"{type(exc).__name__}: {str(exc)[:200]}")
            return self._rollback("pr_publication_failure", ctx, timeline, now, "draft PR publication failed")
        if not isinstance(pr, dict) or pr.get("draft") is not True or not isinstance(pr.get("number"), int):
            ctx["pr"] = pr if isinstance(pr, dict) and isinstance(pr.get("number"), int) else None
            step("draft_pr", "failed", "the PR is not a draft; publishing a ready PR is not allowed")
            if ctx["pr"]:
                return self._rollback("post_publication_qa_failure", ctx, timeline, now, "PR was not a draft")
            return self._rollback("pr_publication_failure", ctx, timeline, now, "PR publication returned no PR")
        ctx["pr"] = pr
        step("draft_pr", "passed", pr.get("url"))

        qa = self.hooks.post_publication_qa(pr)
        if not _ok(qa):
            step("post_publication_qa", "failed", (qa or {}).get("detail"))
            return self._rollback("post_publication_qa_failure", ctx, timeline, now, "post-publication QA failed")
        step("post_publication_qa", "passed")

        self.budget.finish(attempt_id, "draft_pr_ready")
        self.ledger.complete(event_id, CONSUMER, run_key, result_sha256=patch["patch_sha256"], now=now)
        self._notify("pr_ready", task_id, {
            "pr_url": pr["url"], "objective": f"Repair {triage['classification']} in {event['workflow_name']}",
            "summary": rca["primary_hypothesis"]["statement"], "source_sha": source_sha,
            "tests": [f"reproduced: {', '.join(failing) or 'n/a'}", "focused tests passed",
                      "full regression passed", "post-publication QA passed"],
            "security": "security gate passed; patch limited to the repair allowlist",
            "rca": f"{rca['mechanism']} (confidence {rca['confidence']['level']})",
            "limits": ["simulation: no live repair was performed", "PR remains a draft; nothing merged or deployed"],
            "merge_recommendation": "human_review_recommended"}, anchor=patch["patch_sha256"], now=now)
        step("notify", "queued", "pr_ready")
        return self._result(timeline, "draft_pr_ready", pr=pr, branch=branch, attempt_id=attempt_id,
                            patch_sha256=patch["patch_sha256"])

    def _review(self, record, rca, patch, failing) -> dict[str, Any]:
        request = review_judge.build_request(
            task_id=f"REPAIR-{record['event']['run_id']}", source_sha=record["event"]["head_sha"],
            patch_sha256=patch["patch_sha256"], acceptance_criteria=[f"{t} passes" for t in failing] or ["fixed"],
            manifest=_review_manifest(record), changed_files=patch["changed_files"], risk="medium",
            rca_sha256=hashlib.sha256(json.dumps(rca, sort_keys=True).encode()).hexdigest())
        outcome = review_judge.run_review(request, self.hooks.review_backends())
        try:
            self.ledger.get(record["event_id"])
            integrity = "passed"
        except event_ledger.EventLedgerError:
            integrity = "failed"
        gates = {"tests": "passed", "security": "passed", "protected_paths": "passed",
                 "merge_deploy_restrictions": "passed", "evidence_integrity": integrity}
        return review_judge.final_decision(gates, outcome)
