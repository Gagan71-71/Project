import importlib.util
from pathlib import Path

from sycophancy_search.ai_appraisal import CONCERNS, appraise

PAGES = [{"page": 1, "text": "Earlier detectors ran with default settings."}]


class Fake:
    def __init__(self, **row):
        self.row = row

    def complete_json(self, system, payload):
        return {"findings": {c: self.row for c in CONCERNS}}


def one(pages=PAGES, **row):
    return appraise(Fake(**row), pages, "q")["findings"]["comparator_validity"]


def test_flag_follows_severity_and_relevance():
    assert one(severity="serious", affects_question=False)["flag"]
    assert one(severity="some_concerns", affects_question=True)["flag"]
    assert not one(severity="some_concerns", affects_question=False)["flag"]
    assert not one(severity="low")["flag"]


def test_unmatched_quote_is_kept_and_marked():
    row = one(severity="serious", page=1, quote="not in the paper")
    assert row["flag"] and not row["quote_verified"]
    assert one(severity="serious", page=1, quote="ran with default settings")["quote_verified"]


def test_bad_answer_or_unread_pages_never_clear_a_paper():
    assert one(severity="fine")["severity"] == "not_checked"
    long = PAGES + [{"page": 2, "text": "x" * 200_000}]
    assert one(pages=long, severity="low")["severity"] == "not_checked"


def test_scorer_counts_misses():
    path = Path(__file__).parents[1] / "benchmark/ai_appraisal/evaluate.py"
    spec = importlib.util.spec_from_file_location("ai_eval", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    case = {"id": "c", "question": "q", "pages": PAGES, "flawed": {c: True for c in CONCERNS}}
    out = module.score(Fake(severity="low"), [case])
    assert out["missed"] == 3 and out["recall"] == 0
