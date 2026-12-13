"""End-to-end tests for the `evaluate` stage of the DOI-held-out adjudication kit.

All records here are synthetic engineering fixtures. They exercise the
pipeline's gates; they are not, and must never be reported as, real human
scientific adjudication.
"""
import argparse
import csv
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "scientific_dataset_kit_eval", ROOT / "benchmark/prepare_scientific_adjudication_dataset.py")
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)

QUOTE = "A randomized trial found that intervention X reduced outcome Y by 12%."
FIELDS = mod.REVIEW_FIELDS


def _case(case_id, doi, eid, dataset_type="real_adjudicated"):
    return {
        "case_id": case_id, "doi": doi, "dataset_type": dataset_type,
        "research_question": "Does intervention X reduce outcome Y?",
        "claim_text": "Intervention X reduced outcome Y.",
        "predicted_label": "direct_causal", "confidence": 0.8,
        "relationship_type": "direct_causal",
        "gatekeeper_status": "model_adjudicated_not_expert_validated",
        "gatekeeper_assessment": {"hedging_detected": False, "negation_detected": False,
                                  "reverse_direction_detected": False},
        "evidence_id": eid, "exact_quote": QUOTE, "source_sha256": "a" * 64,
        "page": 4, "section": "results", "char_start": 0, "char_end": len(QUOTE),
        "full_text_available": True, "analysis_scope": "full_text",
    }


def _evidence(eid, doi):
    return {"evidence_id": eid, "doi": doi, "text": QUOTE, "source_sha256": "a" * 64,
            "document_sha256": "a" * 64, "page": 4, "section": "results"}


def _jsonl(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _review(case_id, reviewer, label="direct_causal", conflict="none", **over):
    row = {"case_id": case_id, "reviewer_id": reviewer, "label": label,
           "confidence_0_to_1": "0.8", "rationale": "Randomized design; effect stated.",
           "qualified_expert": "yes", "qualification_basis": "PhD epidemiology (attested)",
           "independence_attested": "yes", "conflict_of_interest_declared": "yes",
           "conflict_details": conflict}
    row.update(over)
    return row


def _csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as h:
        w = csv.DictWriter(h, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


@pytest.fixture
def kit(tmp_path):
    cases = [_case(f"case-{i}", f"10.1000/{i}", f"e{i}") for i in range(1, 31)]
    evidence = [_evidence(f"e{i}", f"10.1000/{i}") for i in range(1, 31)]
    paths = {k: tmp_path / v for k, v in {
        "cases": "cases.jsonl", "evidence": "evidence.jsonl", "split": "split.json",
        "reviews": "reviews.csv", "adj": "adjudications.csv", "out": "out",
        "config": "model.json", "prompt": "prompt.txt"}.items()}
    _jsonl(paths["cases"], cases)
    _jsonl(paths["evidence"], evidence)
    paths["config"].write_text('{"temperature": 0}')
    paths["prompt"].write_text("Classify the causal claim.")
    mod.freeze(argparse.Namespace(cases=paths["cases"], evidence=paths["evidence"],
                                  output=paths["split"], salt="eval-e2e-v1"))
    split = json.loads(paths["split"].read_text())
    test_ids = sorted(split["case_ids_by_split"]["test"])
    assert len(test_ids) >= 3, "fixture needs at least three held-out test cases"
    _csv(paths["adj"], [])
    return paths, test_ids


def _evaluate(paths, started=None):
    started = started or (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()
    mod.evaluate(argparse.Namespace(
        cases=paths["cases"], evidence=paths["evidence"], reviews=paths["reviews"],
        adjudications=paths["adj"], split_manifest=paths["split"],
        model_run_started_at=started, model_id="fixture-model",
        model_config=paths["config"], prompt_file=paths["prompt"],
        research_question="Does intervention X reduce outcome Y?",
        code_revision="0" * 40, random_seed=7, output=paths["out"]))
    read = lambda n: json.loads((paths["out"] / n).read_text())
    return read("scientific_evaluation.json"), read("reviewer_adjudication.json"), read("dataset_manifest.json")


def _agreeing_reviews(test_ids):
    return [r for cid in test_ids for r in (_review(cid, "rev-A"), _review(cid, "rev-B"))]


def test_full_two_reviewer_agreement_adjudicates_every_test_case(kit):
    paths, test_ids = kit
    _csv(paths["reviews"], _agreeing_reviews(test_ids))
    result, reviewers, manifest = _evaluate(paths)
    assert result["all_test_cases_adjudicated"] is True
    assert result["test_case_count"] == len(test_ids)
    assert reviewers["unresolved"] == []
    # Declarations must never be presented as verified credentials.
    assert any("not externally verified" in x for x in manifest["limitations"])


def test_disagreement_without_third_reviewer_stays_unresolved_and_blocks_acceptance(kit):
    paths, test_ids = kit
    rows = _agreeing_reviews(test_ids)
    rows[1] = _review(test_ids[0], "rev-B", label="association")
    _csv(paths["reviews"], rows)
    result, reviewers, _ = _evaluate(paths)
    reasons = {u["case_id"]: u["reason"] for u in reviewers["unresolved"]}
    assert reasons[test_ids[0]] == "reviewer_disagreement_requires_adjudication"
    assert result["all_test_cases_adjudicated"] is False
    assert result["scientific_acceptance_eligible"] is False


def test_distinct_third_reviewer_resolves_disagreement_and_counts_in_metrics(kit):
    paths, test_ids = kit
    rows = _agreeing_reviews(test_ids)
    rows[1] = _review(test_ids[0], "rev-B", label="association")
    _csv(paths["reviews"], rows)
    _csv(paths["adj"], [_review(test_ids[0], "rev-C", label="association")])
    result, reviewers, _ = _evaluate(paths)
    by_case = {r["case_id"]: r for r in reviewers["adjudicated"]}
    assert by_case[test_ids[0]]["adjudication_status"] == "adjudicated_by_third_reviewer"
    assert by_case[test_ids[0]]["gold_label"] == "association"
    assert result["all_test_cases_adjudicated"] is True


@pytest.mark.parametrize("third,label,message", [
    ("rev-A", "association", "distinct from both primary reviewers"),
    ("rev-C", "direct_causal", "only permitted for a disagreement"),
])
def test_invalid_third_reviewer_assignment_is_refused(kit, third, label, message):
    paths, test_ids = kit
    rows = _agreeing_reviews(test_ids)
    if message.startswith("distinct"):
        rows[1] = _review(test_ids[0], "rev-B", label="association")
    _csv(paths["reviews"], rows)
    _csv(paths["adj"], [_review(test_ids[0], third, label=label)])
    with pytest.raises(SystemExit, match=message):
        _evaluate(paths)


def test_case_with_single_reviewer_is_incomplete_and_blocks_acceptance(kit):
    paths, test_ids = kit
    rows = [r for r in _agreeing_reviews(test_ids)
            if not (r["case_id"] == test_ids[-1] and r["reviewer_id"] == "rev-B")]
    _csv(paths["reviews"], rows)
    result, reviewers, _ = _evaluate(paths)
    reasons = {u["case_id"]: u["reason"] for u in reviewers["unresolved"]}
    assert reasons[test_ids[-1]] == "fewer_than_two_independent_reviewers"
    assert result["all_test_cases_adjudicated"] is False
    assert result["scientific_acceptance_eligible"] is False


def test_case_with_no_reviews_is_reported_not_silently_dropped(kit):
    paths, test_ids = kit
    rows = [r for r in _agreeing_reviews(test_ids) if r["case_id"] != test_ids[1]]
    _csv(paths["reviews"], rows)
    result, reviewers, _ = _evaluate(paths)
    reasons = {u["case_id"]: u["reason"] for u in reviewers["unresolved"]}
    assert reasons[test_ids[1]] == "no_reviewer_submissions"
    assert result["scientific_acceptance_eligible"] is False


def test_reviewer_disclosing_a_conflict_is_refused_without_echoing_details(kit, capsys):
    paths, test_ids = kit
    rows = _agreeing_reviews(test_ids)
    rows[0] = _review(test_ids[0], "rev-A", conflict="Co-author of the paper; private-detail-xyz")
    _csv(paths["reviews"], rows)
    with pytest.raises(SystemExit) as exc:
        _evaluate(paths)
    assert "disclosed a conflict of interest" in str(exc.value)
    assert "private-detail-xyz" not in str(exc.value) + capsys.readouterr().out


def test_conflicted_third_reviewer_is_refused(kit):
    paths, test_ids = kit
    rows = _agreeing_reviews(test_ids)
    rows[1] = _review(test_ids[0], "rev-B", label="association")
    _csv(paths["reviews"], rows)
    _csv(paths["adj"], [_review(test_ids[0], "rev-C", label="association",
                                conflict="Funded by the trial sponsor")])
    with pytest.raises(SystemExit, match="disclosed a conflict of interest"):
        _evaluate(paths)


def test_coi_declaration_without_content_is_refused(kit):
    paths, test_ids = kit
    rows = _agreeing_reviews(test_ids)
    rows[0] = _review(test_ids[0], "rev-A", conflict="")
    _csv(paths["reviews"], rows)
    with pytest.raises(SystemExit, match="conflict_details must say 'none'"):
        _evaluate(paths)


def test_missing_or_altered_evidence_after_freeze_is_refused(kit):
    paths, test_ids = kit
    _csv(paths["reviews"], _agreeing_reviews(test_ids))
    lines = paths["evidence"].read_text().splitlines(keepends=True)
    paths["evidence"].write_text("".join(lines[1:]))  # one source record removed
    with pytest.raises(SystemExit, match="source snapshot failed"):
        _evaluate(paths)


def test_invalid_provenance_is_refused_at_freeze(tmp_path):
    bad = _case("case-1", "10.1000/1", "e1")
    bad["char_end"] = len(QUOTE) + 25  # offsets no longer match the quotation
    _jsonl(tmp_path / "c.jsonl", [bad])
    _jsonl(tmp_path / "e.jsonl", [_evidence("e1", "10.1000/1")])
    with pytest.raises(SystemExit, match="source provenance failed"):
        mod.freeze(argparse.Namespace(cases=tmp_path / "c.jsonl", evidence=tmp_path / "e.jsonl",
                                      output=tmp_path / "s.json", salt="x"))


def test_evidence_with_wrong_doi_is_refused_at_freeze(tmp_path):
    _jsonl(tmp_path / "c.jsonl", [_case("case-1", "10.1000/1", "e1")])
    _jsonl(tmp_path / "e.jsonl", [_evidence("e1", "10.9999/other")])
    with pytest.raises(SystemExit):
        mod.freeze(argparse.Namespace(cases=tmp_path / "c.jsonl", evidence=tmp_path / "e.jsonl",
                                      output=tmp_path / "s.json", salt="x"))


def test_synthetic_case_in_test_split_is_refused(kit):
    paths, test_ids = kit
    cases = [json.loads(l) for l in paths["cases"].read_text().splitlines()]
    for c in cases:
        if c["case_id"] == test_ids[0]:
            c["dataset_type"] = "synthetic"
    _jsonl(paths["cases"], cases)
    _csv(paths["reviews"], _agreeing_reviews(test_ids))
    with pytest.raises(SystemExit, match="real_adjudicated"):
        _evaluate(paths)


def test_model_run_before_split_freeze_is_refused(kit):
    paths, test_ids = kit
    _csv(paths["reviews"], _agreeing_reviews(test_ids))
    with pytest.raises(SystemExit, match="after the DOI split was frozen"):
        _evaluate(paths, started="2000-01-01T00:00:00+00:00")
