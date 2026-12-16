"""Judge chain: Claude -> Ollama -> review_unavailable; deterministic gates are authoritative.

Every reviewer answers in judge_policy's existing verdict contract."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import judge_policy  # noqa: E402
from autonomous_control import review_judge as rj  # noqa: E402

GOOD_GATES = {g: "passed" for g in rj.AUTHORITATIVE_GATES}


MANIFEST = {f"E-{g}": {"status": "passed"} for g in judge_policy.REQUIRED_GATES}
MANIFEST["E-focused_tests"] = {"status": "failed"}


def request(risk="medium"):
    return rj.build_request(task_id="ENG-0123456789ab", source_sha="a" * 40, patch_sha256="b" * 64,
                            acceptance_criteria=["works", "documented"], manifest=MANIFEST,
                            changed_files=["src/x.py", "docs/x.md"], risk=risk)


def review(req, verdict="ready_for_merge", confidence="high", satisfied=True, refs=("E-regression_tests",),
           **over):
    raw = {"schema_version": 1, "task_id": req["task_id"], "base_sha": req["source_sha"],
           "patch_sha256": req["patch_sha256"], "verdict": verdict, "confidence": confidence,
           "criteria": [{"criterion": c, "satisfied": satisfied, "evidence_refs": list(refs)}
                        for c in req["acceptance_criteria"]],
           "findings": [], "rejected_claims": [],
           "reasons": "Patch meets the criteria; regression evidence is recorded.",
           "reviewed_files": list(req["changed_files"]),
           "security_review": "No credential, network or protected-path change.", "unrelated_impact": False}
    raw.update(over)
    return raw


def unavailable(_req):
    raise rj.BackendUnavailable("not reachable")


def auth_failed(_req):
    raise rj.BackendAuthFailed("401 from subscription OAuth")


def test_claude_review_is_used_when_available():
    req = request()
    out = rj.run_review(req, [("claude", lambda r: review(r)), ("ollama", unavailable)])
    assert out["status"] == "reviewed" and out["reviewer"] == "claude"
    assert rj.final_decision(GOOD_GATES, out)["decision"] == "approved"


def test_claude_auth_failure_is_not_a_review_and_falls_back_to_ollama():
    req = request()
    out = rj.run_review(req, [("claude", auth_failed), ("ollama", lambda r: review(r))])
    assert [a["status"] for a in out["attempts"]] == ["auth_failed", "ok"]
    assert out["reviewer"] == "ollama"
    assert rj.final_decision(GOOD_GATES, out)["approved"] is True


def test_no_reviewer_means_review_unavailable_which_is_never_a_pass():
    req = request()
    out = rj.run_review(req, [("claude", auth_failed), ("ollama", unavailable)])
    assert out["status"] == rj.REVIEW_UNAVAILABLE and out["review"] is None
    decision = rj.final_decision(GOOD_GATES, out)
    assert decision["decision"] == rj.REVIEW_UNAVAILABLE and decision["approved"] is False
    assert rj.run_review(req, [("claude", None), ("ollama", None)])["status"] == rj.REVIEW_UNAVAILABLE


@pytest.mark.parametrize("gate", rj.AUTHORITATIVE_GATES)
@pytest.mark.parametrize("state", ["failed", None])
def test_the_judge_cannot_override_a_failed_or_missing_deterministic_gate(gate, state):
    req = request()
    out = rj.run_review(req, [("claude", lambda r: review(r))])
    gates = dict(GOOD_GATES)
    if state is None:
        del gates[gate]
    else:
        gates[gate] = state
    decision = rj.final_decision(gates, out)
    assert decision["decision"] == "blocked" and not decision["approved"]
    assert decision["merge_authorized"] is False and decision["deploy_authorized"] is False


def test_reviews_are_validated_by_judge_policy_and_invalid_ones_fall_through():
    req = request()
    wrong_patch = review(req, patch_sha256="0" * 64)
    wrong_files = review(req, reviewed_files=["src/x.py"])
    reordered = review(req)
    reordered["criteria"].reverse()
    bad_ref = review(req, refs=("E-made-up",))
    old_schema = {"schema_version": 1, "reviewer": "claude", "request_sha256": req["request_sha256"],
                  "decision": "approve", "confidence": "high", "dimensions": {}, "summary": "looks fine"}
    for raw in (wrong_patch, wrong_files, reordered, bad_ref, old_schema):
        out = rj.run_review(req, [("claude", lambda r, raw=raw: raw)])
        assert out["status"] == rj.REVIEW_UNAVAILABLE and out["attempts"][0]["status"] == "invalid"
    tampered = dict(req, risk="low")                                # altered after the hash was taken
    with pytest.raises(rj.ReviewInvalid):
        rj.validate_review(review(req), tampered, reviewer="claude")


def test_review_outcomes_map_to_strict_decisions():
    req = request()
    def decide(raw, reviewer="claude", r=req):
        return rj.final_decision(GOOD_GATES, rj.run_review(r, [(reviewer, lambda _r: raw)]))["decision"]
    assert decide(review(req)) == "approved"
    assert decide(review(req, verdict="needs_changes", satisfied=False)) == "changes_required"
    assert decide(review(req, verdict="human_intervention_required")) == "human_intervention_required"
    assert decide(review(req, verdict="insufficient_evidence")) == "review_inconclusive"
    # judge_policy makes a "ready" verdict stricter when the evidence does not back it
    assert decide(review(req, refs=())) == "review_inconclusive"
    assert decide(review(req, refs=("E-focused_tests",))) == "review_inconclusive"
    assert decide(review(req, satisfied=False)) == "changes_required"
    assert decide(review(req, findings=[{"severity": "high", "summary": "SQL built from input",
                                         "evidence_refs": []}])) == "changes_required"
    assert decide(review(req, unrelated_impact=True)) == "changes_required"
    assert decide(review(req, confidence="medium")) == "review_inconclusive"     # medium risk needs high
    high = request("high")
    assert decide(review(high), r=high) == "human_intervention_required"        # owner decides high risk
    low = request("low")
    assert decide(review(low, confidence="medium"), r=low) == "approved"          # Claude at low risk
    assert decide(review(low, confidence="medium"), "ollama", r=low) == "review_inconclusive"


def test_a_missing_required_gate_in_the_manifest_downgrades_a_ready_verdict():
    manifest = {k: v for k, v in MANIFEST.items() if k != "E-diff_check"}
    req = rj.build_request(task_id="ENG-0123456789ab", source_sha="a" * 40, patch_sha256="b" * 64,
                           acceptance_criteria=["works"], manifest=manifest, changed_files=["src/x.py"])
    out = rj.run_review(req, [("claude", lambda r: review(r))])
    decision = rj.final_decision(GOOD_GATES, out)
    assert decision["decision"] == "changes_required" and not decision["approved"]
    assert any("diff_check" in reason for reason in decision["reasons"])


def test_there_is_one_verdict_contract():
    """review_judge adds no schema of its own: requests advertise judge_policy's keys."""
    assert request()["verdict_contract"] == sorted(judge_policy.JUDGE_KEYS)
    assert not hasattr(rj, "DIMENSIONS") and not hasattr(rj, "REVIEW_KEYS")


def test_gates_from_manifest_are_deterministic_and_check_log_integrity():
    log = b"542 passed"
    manifest = {"E-patch_guard": {"status": "passed"},
                "E-regression_tests": {"status": "passed", "log": "regression.log",
                                       "sha256": hashlib.sha256(log).hexdigest()}}
    guard = {"problems": []}
    assert rj.gates_from_manifest(manifest, guard, logs={"regression.log": log}) == GOOD_GATES
    assert rj.gates_from_manifest(manifest, guard, logs={"regression.log": b"tampered"})["evidence_integrity"] \
        == "failed"
    assert rj.gates_from_manifest(manifest, {"problems": ["protected path changed: .github/x"]})[
        "protected_paths"] == "failed"
    assert rj.gates_from_manifest(manifest, guard, required_checks=["security_audit"])["security"] == "failed"
    assert rj.gates_from_manifest(manifest, guard, merge_requested=True)["merge_deploy_restrictions"] == "failed"
    failing = dict(manifest, **{"E-regression_tests": {"status": "failed", "log": "r", "sha256": "c" * 64}})
    assert rj.gates_from_manifest(failing, guard)["tests"] == "failed"
    assert rj.gates_from_manifest({}, guard)["evidence_integrity"] == "failed"


def test_claude_backend_from_a_workflow_run(tmp_path):
    req = request()
    review_file = tmp_path / "review.json"
    review_file.write_text(json.dumps(review(req)))
    refused = tmp_path / "exec-refused.json"
    refused.write_text(json.dumps([{"type": "result", "is_error": True, "num_turns": 1}]))
    out = rj.run_review(req, [("claude", rj.claude_backend_from_run(refused, "failure", review_file)),
                              ("ollama", None)])
    assert out["attempts"][0]["status"] == "auth_failed" and out["status"] == rj.REVIEW_UNAVAILABLE
    ok = rj.run_review(req, [("claude", rj.claude_backend_from_run(None, "success", review_file))])
    assert ok["status"] == "reviewed"
    gone = rj.run_review(req, [("claude", rj.claude_backend_from_run(None, "success", tmp_path / "nope.json"))])
    assert gone["attempts"][0]["status"] == "unavailable"
