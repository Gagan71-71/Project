"""Mechanics of the LLM-adjudication pipeline. Judge responses here are MOCKS for testing the software;
they are not ChatGPT, Claude or Gemini adjudications."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmark"))
sys.path.insert(0, str(ROOT / "src"))

import adjudication_cases as ac  # noqa: E402
import adjudication_run as run  # noqa: E402
import improvement_loop as il  # noqa: E402
import llm_judge_causal_contradiction as judge  # noqa: E402


def case(cid="CAU-B-01", track="causal", split="development", text=None, **exp):
    expected = {"causal_status": "SUPPORTED", "direction": "decrease", "contradiction_class": None,
                "key_points": ["x"], "critical_traps": ["wrong_direction"]}
    expected.update(exp)
    sources = [{"source_id": "S1", "title": "[Synthetic] Trial of zelvoratide", "design": "randomised controlled trial",
                "text": text or ("Adults with hypertension were randomly assigned to zelvoratide or placebo for 12 weeks. "
                                 "Zelvoratide reduced stroke compared with placebo (risk ratio 0.70, 95% CI 0.55 to 0.89).")}]
    if track == "contradiction":
        sources.append({"source_id": "S2", "title": "[Synthetic] Second trial", "design": "randomised controlled trial",
                        "text": "Adults with hypertension were randomly assigned to zelvoratide or placebo for 12 weeks. "
                                "Zelvoratide increased stroke compared with placebo (risk ratio 1.40, 95% CI 1.10 to 1.80)."})
    return {"case_id": cid, "track": track, "family": "randomised_intervention", "origin": "synthetic_controlled",
            "split": split, "question": "Does zelvoratide reduce stroke?",
            "proposition": {"population": "adults with hypertension", "exposure": "zelvoratide", "comparator": "placebo",
                            "outcome": "stroke", "direction": "decrease"},
            "sources": sources, "expected": expected}


def answer(c, **kw):
    out = {"case_id": c["case_id"], "causal_status": "SUPPORTED", "direction": "decrease",
           "contradiction_class": None if c["track"] == "causal" else "DIRECT_CONTRADICTION",
           "supporting_evidence": [{"source_id": "S1", "quote": "Zelvoratide reduced stroke compared with placebo"}],
           "contradictory_evidence": [], "confidence": "medium", "explanation": "ok"}
    out.update(kw)
    return out


# ------------------------------------------------------------------ cases and manifest

def test_synthetic_cases_cannot_carry_real_looking_identifiers():
    c = case()
    c["sources"][0]["text"] += " See doi 10.1056/NEJMoa123456."
    with pytest.raises(ac.CaseError, match="identifiers"):
        ac.validate_case(c)
    c = case()
    c["sources"][0]["title"] = "Trial of zelvoratide"
    with pytest.raises(ac.CaseError, match=r"\[Synthetic\]"):
        ac.validate_case(c)


def test_real_literature_needs_identifier_and_stores_no_text():
    c = case()
    c.update(origin="real_literature")
    c["sources"] = [{"source_id": "S1", "pmid": "123", "text": "copied abstract"}]
    with pytest.raises(ac.CaseError, match="must not store"):
        ac.validate_case(c)
    c["sources"] = [{"source_id": "S1", "pmid": "123"}]
    ac.validate_case(c)
    assert ac.runnable(c)[0] is False


def test_candidate_input_hides_the_key_and_is_identical_for_everyone():
    c = case()
    shown = ac.candidate_input(c)
    assert "expected" not in shown and "family" not in json.dumps(shown) and "origin" not in shown
    assert ac.candidate_prompt(c) == ac.candidate_prompt(json.loads(json.dumps(c)))


def test_manifest_detects_changed_cases(tmp_path):
    cases = [case("CAU-B-01"), case("CAU-B-02", split="holdout")]
    m = ac.freeze_manifest(cases, name="t")
    assert m["counts"]["by_split"] == {"development": 1, "holdout": 1} and ac.check_frozen(m, cases) == []
    cases[1]["expected"]["direction"] = "increase"
    assert ac.check_frozen(m, cases) == ["CAU-B-02"]


# ------------------------------------------------------------------ candidate output

def test_output_parsing_and_provenance_checks():
    c = case()
    raw = "Here you go:\n```json\n" + json.dumps(answer(c, supporting_evidence=[
        {"source_id": "S1", "quote": "zelvoratide reduced   stroke compared with placebo"},
        {"source_id": "S9", "quote": "made up"}, {"source_id": "S1", "quote": "not in the text at all here"}])) + "\n```"
    rec = ac.capture_record(c, "x", raw, model="m")
    assert rec["schema_problems"] == []
    assert rec["provenance"]["valid_locators"] == 1 and rec["provenance"]["fabricated_source_ids"] == ["S9"]
    assert len(rec["provenance"]["mismatched_quotes"]) == 1
    assert ac.capture_record(c, "x", "no json here", model="m")["schema_problems"] == ["no_json"]


def test_key_errors_name_each_critical_mistake():
    c = case(causal_status="ASSOCIATION_ONLY")
    errs = ac.key_errors(c, answer(c, direction="increase"), {"fabricated_source_ids": ["S9"]})
    assert set(errs) == {"fabricated_source", "wrong_direction", "unsupported_causal_upgrade"}
    con = case("CON-B-01", track="contradiction", contradiction_class="HETEROGENEITY", causal_status="CONTEXT_DEPENDENT")
    assert "false_direct_contradiction" in ac.key_errors(con, answer(con), {"fabricated_source_ids": []})
    con2 = case("CON-A-01", track="contradiction", contradiction_class="DIRECT_CONTRADICTION")
    assert "missed_direct_contradiction" in ac.key_errors(con2, answer(con2, contradiction_class="HETEROGENEITY"),
                                                          {"fabricated_source_ids": []})
    null = case(causal_status="INSUFFICIENT_EVIDENCE", direction="no_clear_difference")
    assert "nonsignificance_as_equivalence" in ac.key_errors(null, answer(null, causal_status="REFUTED"), {"fabricated_source_ids": []})


def test_unanswered_cases_count_as_wrong_not_skipped():
    cases = [case("CAU-B-01"), case("CAU-B-02")]
    recs = [ac.capture_record(cases[0], "x", json.dumps(answer(cases[0])), model="m"),
            ac.capture_record(cases[1], "x", "garbage", model="m")]
    s = ac.score_constructed(cases, recs)["candidates"]["x"]
    assert s["metrics"]["status"] == {"k": 1, "n": 2, "rate": 0.5}
    assert s["metrics"]["answered"]["k"] == 1


# ------------------------------------------------------------------ judge harness

def subs():
    c = case()
    return [{"case_id": c["case_id"], "task": "causal_evidence", "proposition": c["proposition"],
             "source_bundle": {"sources": c["sources"]},
             "candidates": {"formidable": {**answer(c), "explanation": "Formidable says so.", "_formidable": {"x": 1}},
                            "chatgpt": answer(c, explanation="As ChatGPT, I think yes."),
                            "claude": answer(c), "gemini": answer(c)}}]


def mock(key, judge_name, alias, score=4, **kw):
    row = {"case_id": "CAU-B-01", "judge": judge_name, "candidate_alias": alias,
           "scores": {k: score for k in judge.REQUIRED}, "critical_errors": [], "rationale": "mock"}
    row.update(kw)
    return row


def test_packets_redact_identity_and_keep_the_transformation_record():
    manifest, key, packets = judge.build_packets(subs(), 3)
    blob = json.dumps(packets)
    for word in ("Formidable", "ChatGPT", "_formidable"):
        assert word not in blob
    assert key["sanitisation"]["formidable"] if "formidable" in key["sanitisation"] else key["sanitisation"]["CAU-B-01"]
    assert manifest["eligible_judges"]["formidable"] == ["chatgpt", "claude", "gemini"]
    assert manifest["eligible_judges"]["claude"] == ["chatgpt", "gemini"]
    assert packets["claude"][0]["rubric_version"] == judge.RUBRIC_VERSION


def test_aliases_are_shuffled_per_judge():
    orders = set()
    for seed in range(6):
        _, key, _ = judge.build_packets(subs(), seed)
        orders.add(tuple(key["mapping"]["CAU-B-01"]["chatgpt"].values()))
    assert len(orders) > 1


def test_unknown_critical_error_and_bad_reject_flag_are_rejected():
    _, key, _ = judge.build_packets(subs(), 3)
    alias = next(a for a, n in key["mapping"]["CAU-B-01"]["chatgpt"].items() if n == "formidable")
    with pytest.raises(ValueError, match="unknown critical errors"):
        judge.validate_judgement(mock(key, "chatgpt", alias, critical_errors=["vibes"]), key)
    with pytest.raises(ValueError, match="reject"):
        judge.validate_judgement(mock(key, "chatgpt", alias, reject="yes"), key)


def _alias(key, j, name):
    return next(a for a, n in key["mapping"]["CAU-B-01"][j].items() if n == name)


def test_one_judge_is_insufficient_and_listed_as_outstanding():
    manifest, key, _ = judge.build_packets(subs(), 3)
    rep = judge.score_report(manifest, key, [mock(key, "claude", _alias(key, "claude", "formidable"))])
    row = next(m for m in rep["incomplete_candidate_cases"] if m["candidate"] == "formidable")
    assert row["status"] == "INSUFFICIENT_JUDGES" and row["outstanding"] == ["chatgpt", "gemini"]
    assert rep["status"] == "INCOMPLETE" and "formidable" not in rep["summary"]


def test_disagreement_is_flagged_not_averaged_away():
    manifest, key, _ = judge.build_packets(subs(), 3)
    rows = [mock(key, "chatgpt", _alias(key, "chatgpt", "formidable"), score=5),
            mock(key, "gemini", _alias(key, "gemini", "formidable"), score=2, critical_errors=["wrong_direction"])]
    rep = judge.score_report(manifest, key, rows)
    r = rep["case_results"]["formidable"][0]
    assert r["status"] == "JUDGE_DISAGREEMENT" and r["score_spread"]["calibration"]["range"] == 3
    assert rep["judge_disagreements"][0]["critical_error_disagreement"] == ["wrong_direction"]


def test_critical_errors_outrank_a_higher_average():
    manifest, key, _ = judge.build_packets(subs(), 3)
    rows = []
    for j in ("chatgpt", "gemini"):
        rows.append(mock(key, j, _alias(key, j, "formidable"), score=3))
        rows.append(mock(key, j, _alias(key, j, "claude"), score=5, critical_errors=["fabricated_source"], reject=True))
    rep = judge.score_report(manifest, key, rows)
    assert rep["ranking_critical_errors_first"][0] == "formidable"
    assert rep["summary"]["claude"]["cases_rejected_by_majority"] == 1


# ------------------------------------------------------------------ improvement loop

def scores_for(ok_dev, ok_hold, err=False):
    pc = [{"case_id": "a", "family": "f", "split": "development", "status_ok": ok_dev, "direction_ok": True,
           "class_ok": None, "critical_errors": ["wrong_direction"] if err else []},
          {"case_id": "b", "family": "f", "split": "holdout", "status_ok": ok_hold, "direction_ok": True,
           "class_ok": None, "critical_errors": []}]
    return {"candidates": {"formidable": {"per_case": pc}}}


def test_ledger_baseline_is_immutable_and_holdout_is_one_look(tmp_path):
    led = il.Ledger(tmp_path / "ledger.jsonl")
    base = scores_for(False, False)
    led.record_baseline("formidable", base, commit="c0", manifest_sha256="m")
    with pytest.raises(RuntimeError, match="immutable"):
        led.record_baseline("formidable", base, commit="c0", manifest_sha256="m")
    with pytest.raises(RuntimeError, match="frozen"):
        led.record_holdout("e1", base, "formidable", base)
    e = led.record_experiment("e1", hypothesis={"failure": "status_wrong"}, config={"x": 1},
                              scores=scores_for(True, True), candidate="formidable", commit="c1")
    assert e["verdict"]["keep"] is True
    h = led.record_holdout("e1", scores_for(True, True), "formidable", base)
    assert h["generalises"] is True
    with pytest.raises(RuntimeError, match="second look"):
        led.record_holdout("e1", scores_for(True, True), "formidable", base)
    assert il.Ledger(tmp_path / "ledger.jsonl").baseline()["commit"] == "c0"


def test_new_critical_error_blocks_an_otherwise_better_change(tmp_path):
    led = il.Ledger(tmp_path / "l.jsonl")
    led.record_baseline("formidable", scores_for(False, False), commit="c0", manifest_sha256="m")
    e = led.record_experiment("e1", hypothesis={}, config={}, scores=scores_for(True, True, err=True),
                              candidate="formidable", commit="c1")
    assert e["verdict"]["keep"] is False and e["verdict"]["new_critical_errors"] == {"wrong_direction": 1}


def test_stopping_rules(tmp_path):
    led = il.Ledger(tmp_path / "l.jsonl")
    led.record_baseline("formidable", scores_for(True, True), commit="c0", manifest_sha256="m")
    for i in range(3):
        led.record_experiment(f"e{i}", hypothesis={}, config={"i": i}, scores=scores_for(True, True),
                              candidate="formidable", commit="c")
    assert led.stop_reason() == "no_improvement_in_last_3"
    assert led.stop_reason(budget=3) == "budget_exhausted"
    assert led.stop_reason(gates_met=True) == "gates_met"


def test_hypotheses_come_from_development_failures_only():
    s = scores_for(False, False, err=True)
    hyp = il.hypotheses(s, "formidable")
    assert {h["failure"] for h in hyp} == {"wrong_direction", "status_wrong"}
    assert all(h["cases"] == ["a"] for h in hyp) and hyp[0]["pairings"]


# ------------------------------------------------------------------ end to end (deterministic, mock judges)

def test_end_to_end_with_real_formidable_and_mock_judges(tmp_path):
    cases = [case("CAU-B-01"), case("CON-A-01", track="contradiction", contradiction_class="DIRECT_CONTRADICTION",
                                    causal_status="CONTEXT_DEPENDENT", direction="unclear")]
    cfile = tmp_path / "cases.jsonl"
    cfile.write_text("".join(json.dumps(c) + "\n" for c in cases))
    common = ["--cases", str(cfile), "--manifest", str(tmp_path / "manifest.json"), "--run", str(tmp_path / "run")]
    run.main(common + ["freeze"])
    run.main(common + ["run-local"])
    answers = tmp_path / "claude_answers.jsonl"
    answers.write_text(json.dumps({"case_id": "CAU-B-01", "raw_output": json.dumps(answer(cases[0])), "model": "mock"}) + "\n")
    run.main(common + ["import", "--candidate", "claude", "--answers", str(answers)])
    recs = {(r["candidate"], r["case_id"]): r for r in run._records(tmp_path / "run")}
    assert recs[("claude", "CON-A-01")]["status"] == "BLOCKED_EXTERNAL_ACCESS"
    assert recs[("formidable", "CAU-B-01")]["components_invoked"][0] == "collection_analysis.analyse_collection"
    run.main(common + ["packets"])
    jdir = tmp_path / "run" / "judging"
    key = json.loads((jdir / "SEALED_KEY_DO_NOT_SEND.json").read_text())
    rows = [mock(key, j, a, score=4) for j in ("chatgpt", "gemini") for a in key["mapping"]["CAU-B-01"][j]]
    (jdir / "judgements.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    run.main(common + ["report"])
    rep = json.loads((tmp_path / "run" / "report.json").read_text())
    assert rep["llm_panel"]["evidence_class"] == "LLM_JUDGED" and rep["constructed_key"]["evidence_class"] == "CONSTRUCTED_KEY"
    assert rep["candidate_run_status"]["claude"] == {"ok": 1, "BLOCKED_EXTERNAL_ACCESS": 1}
    with pytest.raises(FileExistsError):
        run.main(common + ["report"])
