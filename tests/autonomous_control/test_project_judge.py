"""Independent judge controls: false claims, missing evidence, binding, stale heads, readiness."""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import judge_policy as jp  # noqa: E402

BASE, HEAD, PATCH = "a" * 40, "b" * 40, "c" * 64
CRITERIA = ["docs/cli.md exists", "The full pytest regression suite passes on the exact patch."]
MANIFEST = {f"E-{g}": {"status": "passed"} for g in jp.REQUIRED_GATES}


def verdict(**over):
    v = {"schema_version": 1, "task_id": "ENG-0123456789ab", "base_sha": BASE, "patch_sha256": PATCH,
         "verdict": "ready_for_merge", "confidence": "high",
         "criteria": [{"criterion": CRITERIA[0], "satisfied": True, "evidence_refs": ["E-patch_guard"]},
                      {"criterion": CRITERIA[1], "satisfied": True, "evidence_refs": ["E-regression_tests"]}],
         "findings": [], "rejected_claims": [], "reasons": "The docs page exists and the suite passed.",
         "reviewed_files": ["docs/cli.md"], "security_review": "No secrets or permissions touched.",
         "unrelated_impact": False}
    v.update(over)
    return v


def check(v, manifest=None, risk="low", files=("docs/cli.md",)):
    return jp.validate_judge_verdict(v, task_id="ENG-0123456789ab", base_sha=BASE, patch_sha256=PATCH,
                                     changed_files=list(files), acceptance_criteria=CRITERIA,
                                     manifest=manifest or MANIFEST, risk=risk)


def test_well_supported_verdict_is_approved():
    r = check(verdict())
    assert r["approved"] and r["accepted_verdict"] == "ready_for_merge"


def test_claim_citing_failed_evidence_is_rejected():
    manifest = copy.deepcopy(MANIFEST); manifest["E-regression_tests"]["status"] = "failed"
    r = check(verdict(), manifest)
    assert not r["approved"] and r["accepted_verdict"] == "insufficient_evidence"
    assert any("non-passing evidence" in x for x in r["policy_overrides"])


def test_claim_without_evidence_is_rejected():
    v = verdict(); v["criteria"][0]["evidence_refs"] = []
    assert check(v)["accepted_verdict"] == "insufficient_evidence"


def test_invented_evidence_ids_are_rejected_outright():
    v = verdict(); v["criteria"][0]["evidence_refs"] = ["E-made_up"]
    with pytest.raises(jp.JudgeRejected, match="unknown evidence"):
        check(v)


def test_verdict_bound_to_another_patch_or_base_is_rejected():
    with pytest.raises(jp.JudgeRejected):
        check(verdict(patch_sha256="d" * 64))
    with pytest.raises(jp.JudgeRejected):
        check(verdict(base_sha="e" * 40))


def test_judge_must_review_every_changed_file_and_every_criterion():
    with pytest.raises(jp.JudgeRejected, match="changed files"):
        check(verdict(), files=("docs/cli.md", "src/x.py"))
    v = verdict(); v["criteria"] = v["criteria"][:1]
    with pytest.raises(jp.JudgeRejected, match="every acceptance criterion"):
        check(v)
    v = verdict(); v["criteria"][0]["criterion"] = "something easier"
    with pytest.raises(jp.JudgeRejected):
        check(v)


def test_gate_failure_overrides_a_judge_that_ignores_it():
    manifest = copy.deepcopy(MANIFEST); manifest["E-static_checks"]["status"] = "failed"
    assert check(verdict(), manifest)["accepted_verdict"] == "needs_changes"


def test_severe_findings_unsatisfied_criteria_and_unrelated_impact_block_approval():
    v = verdict(findings=[{"severity": "high", "summary": "breaks auth", "evidence_refs": []}])
    assert check(v)["accepted_verdict"] == "needs_changes"
    v = verdict(); v["criteria"][1]["satisfied"] = False
    assert check(v)["accepted_verdict"] == "needs_changes"
    assert check(verdict(unrelated_impact=True))["accepted_verdict"] == "needs_changes"


def test_confidence_and_risk_rules_never_upgrade():
    assert check(verdict(confidence="low"))["accepted_verdict"] == "insufficient_evidence"
    assert check(verdict(confidence="medium"), risk="medium")["accepted_verdict"] == "insufficient_evidence"
    assert check(verdict(), risk="high")["accepted_verdict"] == "human_intervention_required"
    assert check(verdict(verdict="needs_changes"))["accepted_verdict"] == "needs_changes"


def test_malformed_output_is_rejected():
    with pytest.raises(jp.JudgeRejected):
        check({"verdict": "ready_for_merge"})
    with pytest.raises(jp.JudgeRejected):
        check(verdict(reasons="ok"))
    with pytest.raises(jp.JudgeRejected):
        check(verdict(verdict="approve"))


@pytest.mark.parametrize("path", [".github/workflows/x.yml", "autonomous_control/cloud_supervisor.py",
                                  "requirements.txt", "requirements-dev.txt", "pyproject.toml",
                                  "../escape", "/etc/passwd", "keys/id_rsa", "a/server.pem", "CLAUDE.md"])
def test_protected_paths(path):
    assert jp.guard_changed_files([path])


def test_guard_rejects_empty_and_oversized_change_sets():
    assert jp.guard_changed_files([]) == ["the patch changes no files"]
    assert jp.guard_changed_files([f"docs/{i}.md" for i in range(41)])
    assert jp.guard_changed_files(["docs/cli.md", "src/sycophancy_search/cli.py"]) == []


def task(**over):
    t = {"head_sha": HEAD, "patch_sha256": PATCH, "blocker": None,
         "judge": {"approved": True, "accepted_verdict": "ready_for_merge", "patch_sha256": PATCH}}
    t.update(over)
    return t


def run(name, conclusion="success", status="completed", sha=HEAD, created="2026-12-16T03:00:00Z"):
    return {"name": name, "head_sha": sha, "status": status, "conclusion": conclusion, "created_at": created}


PR = {"head": {"sha": HEAD}, "state": "open", "merged": False}
REQ = ["Research Workspace CI", "Browser E2E"]


def test_ready_only_when_required_ci_passes_on_the_judged_head():
    r = jp.evaluate_merge_readiness(task(), PR, [run(REQ[0]), run(REQ[1])], REQ)
    assert r["ready"] and r["head_sha"] == HEAD


def test_new_commit_makes_previous_approval_stale():
    pr = {"head": {"sha": "f" * 40}, "state": "open"}
    r = jp.evaluate_merge_readiness(task(), pr, [run(REQ[0], sha="f" * 40), run(REQ[1], sha="f" * 40)], REQ)
    assert r["stale"] and not r["ready"]


def test_green_ci_on_an_older_sha_does_not_count():
    r = jp.evaluate_merge_readiness(task(), PR, [run(REQ[0], sha="0" * 40), run(REQ[1])], REQ)
    assert r["pending"] and not r["ready"]


def test_failed_or_pending_ci_and_missing_judge_block_readiness():
    r = jp.evaluate_merge_readiness(task(), PR, [run(REQ[0], "failure"), run(REQ[1])], REQ)
    assert not r["ready"] and not r["pending"]
    r = jp.evaluate_merge_readiness(task(), PR, [run(REQ[0], None, "in_progress"), run(REQ[1])], REQ)
    assert r["pending"]
    r = jp.evaluate_merge_readiness(task(judge={"invalidated": True}), PR, [run(REQ[0]), run(REQ[1])], REQ)
    assert not r["ready"]
    # A later re-run that passed wins over an earlier failure on the same SHA.
    r = jp.evaluate_merge_readiness(task(), PR, [run(REQ[0], "failure", created="2026-12-16T01:00:00Z"),
                                                 run(REQ[0]), run(REQ[1])], REQ)
    assert r["ready"]
