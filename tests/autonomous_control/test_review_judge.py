"""Judge chain: Claude -> Ollama -> review_unavailable; deterministic gates are authoritative."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import review_judge as rj  # noqa: E402

GOOD_GATES = {g: "passed" for g in rj.AUTHORITATIVE_GATES}


def request():
    return rj.build_request(task_id="ENG-0123456789ab", source_sha="a" * 40, patch_sha256="b" * 64,
                            acceptance_criteria=["works"], evidence_ids=["E-regression_tests", "E-patch_guard"],
                            changed_files=["src/x.py"])


def review(req, reviewer="claude", decision="approve", confidence="high", rating="pass", **dim_over):
    dims = {d: {"rating": rating, "rationale": f"{d} checked", "evidence_refs": ["E-regression_tests"]}
            for d in rj.DIMENSIONS}
    dims.update(dim_over)
    return {"schema_version": 1, "reviewer": reviewer, "request_sha256": req["request_sha256"],
            "decision": decision, "confidence": confidence, "dimensions": dims,
            "summary": "Patch meets the criteria with evidence."}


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
    out = rj.run_review(req, [("claude", auth_failed), ("ollama", lambda r: review(r, reviewer="ollama"))])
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


def test_invalid_reviews_fall_through_and_bindings_are_checked():
    req = request()
    wrong_request = dict(review(req), request_sha256="0" * 64)
    impostor = review(req, reviewer="claude")                     # returned by the Ollama backend
    missing_dim = review(req)
    del missing_dim["dimensions"]["security"]
    bad_ref = review(req, security={"rating": "pass", "rationale": "ok", "evidence_refs": ["E-made-up"]})
    unbacked = review(req, coverage={"rating": "pass", "rationale": "ok", "evidence_refs": []})
    for raw, backend in [(wrong_request, "claude"), (impostor, "ollama"), (missing_dim, "claude"),
                         (bad_ref, "claude"), (unbacked, "claude")]:
        out = rj.run_review(req, [(backend, lambda r, raw=raw: raw)])
        assert out["status"] == rj.REVIEW_UNAVAILABLE and out["attempts"][0]["status"] == "invalid"


def test_review_outcomes_map_to_strict_decisions():
    req = request()
    def decide(raw, reviewer="claude"):
        return rj.final_decision(GOOD_GATES, rj.run_review(req, [(reviewer, lambda r: raw)]))["decision"]
    assert decide(review(req, decision="reject")) == "rejected"
    assert decide(review(req, regression_risk={"rating": "fail", "rationale": "x",
                                               "evidence_refs": []})) == "rejected"
    assert decide(review(req, coverage={"rating": "concern", "rationale": "x", "evidence_refs": []})) == \
        "changes_required"
    assert decide(review(req, decision="request_changes")) == "changes_required"
    assert decide(review(req, confidence="low")) == "review_inconclusive"
    assert decide(review(req, reviewer="ollama", confidence="medium"), "ollama") == "review_inconclusive"


def test_every_assessment_dimension_is_required():
    assert set(rj.DIMENSIONS) == {"requirements_compliance", "evidence_sufficiency", "patch_correctness",
                                  "security", "regression_risk", "coverage", "architecture",
                                  "root_cause_addressed"}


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
