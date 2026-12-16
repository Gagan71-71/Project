"""RCA contract: required reasoning fields, evidence-backed claims, triage separation."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import rca_contract as rc  # noqa: E402

SHA, REC = "a" * 40, "b" * 64
IDENT = {"event_id": "Gagan71-71/Project:1:1", "source_sha": SHA, "event_record_sha256": REC}
EVIDENCE = [
    {"evidence_id": "LOG-0001", "kind": "log_excerpt", "sha256": "1" * 64},
    {"evidence_id": "LOG-0002", "kind": "log_excerpt", "sha256": "2" * 64},
    {"evidence_id": "EVID-FILE1", "kind": "file_inspection", "sha256": "3" * 64,
     "path": "src/sycophancy_search/scoring.py"},
    {"evidence_id": "EVID-CMD1", "kind": "command_execution", "sha256": "4" * 64,
     "command": "pytest -q tests/test_scoring.py", "exit_code": 1},
]


def triage():
    return {"schema": rc.TRIAGE_SCHEMA, **IDENT, "classification": "product_code_defect", "severity": "medium",
            "evidence_ids": ["LOG-0001"], "summary": "scoring test fails with KeyError"}


def rca(**over):
    report = {
        "schema": rc.RCA_SCHEMA, **IDENT,
        "triage_ref": {"classification": "product_code_defect", "triage_sha256": rc.triage_sha256(triage())},
        "observed_facts": [{"fact": "test_scoring fails with KeyError 'weight'", "evidence_ids": ["LOG-0001"]}],
        "primary_hypothesis": {"statement": "score() reads a renamed key", "evidence_ids": ["LOG-0001", "EVID-FILE1"]},
        "mechanism": "The config key was renamed, so the lookup raises KeyError before scoring.",
        "alternatives": [{"hypothesis": "fixture data is stale", "status": "rejected",
                          "reason": "fixture contains the new key", "evidence_ids": ["LOG-0002"]}],
        "evidence": {"supporting": ["LOG-0001", "EVID-FILE1"], "contradicting": [],
                     "missing": [{"description": "git blame of the rename", "how_to_obtain": "read the commit log"}]},
        "confidence": {"level": "moderate", "rationale": "direct traceback plus code inspection"},
        "verification_plan": [
            {"order": 1, "step": "rerun the failing test on the exact SHA", "expected_observation": "KeyError"},
            {"order": 2, "step": "apply the key fix and rerun", "expected_observation": "test passes"}],
        "recommended_action": {"action": "repair_candidate", "rationale": "small, reproducible product defect"},
        "claims": [{"type": "inspected_file", "target": "src/sycophancy_search/scoring.py",
                    "evidence_id": "EVID-FILE1"},
                   {"type": "ran_command", "target": "pytest -q tests/test_scoring.py", "evidence_id": "EVID-CMD1"}],
    }
    report.update(over)
    return report


def test_complete_rca_validates_against_triage_and_evidence():
    t = rc.validate_triage(triage(), EVIDENCE)
    report = rc.validate_rca(rca(), EVIDENCE, triage=t)
    assert rc.is_repair_candidate(report)


@pytest.mark.parametrize("field", sorted(rc.RCA_KEYS - {"schema"}))
def test_every_reasoning_field_is_required(field):
    broken = rca()
    del broken[field]
    with pytest.raises(rc.RCARejected, match="keys mismatch"):
        rc.validate_rca(broken, EVIDENCE)


def test_triage_and_rca_records_stay_separate():
    with pytest.raises(rc.RCARejected, match="triage fields"):
        rc.validate_rca({**rca(), "classification": "test_defect"}, EVIDENCE)
    with pytest.raises(rc.RCARejected, match="no RCA fields"):
        rc.validate_triage({**triage(), "primary_hypothesis": "x"}, EVIDENCE)
    other = {**triage(), "severity": "high"}
    with pytest.raises(rc.RCARejected, match="does not match"):
        rc.validate_rca(rca(), EVIDENCE, triage=other)
    with pytest.raises(rc.RCARejected, match="different events"):
        moved = {**triage(), "source_sha": "c" * 40}
        rc.validate_rca(rca(triage_ref={"classification": "product_code_defect",
                                        "triage_sha256": rc.triage_sha256(moved)}), EVIDENCE, triage=moved)


def test_claims_of_inspection_or_execution_need_matching_evidence_records():
    no_record = rca(claims=[{"type": "inspected_file", "target": "src/other.py", "evidence_id": "LOG-0001"}])
    with pytest.raises(rc.RCARejected, match="no file_inspection evidence"):
        rc.validate_rca(no_record, EVIDENCE)
    wrong_target = rca(claims=[{"type": "ran_command", "target": "pytest -q", "evidence_id": "EVID-CMD1"}])
    with pytest.raises(rc.RCARejected, match="does not match"):
        rc.validate_rca(wrong_target, EVIDENCE)
    no_exit = copy.deepcopy(EVIDENCE)
    del no_exit[3]["exit_code"]
    with pytest.raises(rc.RCARejected, match="exit code"):
        rc.validate_rca(rca(), no_exit)


@pytest.mark.parametrize("text", [
    "We inspected src/sycophancy_search/cache.py and found the bug.",
    "I ran `pytest -q tests/test_cache.py` and it failed.",
])
def test_free_text_claims_without_evidence_are_rejected(text):
    with pytest.raises(rc.RCARejected, match="without an evidence-backed claim"):
        rc.validate_rca(rca(mechanism=text), EVIDENCE)


def test_backed_free_text_claims_are_accepted():
    text = "We inspected src/sycophancy_search/scoring.py and ran `pytest -q tests/test_scoring.py`."
    rc.validate_rca(rca(mechanism=text), EVIDENCE)


def test_citations_must_exist_and_support_cannot_contradict():
    with pytest.raises(rc.RCARejected, match="unknown evidence"):
        rc.validate_rca(rca(observed_facts=[{"fact": "x", "evidence_ids": ["LOG-9999"]}]), EVIDENCE)
    with pytest.raises(rc.RCARejected, match="at least one evidence"):
        rc.validate_rca(rca(primary_hypothesis={"statement": "x", "evidence_ids": []}), EVIDENCE)
    with pytest.raises(rc.RCARejected, match="both support and contradict"):
        rc.validate_rca(rca(evidence={"supporting": ["LOG-0001"], "contradicting": ["LOG-0001"], "missing": []}),
                        EVIDENCE)


def test_confidence_and_action_rules():
    with pytest.raises(rc.RCARejected, match="high confidence"):
        rc.validate_rca(rca(confidence={"level": "high", "rationale": "sure"}), EVIDENCE)
    rc.validate_rca(rca(confidence={"level": "high", "rationale": "sure"},
                        evidence={"supporting": ["LOG-0001", "EVID-FILE1"], "contradicting": [], "missing": []}),
                    EVIDENCE)
    with pytest.raises(rc.RCARejected, match="moderate or high"):
        rc.validate_rca(rca(confidence={"level": "low", "rationale": "guess"}), EVIDENCE)
    with pytest.raises(rc.RCARejected, match="insufficient confidence"):
        rc.validate_rca(rca(confidence={"level": "insufficient", "rationale": "none"},
                            recommended_action={"action": "fix_configuration", "rationale": "x"}), EVIDENCE)


def test_verification_plan_must_be_ordered():
    plan = [{"order": 2, "step": "b", "expected_observation": "y"},
            {"order": 1, "step": "a", "expected_observation": "x"}]
    with pytest.raises(rc.RCARejected, match="ordered"):
        rc.validate_rca(rca(verification_plan=plan), EVIDENCE)


def test_identity_binds_to_the_exact_sha_and_event_record():
    with pytest.raises(rc.RCARejected, match="40-character"):
        rc.validate_rca(rca(source_sha="main"), EVIDENCE)
    with pytest.raises(rc.RCARejected, match="immutable event"):
        rc.validate_rca(rca(event_record_sha256="nope"), EVIDENCE)


def test_json_schemas_match_the_validator_key_sets():
    schemas = ROOT / "autonomous_control/schemas"
    rca_schema = json.loads((schemas / "rca_report.schema.json").read_text())
    triage_schema = json.loads((schemas / "triage_record.schema.json").read_text())
    assert set(rca_schema["required"]) == rc.RCA_KEYS and rca_schema["additionalProperties"] is False
    assert set(triage_schema["required"]) == rc.TRIAGE_KEYS
    assert not set(triage_schema["properties"]) & (rc.RCA_KEYS - {"schema", "event_id", "source_sha",
                                                                 "event_record_sha256"})
    assert rca_schema["properties"]["confidence"]["properties"]["level"]["enum"] == list(rc.CONFIDENCE_LEVELS)
    assert rca_schema["properties"]["recommended_action"]["properties"]["action"]["enum"] == list(rc.ACTIONS)
