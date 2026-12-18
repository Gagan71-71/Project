import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmark"))
import llm_judge_causal_contradiction as harness


def submissions():
    return [{
        "case_id": "c-1", "task": "causal_evidence",
        "source_bundle": {"paper": "synthetic fixture", "quote": "Treatment lowered risk."},
        "proposition": {"exposure": "treatment", "outcome": "risk", "direction": "decrease"},
        "candidates": {
            "formidable": {"label": "support", "direction": "decrease"},
            "chatgpt": {"label": "support", "direction": "decrease"},
            "claude": {"label": "support", "direction": "decrease"},
            "gemini": {"label": "support", "direction": "decrease"},
        },
    }]


def test_packets_are_blinded_and_self_judging_is_excluded():
    manifest, key, packets = harness.build_packets(submissions(), 7)
    assert manifest["evidence_class"] == "LLM_JUDGED"
    for judge in harness.JUDGES:
        aliases = key["mapping"]["c-1"][judge]
        assert judge not in aliases.values()
        assert len(packets[judge][0]["candidates"]) == 3


def test_judgement_schema_rejects_self_judging_and_bad_scores():
    manifest, key, _ = harness.build_packets(submissions(), 7)
    with pytest.raises(ValueError, match="unknown alias or attempted self-judging"):
        harness.validate_judgement({
            "case_id": "c-1", "judge": "chatgpt", "candidate_alias": "system_Z",
            "scores": {k: 3 for k in harness.REQUIRED}
        }, key)


def test_score_report_requires_two_judges_per_candidate():
    manifest, key, _ = harness.build_packets(submissions(), 7)
    rows = []
    for judge in ("chatgpt", "claude", "gemini"):
        for alias, candidate in key["mapping"]["c-1"][judge].items():
            rows.append({
                "case_id": "c-1", "judge": judge, "candidate_alias": alias,
                "scores": {k: 4 for k in harness.REQUIRED},
                "critical_errors": [], "strengths": ["grounded"], "failure_modes": [],
                "pairing_hypotheses": [], "rationale": "The output follows the cited passage."
            })
    report = harness.score_report(manifest, key, rows)
    assert report["evidence_class"] == "LLM_JUDGED"
    assert all(v["cases_scored"] == 1 for v in report["summary"].values())
    assert not report["incomplete_candidate_cases"]


def test_duplicate_judge_vote_is_rejected():
    manifest, key, _ = harness.build_packets(submissions(), 7)
    alias = next(iter(key["mapping"]["c-1"]["chatgpt"]))
    row = {"case_id": "c-1", "judge": "chatgpt", "candidate_alias": alias,
           "scores": {k: 3 for k in harness.REQUIRED}}
    with pytest.raises(ValueError, match="duplicate judgement"):
        harness.score_report(manifest, key, [row, row])


def test_submissions_require_same_case_and_candidate_contract():
    rows = submissions()
    rows[0]["candidates"] = {"formidable": {"answer": "only"}}
    with pytest.raises(ValueError, match="at least two candidate systems"):
        harness.validate_submissions(rows)
