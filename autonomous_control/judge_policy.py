"""Deterministic controls around the independent LLM judge and merge readiness.

The judge (a separate Claude session with Read/Write only, no shell) writes a
structured verdict. Nothing it says is trusted on its own: this module binds the
verdict to the exact task, base commit and patch digest, checks every evidence
reference against the recorded evidence manifest, rejects claims the evidence does
not support, and applies a deterministic policy gate. Readiness is evaluated
again against the exact PR head SHA and the CI runs on that SHA; any new commit
invalidates the verdict.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

VERDICTS = ("ready_for_merge", "needs_changes", "human_intervention_required", "insufficient_evidence")
CONFIDENCE = ("low", "medium", "high")
SEVERITIES = ("info", "low", "medium", "high", "critical")
JUDGE_KEYS = {"schema_version", "task_id", "base_sha", "patch_sha256", "verdict", "confidence",
              "criteria", "findings", "rejected_claims", "reasons", "reviewed_files",
              "security_review", "unrelated_impact"}
REQUIRED_GATES = ("patch_guard", "static_checks", "diff_check", "regression_tests")
PROTECTED_PREFIXES = (".github/", ".claude/", "autonomous_control/", "scripts/ci/", ".devcontainer/")
PROTECTED_FILES = {"CLAUDE.md", "AGENTS.md", "pyproject.toml", "requirements.txt", "Dockerfile",
                   "setup.py", "setup.cfg", ".gitmodules", ".gitattributes"}
SHA40 = re.compile(r"^[0-9a-f]{40}$")
SHA64 = re.compile(r"^[0-9a-f]{64}$")


class JudgeRejected(ValueError):
    pass


def is_protected(path: str) -> bool:
    if path.startswith("/") or ".." in path.split("/"):
        return True
    name = path.rsplit("/", 1)[-1]
    return (path in PROTECTED_FILES or path.startswith(PROTECTED_PREFIXES)
            or name.startswith("requirements") and name.endswith(".txt")
            or name in {".env", "id_rsa", "id_ed25519"} or name.endswith((".pem", ".key")))


def guard_changed_files(changed: Iterable[str], *, max_files: int = 40) -> list[str]:
    """Return policy violations for a change set (empty list = allowed)."""
    changed = list(changed)
    problems = []
    if not changed:
        problems.append("the patch changes no files")
    if len(changed) > max_files:
        problems.append(f"the patch changes {len(changed)} files (limit {max_files})")
    for path in changed:
        if is_protected(path):
            problems.append(f"protected path changed: {path}")
    return problems


def _refs(value: Any, manifest: dict[str, dict[str, Any]], where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise JudgeRejected(f"{where}: evidence_refs must be a list of strings")
    unknown = [x for x in value if x not in manifest]
    if unknown:
        raise JudgeRejected(f"{where}: unknown evidence references {unknown}")
    return value


def validate_judge_verdict(raw: Any, *, task_id: str, base_sha: str, patch_sha256: str,
                           changed_files: list[str], acceptance_criteria: list[str],
                           manifest: dict[str, dict[str, Any]], risk: str) -> dict[str, Any]:
    """Validate the judge's JSON and derive the controller's accepted verdict.

    The accepted verdict can only be *stricter* than the judge's own: the controller
    never upgrades a judge to ``ready_for_merge``.
    """
    if not isinstance(raw, dict) or set(raw) != JUDGE_KEYS:
        raise JudgeRejected("judge output must be an object with exactly the contract keys")
    if raw["schema_version"] != 1:
        raise JudgeRejected("unsupported judge schema")
    if raw["task_id"] != task_id or raw["base_sha"] != base_sha or raw["patch_sha256"] != patch_sha256:
        raise JudgeRejected("judge verdict is bound to a different task, base or patch")
    if raw["verdict"] not in VERDICTS or raw["confidence"] not in CONFIDENCE:
        raise JudgeRejected("invalid verdict or confidence")
    if sorted(raw["reviewed_files"]) != sorted(changed_files):
        raise JudgeRejected("judge did not review exactly the changed files")
    if not isinstance(raw["reasons"], str) or len(raw["reasons"].strip()) < 20:
        raise JudgeRejected("judge reasons are missing")
    if not isinstance(raw["security_review"], str) or not raw["security_review"].strip():
        raise JudgeRejected("judge security review is missing")
    if not isinstance(raw["unrelated_impact"], bool):
        raise JudgeRejected("unrelated_impact must be true or false")
    if not isinstance(raw["rejected_claims"], list) or not all(isinstance(x, str) for x in raw["rejected_claims"]):
        raise JudgeRejected("rejected_claims must be a list of strings")
    criteria = raw["criteria"]
    if not isinstance(criteria, list) or [c.get("criterion") if isinstance(c, dict) else None
                                          for c in criteria] != list(acceptance_criteria):
        raise JudgeRejected("judge must assess every acceptance criterion, in order, verbatim")
    findings = raw["findings"]
    if not isinstance(findings, list):
        raise JudgeRejected("findings must be a list")

    overrides: list[str] = []
    for index, item in enumerate(criteria):
        if set(item) != {"criterion", "satisfied", "evidence_refs"} or not isinstance(item["satisfied"], bool):
            raise JudgeRejected(f"criterion {index + 1} is malformed")
        refs = _refs(item["evidence_refs"], manifest, f"criterion {index + 1}")
        if item["satisfied"]:
            if not refs:
                overrides.append(f"criterion {index + 1} claimed satisfied without evidence")
            failed = [r for r in refs if manifest[r].get("status") not in ("passed", "info")]
            if failed:
                overrides.append(f"criterion {index + 1} cites non-passing evidence {failed}")
    severe = []
    for index, item in enumerate(findings):
        if not isinstance(item, dict) or set(item) != {"severity", "summary", "evidence_refs"}:
            raise JudgeRejected(f"finding {index + 1} is malformed")
        if item["severity"] not in SEVERITIES or not isinstance(item["summary"], str):
            raise JudgeRejected(f"finding {index + 1} has an invalid severity or summary")
        _refs(item["evidence_refs"], manifest, f"finding {index + 1}")
        if item["severity"] in ("high", "critical"):
            severe.append(item["summary"][:200])

    gate_failures = [g for g in REQUIRED_GATES if manifest.get(f"E-{g}", {}).get("status") != "passed"]
    accepted = raw["verdict"]
    if accepted == "ready_for_merge":
        if overrides:
            accepted = "insufficient_evidence"
        elif gate_failures:
            overrides.append("required gates did not pass: " + ", ".join(gate_failures))
            accepted = "needs_changes"
        elif severe:
            overrides.append("unresolved high or critical findings")
            accepted = "needs_changes"
        elif not all(c["satisfied"] for c in criteria):
            overrides.append("not every acceptance criterion is satisfied")
            accepted = "needs_changes"
        elif raw["unrelated_impact"]:
            overrides.append("judge reported impact on unrelated functionality")
            accepted = "needs_changes"
        elif raw["confidence"] == "low" or (risk != "low" and raw["confidence"] != "high"):
            overrides.append(f"confidence {raw['confidence']} is too low for {risk}-risk work")
            accepted = "insufficient_evidence"
        elif risk == "high":
            overrides.append("high-risk change: the owner decides (deterministic second gate)")
            accepted = "human_intervention_required"
    return {
        "judge_verdict": raw["verdict"],
        "accepted_verdict": accepted,
        "approved": accepted == "ready_for_merge",
        "confidence": raw["confidence"],
        "policy_overrides": overrides,
        "severe_findings": severe,
        "rejected_claims": raw["rejected_claims"][:20],
        "reasons": raw["reasons"][:2000],
        "task_id": task_id, "base_sha": base_sha, "patch_sha256": patch_sha256,
    }


def evaluate_merge_readiness(task: dict[str, Any], pr: dict[str, Any],
                             runs: list[dict[str, Any]], required_workflows: list[str]) -> dict[str, Any]:
    """Decide READY / NOT READY / STALE for the exact PR head (no LLM involved).

    ``runs`` are workflow runs (``name``, ``head_sha``, ``status``, ``conclusion``,
    ``id``, ``created_at``) for the PR branch, as returned by the Actions API.
    """
    reasons: list[str] = []
    head = (pr.get("head") or {}).get("sha")
    if not head or not SHA40.match(head):
        return {"ready": False, "stale": False, "pending": False, "reasons": ["PR head SHA is unavailable"]}
    if head != task.get("head_sha"):
        return {"ready": False, "stale": True, "pending": False,
                "reasons": [f"PR head {head[:12]} differs from judged head "
                            f"{str(task.get('head_sha'))[:12]}; previous approval is void"]}
    if pr.get("state") != "open":
        reasons.append("PR is not open")
    if pr.get("merged"):
        reasons.append("PR is already merged")
    judge = task.get("judge") or {}
    if not (judge.get("approved") is True and judge.get("accepted_verdict") == "ready_for_merge"):
        reasons.append("independent judge has not returned ready_for_merge")
    if judge.get("patch_sha256") != task.get("patch_sha256") or not SHA64.match(str(task.get("patch_sha256"))):
        reasons.append("judge verdict is not bound to the published patch")
    if task.get("blocker"):
        reasons.append("an unresolved human-intervention blocker exists")
    latest: dict[str, dict[str, Any]] = {}
    for run in runs:
        if run.get("head_sha") != head:
            continue
        name = run.get("name")
        if name not in latest or (run.get("created_at") or "") > (latest[name].get("created_at") or ""):
            latest[name] = run
    pending = False
    for name in required_workflows:
        run = latest.get(name)
        if run is None or run.get("status") != "completed":
            pending = True
            reasons.append(f"required workflow '{name}' has not completed on {head[:12]}")
        elif run.get("conclusion") != "success":
            reasons.append(f"required workflow '{name}' concluded {run.get('conclusion')} on {head[:12]}")
    for name, run in latest.items():
        if name not in required_workflows and run.get("status") == "completed" and \
                run.get("conclusion") in ("failure", "timed_out", "startup_failure"):
            reasons.append(f"workflow '{name}' failed on {head[:12]}")
    return {"ready": not reasons, "stale": False, "pending": pending and all(
        "has not completed" in r for r in reasons), "reasons": reasons, "head_sha": head}
