from __future__ import annotations

import copy
import hashlib

import pytest

from autonomous_control.repair_policy import (
    authorize_publication, evaluate_repair_candidate, validate_independent_review,
)

SHA = "a" * 40
PATCH = hashlib.sha256(b"example patch").hexdigest()
EVENT = {
    "schema_version": 1, "event_id": "Gagan71-71/Project:42:1",
    "source_event": "workflow_run", "repository": "Gagan71-71/Project",
    "workflow_name": "Causal Engine Autonomous QA",
    "workflow_path": ".github/workflows/causal-engine-autonomous-qa.yml",
    "run_id": 42, "run_attempt": 1, "status": "completed", "conclusion": "failure",
    "head_branch": "feature/example", "head_sha": SHA,
    "html_url": "https://github.com/Gagan71-71/Project/actions/runs/42",
    "completed_at": "2026-12-14T12:00:00Z",
}
EVIDENCE = [{"evidence_id": "LOG-0001", "source": "failed_job_log",
             "line_number": 10, "text": "FAILED tests/test_example.py::test_example"}]
DIAGNOSIS = {
    "status": "ok", "event_id": EVENT["event_id"], "source_sha": SHA,
    "repair_authorized": False,
    "models": {
        "triage": {"status": "ok", "model": "engineering-triage:v4", "model_digest": "d" * 64, "result": {
            "classification": "application_error", "severity": "medium",
            "root_cause_status": "unverified", "supporting_evidence": ["LOG-0001"],
        }},
        "rca": {"status": "ok", "model": "engineering-rca:v1", "model_digest": "e" * 64, "result": {
            "primary_hypothesis": "Incorrect branch condition",
            "causal_mechanism": "The condition rejects valid input.",
            "confidence": "high", "root_cause_status": "unverified",
            "verification_plan": ["Reproduce test", "Add regression assertion"],
            "supporting_evidence": ["LOG-0001"],
        }},
    },
}


def candidate():
    return evaluate_repair_candidate(EVENT, DIAGNOSIS, EVIDENCE)


def review():
    return {
        "schema_version": 1, "event_id": EVENT["event_id"], "source_sha": SHA,
        "patch_sha256": PATCH, "decision": "approve", "confidence": "high",
        "risk": "low", "evidence_ids": ["LOG-0001"],
        "rationale": "The minimal patch addresses the evidenced cause.",
        "reviewed_files": ["src/example.py", "tests/test_example.py"],
    }


def verification():
    return {
        "event_id": EVENT["event_id"], "source_sha": SHA, "patch_sha256": PATCH,
        "reproduction": "passed", "focused_tests": "passed", "full_regression": "passed",
        "security_audit": "passed", "package_build": "passed", "diff_check": "passed",
        "test_inventory_preserved": True, "no_new_skips_or_xfails": True,
        "no_assertions_removed": True,
    }


def test_ollama_is_advisory_and_can_only_nominate_candidate():
    result = candidate()
    assert result["eligible"] is True
    assert result["status"] == "eligible_for_independent_review"
    assert result["repair_authorized"] is False


@pytest.mark.parametrize("change", [
    {"status": "partial"}, {"repair_authorized": True},
    {"source_sha": "b" * 40},
])
def test_candidate_fails_closed_on_incomplete_or_mismatched_diagnosis(change):
    diagnosis = copy.deepcopy(DIAGNOSIS)
    diagnosis.update(change)
    assert candidate_with(diagnosis)["eligible"] is False


def candidate_with(diagnosis):
    return evaluate_repair_candidate(EVENT, diagnosis, EVIDENCE)


def test_candidate_rejects_nonrepairable_and_critical_failures():
    diagnosis = copy.deepcopy(DIAGNOSIS)
    diagnosis["models"]["triage"]["result"]["classification"] = "security_failure"
    assert candidate_with(diagnosis)["eligible"] is False
    diagnosis = copy.deepcopy(DIAGNOSIS)
    diagnosis["models"]["triage"]["result"]["severity"] = "critical"
    assert candidate_with(diagnosis)["eligible"] is False


def test_candidate_rejects_weak_rca_and_missing_evidence():
    diagnosis = copy.deepcopy(DIAGNOSIS)
    diagnosis["models"]["rca"]["result"]["confidence"] = "low"
    assert candidate_with(diagnosis)["eligible"] is False
    diagnosis = copy.deepcopy(DIAGNOSIS)
    diagnosis["models"]["rca"]["result"]["supporting_evidence"] = ["LOG-9999"]
    assert candidate_with(diagnosis)["eligible"] is False


def test_candidate_rejects_wrong_workflow_and_repair_loop():
    event = dict(EVENT, workflow_path=".github/workflows/other.yml")
    assert evaluate_repair_candidate(event, DIAGNOSIS, EVIDENCE)["eligible"] is False
    event = dict(EVENT, head_branch="repair/claude-loop")
    assert evaluate_repair_candidate(event, DIAGNOSIS, EVIDENCE)["eligible"] is False


def test_independent_review_requires_exact_patch_and_file_coverage():
    checked = validate_independent_review(
        review(), event_id=EVENT["event_id"], source_sha=SHA, patch_sha256=PATCH,
        evidence_ids={"LOG-0001"}, changed_files=["src/example.py", "tests/test_example.py"],
    )
    assert checked["approved"] is True
    bad = review()
    bad["patch_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="digest mismatch"):
        validate_independent_review(
            bad, event_id=EVENT["event_id"], source_sha=SHA, patch_sha256=PATCH,
            evidence_ids={"LOG-0001"}, changed_files=["src/example.py", "tests/test_example.py"],
        )


@pytest.mark.parametrize("decision,risk,confidence", [
    ("reject", "low", "high"), ("approve", "high", "high"),
    ("approve", "critical", "high"), ("approve", "low", "medium"),
])
def test_independent_review_does_not_approve_rejected_high_risk_or_low_confidence(decision, risk, confidence):
    value = review()
    value.update(decision=decision, risk=risk, confidence=confidence)
    checked = validate_independent_review(
        value, event_id=EVENT["event_id"], source_sha=SHA, patch_sha256=PATCH,
        evidence_ids={"LOG-0001"}, changed_files=["src/example.py", "tests/test_example.py"],
    )
    assert checked["approved"] is False


def test_independent_review_rejects_protected_files_and_unknown_evidence():
    value = review()
    value["reviewed_files"] = [".github/workflows/ci.yml", "tests/test_example.py"]
    with pytest.raises(ValueError, match="protected"):
        validate_independent_review(
            value, event_id=EVENT["event_id"], source_sha=SHA, patch_sha256=PATCH,
            evidence_ids={"LOG-0001"}, changed_files=value["reviewed_files"],
        )
    value = review()
    value["evidence_ids"] = ["LOG-9999"]
    with pytest.raises(ValueError, match="unknown evidence"):
        validate_independent_review(
            value, event_id=EVENT["event_id"], source_sha=SHA, patch_sha256=PATCH,
            evidence_ids={"LOG-0001"}, changed_files=["src/example.py", "tests/test_example.py"],
        )


def test_publication_requires_every_independent_gate_and_exact_digest():
    gate = candidate()
    checked_review = validate_independent_review(
        review(), event_id=EVENT["event_id"], source_sha=SHA, patch_sha256=PATCH,
        evidence_ids={"LOG-0001"}, changed_files=["src/example.py", "tests/test_example.py"],
    )
    result = authorize_publication(
        gate, checked_review, verification(), expected_event_id=EVENT["event_id"],
        expected_source_sha=SHA, expected_patch_sha256=PATCH,
        attempts_for_fingerprint=0, active_repairs_for_branch=0,
    )
    assert result["publish_allowed"] is True
    assert result["merge_authorized"] is False
    assert result["deploy_authorized"] is False


@pytest.mark.parametrize("field,value", [
    ("full_regression", "failed"), ("security_audit", "not_run"),
    ("package_build", "failed"), ("reproduction", "not_reproduced"),
])
def test_publication_fails_closed_when_any_test_gate_does_not_pass(field, value):
    report = verification()
    report[field] = value
    result = authorize_publication(
        candidate(), {"approved": True, "event_id": EVENT["event_id"],
        "source_sha": SHA, "patch_sha256": PATCH}, report,
        expected_event_id=EVENT["event_id"], expected_source_sha=SHA,
        expected_patch_sha256=PATCH, attempts_for_fingerprint=0,
        active_repairs_for_branch=0,
    )
    assert result["publish_allowed"] is False


def test_publication_fails_closed_at_attempt_and_concurrency_limits():
    base = {"approved": True, "event_id": EVENT["event_id"],
            "source_sha": SHA, "patch_sha256": PATCH}
    assert not authorize_publication(
        candidate(), base, verification(), expected_event_id=EVENT["event_id"],
        expected_source_sha=SHA, expected_patch_sha256=PATCH,
        attempts_for_fingerprint=2, active_repairs_for_branch=0,
    )["publish_allowed"]
    assert not authorize_publication(
        candidate(), base, verification(), expected_event_id=EVENT["event_id"],
        expected_source_sha=SHA, expected_patch_sha256=PATCH,
        attempts_for_fingerprint=0, active_repairs_for_branch=1,
    )["publish_allowed"]


def test_publication_gate_binds_exact_patch_digest():
    gate = candidate()
    checked = {"approved": True, "event_id": EVENT["event_id"],
               "source_sha": SHA, "patch_sha256": PATCH}
    result = authorize_publication(
        gate, checked, verification(), expected_event_id=EVENT["event_id"],
        expected_source_sha=SHA, expected_patch_sha256=PATCH,
        attempts_for_fingerprint=0, active_repairs_for_branch=0,
    )
    assert result["publish_allowed"] is True
    assert result["patch_sha256"] == PATCH


def test_publication_gate_preserves_event_and_source_identity():
    result = authorize_publication(
        candidate(), {"approved": True, "event_id": EVENT["event_id"],
        "source_sha": SHA, "patch_sha256": PATCH}, verification(),
        expected_event_id=EVENT["event_id"], expected_source_sha=SHA,
        expected_patch_sha256=PATCH, attempts_for_fingerprint=0,
        active_repairs_for_branch=0,
    )
    assert result["event_id"] == EVENT["event_id"]
    assert result["source_sha"] == SHA


@pytest.mark.parametrize("path", [
    ".github/workflows/ci.yml", "scripts/ops/restart.sh",
    "requirements-dev.txt", "pyproject.toml", "Dockerfile", "docs/design.md",
])
def test_independent_review_rejects_paths_outside_repair_allowlist(path):
    value = review()
    value["reviewed_files"] = [path, "tests/test_example.py"]
    with pytest.raises(ValueError, match="protected"):
        validate_independent_review(
            value, event_id=EVENT["event_id"], source_sha=SHA, patch_sha256=PATCH,
            evidence_ids={"LOG-0001"}, changed_files=value["reviewed_files"],
        )


def test_candidate_requires_both_models_to_cite_real_evidence():
    diagnosis = copy.deepcopy(DIAGNOSIS)
    diagnosis["models"]["rca"]["result"]["supporting_evidence"] = []
    assert evaluate_repair_candidate(EVENT, diagnosis, EVIDENCE)["eligible"] is False
    diagnosis = copy.deepcopy(DIAGNOSIS)
    diagnosis["models"]["triage"]["result"]["supporting_evidence"] = []
    assert evaluate_repair_candidate(EVENT, diagnosis, EVIDENCE)["eligible"] is False


def test_independent_review_must_cite_at_least_one_evidence_id():
    value = review()
    value["evidence_ids"] = []
    with pytest.raises(ValueError, match="non-empty"):
        validate_independent_review(
            value, event_id=EVENT["event_id"], source_sha=SHA, patch_sha256=PATCH,
            evidence_ids={"LOG-0001"}, changed_files=["src/example.py", "tests/test_example.py"],
        )


def test_candidate_accepts_ollama_sha256_prefixed_model_digests():
    diagnosis = copy.deepcopy(DIAGNOSIS)
    diagnosis["models"]["triage"]["model_digest"] = "sha256:" + "d" * 64
    diagnosis["models"]["rca"]["model_digest"] = "sha256:" + "e" * 64
    assert evaluate_repair_candidate(EVENT, diagnosis, EVIDENCE)["eligible"] is True
