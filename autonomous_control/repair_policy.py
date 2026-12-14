"""Deterministic policy gates for autonomous repair.

Ollama outputs are advisory only. This module never executes code, creates refs,
or treats an LLM response as sufficient authorization. Publication requires an
independent Claude review plus a separate credential-free verification result.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from .event_contract import EventContractError, validate_event

POLICY_VERSION = "m1.3-repair-policy-v1"
REPAIRABLE_CLASSIFICATIONS = {"application_error", "test_defect"}
ALLOWED_REPAIR_ROOT_FILES = {"app.py", "api_server.py", "mcp_server.py"}
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _evidence_ids(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "evidence_id" and isinstance(item, str):
                found.add(item)
            else:
                found |= _evidence_ids(item)
    elif isinstance(value, list):
        for item in value:
            found |= _evidence_ids(item)
    elif isinstance(value, str):
        found |= set(re.findall(r"\b(?:LOG|EVID)-[A-Z0-9_-]{1,32}\b", value))
    return found


def _protected(path: str) -> bool:
    return not (
        path.startswith("src/")
        or path.startswith("tests/")
        or path in ALLOWED_REPAIR_ROOT_FILES
    )


def evaluate_repair_candidate(
    event: Any, diagnosis: Any, evidence: Any
) -> dict[str, Any]:
    """Return eligibility for an independent reviewer, never repair authorization."""
    reasons: list[str] = []
    try:
        normalized = validate_event(event)
    except (EventContractError, TypeError, ValueError) as exc:
        return {"policy_version": POLICY_VERSION, "eligible": False,
                "status": "rejected", "reasons": [f"invalid_event:{str(exc)[:160]}"]}

    if normalized["conclusion"] != "failure":
        reasons.append("only deterministic failed runs are repair candidates")
    if normalized["workflow_path"] != ".github/workflows/causal-engine-autonomous-qa.yml":
        reasons.append("workflow is outside the repair allowlist")
    if normalized["head_branch"].startswith("repair/"):
        reasons.append("repair branches cannot trigger another repair")
    if not isinstance(evidence, list) or not evidence:
        reasons.append("bounded diagnostic evidence is missing")
        evidence = []
    if evidence and all(isinstance(item, str) for item in evidence):
        valid_ids = set(evidence)
    else:
        valid_ids = {
            item.get("evidence_id") for item in evidence
            if isinstance(item, dict) and isinstance(item.get("evidence_id"), str)
        }
        if len(valid_ids) != len(evidence):
            reasons.append("evidence IDs are missing or duplicated")

    if not isinstance(diagnosis, dict):
        reasons.append("Ollama diagnosis is missing")
        diagnosis = {}
    if diagnosis.get("status") != "ok":
        reasons.append("both Ollama models must complete successfully")
    if diagnosis.get("event_id") != normalized["event_id"]:
        reasons.append("diagnosis event identity mismatch")
    if diagnosis.get("source_sha") != normalized["head_sha"]:
        reasons.append("diagnosis source SHA mismatch")
    if diagnosis.get("repair_authorized") is not False:
        reasons.append("Ollama must remain advisory and cannot authorize repair")

    models = diagnosis.get("models") if isinstance(diagnosis.get("models"), dict) else {}
    triage = models.get("triage", {})
    rca = models.get("rca", {})
    if not isinstance(triage, dict) or triage.get("status") != "ok":
        reasons.append("triage model did not return a valid result")
    elif triage.get("model") != "engineering-triage:v4":
        reasons.append("triage model identity is not allowlisted")
    elif not isinstance(triage.get("model_digest"), str) or not re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", triage["model_digest"]):
        reasons.append("triage model digest is missing or malformed")
        triage_result = {}
    else:
        triage_result = triage.get("result") if isinstance(triage.get("result"), dict) else {}
    if not isinstance(rca, dict) or rca.get("status") != "ok":
        reasons.append("RCA model did not return a valid result")
    elif rca.get("model") != "engineering-rca:v1":
        reasons.append("RCA model identity is not allowlisted")
    elif not isinstance(rca.get("model_digest"), str) or not re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", rca["model_digest"]):
        reasons.append("RCA model digest is missing or malformed")
        rca_result = {}
    else:
        rca_result = rca.get("result") if isinstance(rca.get("result"), dict) else {}

    if triage_result.get("classification") not in REPAIRABLE_CLASSIFICATIONS:
        reasons.append("failure classification is not eligible for autonomous repair")
    if triage_result.get("severity") == "critical":
        reasons.append("critical-severity failures require escalation")
    if triage_result.get("root_cause_status") == "insufficient_evidence":
        reasons.append("triage reports insufficient root-cause evidence")
    if rca_result.get("confidence") not in {"moderate", "high"}:
        reasons.append("RCA confidence is below the repair-candidate threshold")
    if rca_result.get("root_cause_status") == "insufficient_evidence":
        reasons.append("RCA reports insufficient evidence")
    if not _nonempty_text(rca_result.get("primary_hypothesis")):
        reasons.append("RCA primary hypothesis is missing")
    if not _nonempty_text(rca_result.get("causal_mechanism")):
        reasons.append("RCA causal mechanism is missing")
    if not isinstance(rca_result.get("verification_plan"), list) or not rca_result["verification_plan"] or any(
        not _nonempty_text(step) for step in rca_result["verification_plan"]
    ):
        reasons.append("RCA verification plan is missing or malformed")
    triage_cited = _evidence_ids(triage_result)
    rca_cited = _evidence_ids(rca_result)
    cited = triage_cited | rca_cited
    if not triage_cited:
        reasons.append("triage result does not cite supplied evidence")
    if not rca_cited:
        reasons.append("RCA result does not cite supplied evidence")
    if cited - valid_ids:
        reasons.append("diagnosis cites evidence IDs not supplied to this request")

    return {
        "policy_version": POLICY_VERSION,
        "eligible": not reasons,
        "status": "eligible_for_independent_review" if not reasons else "rejected",
        "event_id": normalized["event_id"],
        "source_sha": normalized["head_sha"],
        "evidence_ids": sorted(valid_ids),
        "reasons": reasons,
        "repair_authorized": False,
    }


def validate_independent_review(
    review: Any, *, event_id: str, source_sha: str, patch_sha256: str,
    evidence_ids: set[str], changed_files: list[str],
) -> dict[str, Any]:
    """Validate a separate Claude review; it still cannot override test gates."""
    required = {
        "schema_version", "event_id", "source_sha", "patch_sha256", "decision",
        "confidence", "risk", "evidence_ids", "rationale", "reviewed_files",
    }
    if not isinstance(review, dict) or set(review) != required:
        raise ValueError("independent review schema mismatch")
    if review["schema_version"] != 1:
        raise ValueError("unsupported independent review schema")
    if review["event_id"] != event_id or review["source_sha"] != source_sha:
        raise ValueError("independent review event or source SHA mismatch")
    if review["patch_sha256"] != patch_sha256 or not SHA256_RE.fullmatch(patch_sha256):
        raise ValueError("independent review patch digest mismatch")
    if review["decision"] not in {"approve", "reject"}:
        raise ValueError("independent review decision is invalid")
    if review["confidence"] not in {"medium", "high"}:
        raise ValueError("independent review confidence is too low")
    if review["risk"] not in {"low", "medium", "high", "critical"}:
        raise ValueError("independent review risk is invalid")
    if not _nonempty_text(review["rationale"]):
        raise ValueError("independent review rationale is required")
    if not isinstance(review["evidence_ids"], list) or not review["evidence_ids"] or any(
        not isinstance(item, str) for item in review["evidence_ids"]
    ):
        raise ValueError("independent review evidence_ids must be a non-empty array of strings")
    if set(review["evidence_ids"]) - evidence_ids:
        raise ValueError("independent review cites unknown evidence")
    if not isinstance(review["reviewed_files"], list) or any(
        not isinstance(path, str) for path in review["reviewed_files"]
    ):
        raise ValueError("independent review reviewed_files must be an array of strings")
    if not isinstance(changed_files, list) or any(
        not isinstance(path, str) for path in changed_files
    ):
        raise ValueError("changed_files must be an array of strings")
    if set(review["reviewed_files"]) != set(changed_files):
        raise ValueError("independent review did not cover the exact patch file set")
    if any(_protected(path) for path in changed_files):
        raise ValueError("patch changes a protected path")
    return {
        "approved": review["decision"] == "approve"
        and review["confidence"] == "high"
        and review["risk"] == "low",
        "decision": review["decision"],
        "event_id": event_id,
        "source_sha": source_sha,
        "patch_sha256": patch_sha256,
        "reviewed_files": sorted(changed_files),
        "rationale": review["rationale"],
    }


def authorize_publication(
    candidate: Any, review_result: Any, verification: Any, *,
    expected_event_id: str, expected_source_sha: str, expected_patch_sha256: str,
    attempts_for_fingerprint: int, active_repairs_for_branch: int,
) -> dict[str, Any]:
    """Final deterministic publication gate; never merges or deploys."""
    reasons: list[str] = []
    if not isinstance(candidate, dict) or candidate.get("eligible") is not True:
        reasons.append("Ollama candidate gate did not pass")
    if not isinstance(review_result, dict) or review_result.get("approved") is not True:
        reasons.append("independent Claude review did not approve at high confidence and low risk")
    for field, expected in (
        ("event_id", expected_event_id), ("source_sha", expected_source_sha),
        ("patch_sha256", expected_patch_sha256),
    ):
        if not isinstance(review_result, dict) or review_result.get(field) != expected:
            reasons.append(f"review_{field}_mismatch")
    if not SHA256_RE.fullmatch(expected_patch_sha256):
        reasons.append("patch digest is malformed")
    if not isinstance(verification, dict):
        reasons.append("independent verification report is missing")
        verification = {}
    if verification.get("event_id") != expected_event_id:
        reasons.append("verification event identity mismatch")
    if verification.get("source_sha") != expected_source_sha:
        reasons.append("verification source SHA mismatch")
    if verification.get("patch_sha256") != expected_patch_sha256:
        reasons.append("verification patch digest mismatch")
    required_passes = (
        "reproduction", "focused_tests", "full_regression",
        "security_audit", "package_build", "diff_check",
    )
    for name in required_passes:
        if verification.get(name) != "passed":
            reasons.append(f"{name} did not pass")
    if verification.get("test_inventory_preserved") is not True:
        reasons.append("test inventory was not preserved")
    if verification.get("no_new_skips_or_xfails") is not True:
        reasons.append("skip/xfail guard did not pass")
    if verification.get("no_assertions_removed") is not True:
        reasons.append("assertion guard did not pass")
    if attempts_for_fingerprint < 0 or attempts_for_fingerprint >= 2:
        reasons.append("maximum two repair attempts per failure fingerprint reached")
    if active_repairs_for_branch != 0:
        reasons.append("another repair is active for this branch")
    return {
        "policy_version": POLICY_VERSION,
        "publish_allowed": not reasons,
        "status": "verified_repair_ready_for_draft_pr" if not reasons else "blocked",
        "event_id": expected_event_id,
        "source_sha": expected_source_sha,
        "patch_sha256": expected_patch_sha256,
        "reasons": reasons,
        "merge_authorized": False,
        "deploy_authorized": False,
    }
