import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "benchmark")]

import adjudication_cases as ac  # noqa: E402
import causal_energy_cases as energy  # noqa: E402
import causal_start_setup as start  # noqa: E402


def case(family):
    return next(c for c in energy.cases() if c["family"] == family)


def answer(status):
    return {"causal_status": status, "direction": "decrease"}


def test_energy_cases_pass_the_benchmark_validator(tmp_path):
    path = tmp_path / "energy.jsonl"
    path.write_text("".join(json.dumps(c) + "\n" for c in energy.cases()), encoding="utf-8")
    assert len(ac.load_cases([path])) == 48


def test_firm_verdict_the_rules_do_not_share_is_withheld():
    out = start.cross_check(case("cohort"), answer("SUPPORTED"))
    assert (out["causal_status"], out["direction"]) == ("INSUFFICIENT_EVIDENCE", "unclear")


def test_cross_check_never_raises_a_verdict():
    for status in ("ASSOCIATION_ONLY", "INSUFFICIENT_EVIDENCE", "CONTEXT_DEPENDENT"):
        assert start.cross_check(case("rct_clean"), answer(status))["causal_status"] == status


def test_missing_answer_counts_as_wrong():
    assert start.row(case("cohort"), None) == {"case_id": case("cohort")["case_id"], "family": "cohort",
                                               "domain": "energy", "correct": False, "critical": [], "answered": False}


def test_local_model_answers_are_parsed_without_a_server():
    class Fake:
        def chat(self, messages):
            return 'Here: {"causal_status": "ASSOCIATION_ONLY", "direction": "decrease"}'

    one = case("cohort")
    assert start.ollama_answers([one], "fake", client=Fake())[one["case_id"]]["causal_status"] == "ASSOCIATION_ONLY"
