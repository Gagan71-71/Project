"""Independent review with a fixed fallback chain and authoritative deterministic gates.

Chain: Claude (subscription OAuth, when available) -> Ollama -> ``review_unavailable``.

* A Claude authentication failure is recorded as ``auth_failed`` and is never a
  review; the chain moves on to Ollama.
* ``review_unavailable`` is never a pass: the final decision is not approved.
* Deterministic gates are authoritative. A failed or missing security, protected
  path, merge/deploy restriction, test or evidence-integrity gate blocks the
  change whatever the reviewer says; the reviewer can only make a decision
  stricter, never looser.
* A review is bound to the exact request (task, source SHA, patch digest,
  criteria, evidence ids) by hash and must assess all eight dimensions, citing
  only evidence ids that exist in the request.

Backends are plain callables ``backend(request) -> review dict`` that raise
``BackendAuthFailed`` or ``BackendUnavailable``; this module makes no network call.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Iterable

REVIEW_UNAVAILABLE = "review_unavailable"
REVIEWERS = ("claude", "ollama")
DIMENSIONS = ("requirements_compliance", "evidence_sufficiency", "patch_correctness", "security",
              "regression_risk", "coverage", "architecture", "root_cause_addressed")
RATINGS = ("pass", "concern", "fail")
DECISIONS = ("approve", "request_changes", "reject")
CONFIDENCE = ("low", "medium", "high")
AUTHORITATIVE_GATES = ("security", "protected_paths", "merge_deploy_restrictions", "tests", "evidence_integrity")
MIN_CONFIDENCE = {"claude": "medium", "ollama": "high"}  # the local fallback must be surer
REVIEW_KEYS = {"schema_version", "reviewer", "request_sha256", "decision", "confidence", "dimensions", "summary"}

Backend = Callable[[dict[str, Any]], Any]


class BackendAuthFailed(RuntimeError):
    """The reviewer's credential was refused before any review happened."""


class BackendUnavailable(RuntimeError):
    """The reviewer could not be reached or produced nothing."""


class ReviewInvalid(ValueError):
    """The reviewer's output violates the review contract."""


def build_request(*, task_id: str, source_sha: str, patch_sha256: str, acceptance_criteria: list[str],
                  evidence_ids: Iterable[str], changed_files: Iterable[str], rca_sha256: str | None = None) -> dict:
    request = {"task_id": task_id, "source_sha": source_sha, "patch_sha256": patch_sha256,
               "acceptance_criteria": list(acceptance_criteria), "evidence_ids": sorted(set(evidence_ids)),
               "changed_files": sorted(set(changed_files)), "rca_sha256": rca_sha256}
    request["request_sha256"] = request_sha256(request)
    return request


def request_sha256(request: dict[str, Any]) -> str:
    body = {k: v for k, v in request.items() if k != "request_sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def validate_review(raw: Any, request: dict[str, Any], *, reviewer: str) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != REVIEW_KEYS:
        raise ReviewInvalid("review must have exactly the review contract keys")
    if raw["schema_version"] != 1:
        raise ReviewInvalid("unsupported review schema")
    if raw["reviewer"] != reviewer:
        raise ReviewInvalid("review names a different reviewer than the backend that produced it")
    if raw["request_sha256"] != request["request_sha256"] or request_sha256(request) != request["request_sha256"]:
        raise ReviewInvalid("review is bound to a different request")
    if raw["decision"] not in DECISIONS or raw["confidence"] not in CONFIDENCE:
        raise ReviewInvalid("invalid decision or confidence")
    if not isinstance(raw["summary"], str) or len(raw["summary"].strip()) < 10:
        raise ReviewInvalid("review summary is missing")
    dims = raw["dimensions"]
    if not isinstance(dims, dict) or set(dims) != set(DIMENSIONS):
        raise ReviewInvalid("review must assess every dimension: " + ", ".join(DIMENSIONS))
    known = set(request["evidence_ids"])
    for name in DIMENSIONS:
        item = dims[name]
        if not isinstance(item, dict) or set(item) != {"rating", "rationale", "evidence_refs"} \
                or item["rating"] not in RATINGS:
            raise ReviewInvalid(f"dimension {name} is malformed")
        if not isinstance(item["rationale"], str) or not item["rationale"].strip():
            raise ReviewInvalid(f"dimension {name} has no rationale")
        refs = item["evidence_refs"]
        if not isinstance(refs, list) or not all(isinstance(r, str) for r in refs) or set(refs) - known:
            raise ReviewInvalid(f"dimension {name} cites evidence that is not in the request")
        if item["rating"] == "pass" and not refs:
            raise ReviewInvalid(f"dimension {name} passes without citing evidence")
    return json.loads(json.dumps(raw))


def run_review(request: dict[str, Any], backends: Iterable[tuple[str, Backend | None]]) -> dict[str, Any]:
    """Try each backend in order; the first valid review wins, else review_unavailable."""
    attempts: list[dict[str, Any]] = []
    for name, backend in backends:
        if name not in REVIEWERS:
            raise ValueError(f"unknown reviewer backend {name!r}")
        if backend is None:
            attempts.append({"backend": name, "status": "unavailable", "detail": "not configured"})
            continue
        try:
            raw = backend(request)
        except BackendAuthFailed as exc:
            attempts.append({"backend": name, "status": "auth_failed", "detail": str(exc)[:200]})
            continue
        except BackendUnavailable as exc:
            attempts.append({"backend": name, "status": "unavailable", "detail": str(exc)[:200]})
            continue
        try:
            review = validate_review(raw, request, reviewer=name)
        except ReviewInvalid as exc:
            attempts.append({"backend": name, "status": "invalid", "detail": str(exc)[:200]})
            continue
        attempts.append({"backend": name, "status": "ok", "detail": None})
        return {"status": "reviewed", "reviewer": name, "review": review, "attempts": attempts,
                "request_sha256": request["request_sha256"]}
    return {"status": REVIEW_UNAVAILABLE, "reviewer": None, "review": None, "attempts": attempts,
            "request_sha256": request["request_sha256"]}


def final_decision(gates: dict[str, str], outcome: dict[str, Any]) -> dict[str, Any]:
    """Combine authoritative gates with the review. Never authorizes merge or deploy."""
    failures = [f"{g}: {gates.get(g, 'missing')}" for g in AUTHORITATIVE_GATES if gates.get(g) != "passed"]
    result: dict[str, Any] = {"approved": False, "authoritative_failures": failures,
                              "review_status": outcome.get("status"), "reviewer": outcome.get("reviewer"),
                              "reasons": [], "merge_authorized": False, "deploy_authorized": False}
    if failures:
        result.update(decision="blocked", reasons=["deterministic gates failed; the review cannot override them"])
        return result
    if outcome.get("status") != "reviewed" or not outcome.get("review"):
        result.update(decision=REVIEW_UNAVAILABLE,
                      reasons=["no reviewer produced a valid review; this is not a pass"])
        return result
    review = outcome["review"]
    ratings = {name: review["dimensions"][name]["rating"] for name in DIMENSIONS}
    failed = [n for n, r in ratings.items() if r == "fail"]
    concerns = [n for n, r in ratings.items() if r == "concern"]
    needed = MIN_CONFIDENCE[outcome["reviewer"]]
    if review["decision"] == "reject" or failed:
        result.update(decision="rejected", reasons=[f"dimension failed: {n}" for n in failed] or ["reviewer rejected"])
    elif review["decision"] == "request_changes" or concerns:
        result.update(decision="changes_required", reasons=[f"dimension concern: {n}" for n in concerns]
                      or ["reviewer requested changes"])
    elif CONFIDENCE.index(review["confidence"]) < CONFIDENCE.index(needed):
        result.update(decision="review_inconclusive",
                      reasons=[f"{outcome['reviewer']} confidence {review['confidence']} is below {needed}"])
    else:
        result.update(decision="approved", approved=True, reasons=["all gates passed and the review approved"])
    return result


def gates_from_manifest(manifest: dict[str, dict[str, Any]], guard: dict[str, Any], *,
                        required_checks: Iterable[str] = (), merge_requested: bool = False,
                        deploy_requested: bool = False,
                        logs: dict[str, bytes] | None = None) -> dict[str, str]:
    """Derive the authoritative gates from the pipeline's evidence manifest and patch guard."""
    def status(name: str) -> str:
        entry = manifest.get(f"E-{name}")
        return "missing" if entry is None else str(entry.get("status"))

    required = set(required_checks)
    problems = list(guard.get("problems") or [])
    tests = ["regression_tests"] + [c for c in ("focused_tests",) if c in required or f"E-{c}" in manifest]
    security_parts = ["patch_guard"] + (["security_audit"] if "security_audit" in required else [])
    integrity = True
    for entry in manifest.values():
        log = entry.get("log")
        if log == "missing" and entry.get("status") == "passed":
            integrity = False  # a pass whose log vanished is not evidence
        elif log not in (None, "missing"):
            digest = str(entry.get("sha256", ""))
            if len(digest) != 64:
                integrity = False
            elif logs is not None and log in logs and hashlib.sha256(logs[log]).hexdigest() != digest:
                integrity = False  # the retained log no longer matches what was recorded
    return {
        "tests": "passed" if all(status(t) == "passed" for t in tests) else "failed",
        "security": "passed" if all(status(s) == "passed" for s in security_parts)
        and not any("credential" in p for p in problems) else "failed",
        "protected_paths": "failed" if any("protected path" in p for p in problems) else "passed",
        "merge_deploy_restrictions": "failed" if merge_requested or deploy_requested else "passed",
        "evidence_integrity": "passed" if manifest and integrity else "failed",
    }


def claude_backend_from_run(execution_file: Path | None, conclusion: str, review_file: Path) -> Backend:
    """Adapt a finished Claude Code action run (workflow step outputs) into a backend.

    A refused subscription credential is ``auth_failed``; any other agent error or a
    missing review file is ``unavailable``. Neither is ever treated as a review.
    """
    from .engineering_pipeline import classify_claude_run

    def backend(_request: dict[str, Any]) -> Any:
        outcome = classify_claude_run(execution_file, conclusion)
        if outcome == "credential_invalid":
            raise BackendAuthFailed("Claude subscription credential was refused before any review")
        if outcome != "ok":
            raise BackendUnavailable("Claude review run did not complete")
        if not Path(review_file).is_file():
            raise BackendUnavailable("Claude produced no review file")
        try:
            return json.loads(Path(review_file).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise BackendUnavailable("Claude review file is unreadable") from exc
    return backend
