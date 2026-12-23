"""Whole-paper causal reading, paper ranking and the LLM re-ranker's verification floor."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sycophancy_search import causal_paper_ranking as cr  # noqa: E402

PROP = {"population": "adults with hypertension", "exposure": "zelvoratide", "comparator": "placebo", "outcome": "stroke",
        "direction": "decrease"}
RCT = {"id": "RCT", "title": "Zelvoratide and stroke", "design": "double-blind randomised controlled trial",
       "abstract": ("We randomised 9,000 adults with hypertension to zelvoratide or placebo for 4 years. Stroke occurred in "
                    "2.1% and 3.0% (hazard ratio 0.70, 95% CI 0.58 to 0.84). Allocation was concealed and analysis was by "
                    "intention to treat. All-cause mortality did not differ "
                    "(hazard ratio 0.97, 95% CI 0.85 to 1.11).")}
COHORT = {"id": "COH", "title": "Zelvoratide use and stroke", "design": "prospective cohort",
          "abstract": ("We followed 40,000 adults with hypertension for 8 years. Zelvoratide users had fewer strokes than "
                       "non-users (hazard ratio 0.80, 95% CI 0.70 to 0.92).")}
KIDS = {"id": "KIDS", "title": "Zelvoratide in children", "design": "randomised controlled trial",
        "abstract": ("We randomised 300 children aged 6 to 11 with hypertension to zelvoratide or placebo. Stroke "
                     "hazard ratio was 0.50 (95% CI 0.30 to 0.83).")}


class Fake:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def complete_json(self, system, payload):
        self.calls.append(payload)
        return self.answer


def test_every_result_sentence_is_read_and_scored():
    prof = cr.paper_causal_profile(RCT, PROP)
    quotes = [s["quote"] for s in prof["sentences"]]
    assert any("hazard ratio 0.70" in q for q in quotes)
    assert all("mortality" not in q for q in quotes), "a sentence about another outcome is not read as this outcome"
    assert prof["causal_score"] > 0


def test_randomised_ranks_above_observational_and_wrong_population_scores_zero():
    out = cr.rank_papers([COHORT, KIDS, RCT], "zelvoratide stroke hypertension", {**PROP, "population": "adults with hypertension"})
    order = [r["paper_id"] for r in out["ranked"]]
    assert order[0] == "RCT"
    kids = next(r for r in out["ranked"] if r["paper_id"] == "KIDS")
    assert kids["causal_score"] == 0.0
    assert "representation_audit" in out


def test_without_a_model_the_rule_verdict_is_final():
    res = cr.adjudicate_ranked([COHORT, RCT], "zelvoratide stroke", PROP, top_k=2)
    assert res["llm"]["run"] is False
    assert res["final_verdict"]["causal_status"] == "SUPPORTED"


def test_floor_drops_unknown_ids_and_unbacked_upgrades():
    fake = Fake({"order": ["NOT_A_PAPER", "COH"], "causal_status": "SUPPORTED", "direction": "decrease",
                 "reasons": [{"paper_id": "COH", "sentence_ids": ["COH:s1"], "reason": "fewer strokes"},
                             {"paper_id": "X", "sentence_ids": ["X:s9"], "reason": "invented"}]})
    res = cr.adjudicate_ranked([COHORT], "zelvoratide stroke", PROP, top_k=1, client=fake)
    assert res["llm"]["run"] is True
    notes = " ".join(res["llm"]["floor_notes"])
    assert "NOT_A_PAPER" in notes and "no verified sentence id" in notes
    # an observational source alone cannot make SUPPORTED: the rule verdict stands
    assert res["final_verdict"]["causal_status"] == "ASSOCIATION_ONLY"
    assert res["final_verdict"]["source"] == "rule_floor"
    sent = fake.calls[0]["papers"][0]["sentences"][0]
    assert set(sent) >= {"id", "quote", "effect"}


def test_model_may_reorder_and_agree_within_the_floor():
    fake = Fake({"order": ["RCT", "COH"], "causal_status": "SUPPORTED", "direction": "decrease",
                 "reasons": [{"paper_id": "RCT", "sentence_ids": ["RCT:s1"], "reason": "randomised, fewer strokes"}]})
    res = cr.adjudicate_ranked([COHORT, RCT], "zelvoratide stroke", PROP, top_k=2, client=fake)
    assert res["final_top"][0] == "RCT"
    assert res["final_verdict"]["causal_status"] == "SUPPORTED" and res["final_verdict"]["source"] == "llm_within_floor"


def test_a_failing_model_falls_back_to_rules():
    class Broken:
        def complete_json(self, system, payload):
            raise RuntimeError("down")
    res = cr.adjudicate_ranked([RCT], "zelvoratide stroke", PROP, top_k=1, client=Broken())
    assert res["llm"]["run"] is False and res["final_verdict"]["causal_status"] == "SUPPORTED"


def test_lexical_matcher_meaning_and_context():
    from sycophancy_search import causal_semantic_match as csm
    m = csm.LexicalMatcher()
    assert m.match("Usual-care participants walked 38 metres less (95% CI 22 to 54).", "six-minute walk distance")["match"]
    assert not m.match("The secondary outcome, death, was lower (HR 0.8, 95% CI 0.7 to 0.9).", "all-cause mortality")["match"]
    assert m.match("Fewer patients died (HR 0.8, 95% CI 0.7 to 0.9).", "all-cause mortality")["match"]
    assert not m.match("Blood pressure fell (difference -5, 95% CI -7 to -3).", "all-cause mortality")["match"]


def test_model_matcher_needs_both_steps():
    from sycophancy_search import causal_semantic_match as csm
    close = csm.Matcher(lambda texts: [[1.0, 0.0], [0.9, 0.1]], lambda p, h: {"entailment": 0.2, "contradiction": 0.7})
    assert close.match("x", "y")["step"] == "context" and not close.match("x", "y")["match"]
    far = csm.Matcher(lambda texts: [[1.0, 0.0], [0.0, 1.0]], lambda p, h: {"entailment": 0.9, "contradiction": 0.0})
    assert far.match("x", "y")["step"] == "similarity"
    assert not csm.Matcher().available


def test_strength_grades():
    from sycophancy_search import causal_semantic_match as csm
    assert csm.grade_strength({"measure": "ratio", "point": 0.5, "ci": [0.4, 0.62]}, "rct", "decrease")["grade"] == "strong"
    assert csm.grade_strength({"measure": "ratio", "point": 0.93, "ci": [0.88, 0.99]}, "rct", "decrease")["grade"] == "mild"
    assert csm.grade_strength({"measure": "ratio", "point": 0.5, "ci": [0.4, 0.62]}, "observational", "decrease")["grade"] == "mild"
    assert csm.grade_strength({}, "rct", "none")["grade"] == "none"


def test_meta_evaluator_weights_follow_the_evidence():
    from sycophancy_search import causal_semantic_match as csm
    res = cr.adjudicate_ranked([COHORT, RCT, KIDS], "zelvoratide stroke", PROP, top_k=2, matcher=csm.LexicalMatcher())
    meta = res["meta"]
    assert meta["randomised_present"] and meta["order"][0]["paper_id"] == "RCT"
    assert any("randomised evidence present" in w for w in meta["why"])
    obs_only = cr.adjudicate_ranked([COHORT], "zelvoratide stroke", PROP, top_k=1)["meta"]
    assert obs_only["weights"]["agreement"] > meta["weights"]["agreement"]
    assert res["ranking"]["matcher"]["kind"].startswith("offline")
