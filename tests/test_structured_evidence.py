"""Structure-aware reader, gate and rule-based adjudicator (structured_evidence, structured_adjudication)."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sycophancy_search import structured_adjudication as sa  # noqa: E402
from sycophancy_search import structured_evidence as se  # noqa: E402
from sycophancy_search.collection_analysis import analyse_collection  # noqa: E402

TRIAL = ("We randomised 1,200 adults with hypertension to zelvoratide or placebo for 3 years. "
         "Stroke occurred in 2.1% of the treatment group and 3.4% of the placebo group "
         "(hazard ratio 0.61, 95% CI 0.48 to 0.78).")


def read(text, exposure="zelvoratide", comparator="placebo", outcome="stroke", mode="rules", threshold=None):
    return se.read_paper(text, exposure, comparator, outcome, mode=mode, threshold=threshold)


def test_tree_offsets_give_verbatim_quotes():
    raw = "ABSTRACT.RESULTS: First sentence here. Second one, with 2.5 mg.\n\nNew paragraph."
    tree = se.build_tree(raw)
    assert len(tree["sentences"]) == 3
    for sent in tree["sentences"]:
        assert raw[sent.start:sent.end] == sent.text
    out = read(TRIAL)
    row = out["claim"].retrieved
    assert TRIAL[row.sentence.start:row.sentence.end] == row.sentence.text
    assert out["claim"].checks["quote_verbatim"]


def test_treatment_group_is_linked_to_the_allocated_drug():
    out = read(TRIAL)
    assert out["arms"].exposure_status == "match"
    assert out["claim"].label == "decrease"
    e = out["claim"].effect
    assert (e.measure, e.point, e.low, e.high, e.significant) == ("ratio", 0.61, 0.48, 0.78, True)


def test_a_different_compound_is_not_the_exposure():
    text = "We randomised 300 adults with angina to dorvalimide or placebo. Weekly angina episodes were fewer with dorvalimide (rate ratio 0.68, 95% CI 0.58 to 0.80)."
    out = read(text, exposure="corvalimide", outcome="weekly angina episodes")
    assert out["arms"].exposure_status == "mismatch"
    assert out["claim"].label == "abstain"
    assert "exposure_is_studied_arm" in out["claim"].reasons


def test_unsigned_difference_reversed_order_and_null_interval():
    lower = "We randomised 400 adults to travosine or placebo. At 12 weeks, systolic pressure was 6 mmHg lower with travosine than placebo (95% CI -8 to -4)."
    assert read(lower, exposure="travosine", outcome="systolic pressure")["claim"].label == "decrease"
    reverse = ("We randomised 640 adults to QX-7 or placebo. Participants receiving placebo had higher mean HbA1c at 26 weeks "
               "than those receiving QX-7 (difference 0.6 percentage points, 95% CI 0.4 to 0.8).")
    assert read(reverse, exposure="QX-7", outcome="HbA1c")["claim"].label == "decrease"
    null = "We randomised 900 adults to sorvatide or placebo. Hospitalisation risk ratio was 0.85 (95% CI 0.55 to 1.31)."
    assert read(null, exposure="sorvatide", outcome="hospitalisation")["claim"].label == "none"


def test_stats_only_sentence_inherits_the_outcome_and_adjusted_beats_crude():
    text = ("This cohort followed 24,000 adults aged 40 to 80 for 10 years. Daily kavrin tea drinkers were less likely to smoke "
            "than non-drinkers. In the unadjusted analysis, daily drinkers had lower "
            "all-cause mortality (hazard ratio 0.70, 95% CI 0.63 to 0.78). After adjustment for smoking, income and physical "
            "activity, the hazard ratio was 0.98 (95% CI 0.85 to 1.13).")
    r, _ = sa.read_source({"source_id": "S1", "design": "prospective cohort", "text": text},
                          {"exposure": "daily kavrin tea consumption", "outcome": "all-cause mortality", "direction": "decrease"},
                          mode="rules")
    assert r.label == "none"
    assert r.effect["analysis"] == "adjusted"


def test_p_value_wording_is_read_as_significant():
    text = ("We randomised 300 adults to zelvoratide or placebo. "
            "Stroke was less frequent in the zelvoratide group than in the placebo group (p < 0.05).")
    out = read(text)
    assert out["claim"].effect.significant is True
    assert out["claim"].label == "decrease"


TINY_MODEL = """tree
version=v4
num_class=1
num_tree_per_iteration=1
label_index=0
max_feature_idx=1
objective=binary sigmoid:1
feature_names=a b
feature_infos=[0:1] [0:1]
tree_sizes=100

Tree=0
num_leaves=2
num_cat=0
split_feature=0
split_gain=1
threshold=0.5
decision_type=2
left_child=-1
right_child=-2
leaf_value=-1 1
leaf_weight=1 1
leaf_count=1 1
internal_value=0
internal_weight=0
internal_count=2
is_linear=0
shrinkage=1


end of trees
"""


def test_pure_python_tree_model_matches_a_known_model():
    m = se.TreeModel(TINY_MODEL)
    import math
    assert m.probability([0.0, 0.0]) == pytest.approx(1 / (1 + math.exp(1)))
    assert m.probability([1.0, 0.0]) == pytest.approx(1 / (1 + math.exp(-1)))


def test_gate_can_only_turn_a_claim_into_an_abstention():
    rules = read(TRIAL, mode="rules")["claim"]
    strict = read(TRIAL, mode="model", threshold=1.01)["claim"]
    assert rules.label == "decrease"
    assert strict.label == "abstain" and strict.effect is not None
    model, meta = se.load_gate()
    if model is not None:
        assert set(meta) >= {"threshold", "model_sha256"}
        assert len(se.FEATURES) == 30


def _case(prop, *sources, track="causal"):
    srcs = [{"source_id": f"S{i + 1}", "design": d, "text": t} for i, (d, t) in enumerate(sources)]
    return sa.adjudicate(prop, srcs, mode="rules", track=track)


P = {"population": "adults with hypertension", "exposure": "zelvoratide", "comparator": "placebo", "outcome": "stroke",
     "direction": "decrease"}


def test_randomised_effect_is_supported_with_a_verbatim_quote():
    out = _case(P, ("double-blind randomised controlled trial", TRIAL))
    assert (out["causal_status"], out["direction"]) == ("SUPPORTED", "decrease")
    assert out["supporting_evidence"][0]["quote"] in TRIAL


def test_observational_effect_is_association_only():
    text = ("We followed 18,400 adults for 8 years. After adjustment for age and sex, zelvoratide users had a lower rate of stroke "
            "than non-users (hazard ratio 0.72, 95% CI 0.60 to 0.86).")
    out = _case(P, ("prospective cohort", text))
    assert out["causal_status"] == "ASSOCIATION_ONLY"


def test_opposite_significant_trials_are_a_direct_contradiction():
    other = TRIAL.replace("hazard ratio 0.61, 95% CI 0.48 to 0.78", "hazard ratio 1.45, 95% CI 1.20 to 1.75").replace("2.1%", "4.9%")
    out = _case(P, ("randomised controlled trial", TRIAL), ("randomised controlled trial", other), track="contradiction")
    assert (out["causal_status"], out["direction"], out["contradiction_class"]) == ("INSUFFICIENT_EVIDENCE", "unclear",
                                                                                    "DIRECT_CONTRADICTION")


def test_imprecise_null_is_not_evidence_of_no_effect_but_a_powered_one_is():
    pilot = ("Sixty adults with hypertension were randomised to zelvoratide or placebo. The trial was not powered to detect small "
             "differences. Stroke risk ratio was 0.80 (95% CI 0.40 to 1.60).")
    assert _case(P, ("pilot randomised controlled trial", pilot))["causal_status"] == "INSUFFICIENT_EVIDENCE"
    powered = ("We randomised 9,000 adults with hypertension to zelvoratide or placebo. The trial had 90% power to detect a 20% "
               "reduction. Stroke risk ratio was 0.99 (95% CI 0.90 to 1.09).")
    out = _case(P, ("randomised controlled trial", powered))
    assert (out["causal_status"], out["direction"]) == ("REFUTED", "no_clear_difference")


def test_wrong_population_and_unreported_outcome_are_set_aside():
    kids = {**P, "population": "children aged 6-11 with hypertension"}
    out = _case(kids, ("randomised controlled trial", TRIAL.replace("1,200 adults", "1,200 adults aged 18 to 65")))
    assert out["causal_status"] == "INSUFFICIENT_EVIDENCE" and out["direction"] == "unclear"
    no_outcome = "We randomised 500 adults to zelvoratide or placebo. Blood pressure fell more with zelvoratide. Stroke was not reported."
    out = _case(P, ("randomised controlled trial", TRIAL), ("randomised controlled trial", no_outcome), track="contradiction")
    assert out["contradiction_class"] == "DIFFERENT_OUTCOME"
    assert out["causal_status"] == "SUPPORTED"


def test_unread_source_withholds_the_verdict():
    other = "We randomised 800 adults to zelvoratide or placebo. Stroke risk ratio was 0.95 (95% CI 0.70 to 1.29)."
    srcs = [{"source_id": "S1", "design": "randomised controlled trial", "text": TRIAL},
            {"source_id": "S2", "design": "randomised controlled trial", "text": other}]
    out = sa.adjudicate(P, srcs, mode="model", threshold=1.01, track="causal")
    assert out["causal_status"] == "INSUFFICIENT_EVIDENCE" and out["direction"] == "unclear"
    assert any("withheld" in r for r in out["reasons"])


def test_high_risk_randomised_trial_cannot_establish_an_effect_alone():
    text = ("Forty adults with hypertension were randomised to zelvoratide or placebo without blinding. Stroke was self-reported. "
            "Twelve of 40 participants (30%) dropped out and only completers were analysed. Stroke risk ratio was 0.50 (95% CI 0.30 to 0.85).")
    out = _case(P, ("small open-label randomised trial", text))
    assert out["causal_status"] == "INSUFFICIENT_EVIDENCE"


GAIT = {"population": "adults after stroke", "exposure": "treadmill training", "comparator": "usual physiotherapy",
        "outcome": "ten-metre walk speed", "direction": "increase"}


def test_change_verb_with_more_or_less_carries_the_direction():
    arms = se.Arms(["zelvor"], ["placeb"], "zelvoratide", "placebo", None, "match", "test")
    fell = "Pain scores fell by 6 points more with zelvoratide than with placebo (95% CI 2 to 10)."
    assert se.verbal_direction(fell, arms)[0] == "decrease"
    less = "Pain scores fell by 6 points less with zelvoratide than with placebo (95% CI 2 to 10)."
    assert se.verbal_direction(less, arms)[0] == "increase"
    rose = "Grip strength rose by 3 kg more with placebo than with zelvoratide (95% CI 1 to 5)."
    assert se.verbal_direction(rose, arms)[0] == "decrease"


def test_result_that_refers_back_to_the_named_outcome_is_linked_to_it():
    text = ("We randomised 240 adults after stroke to treadmill training or usual physiotherapy. The primary outcome was "
            "ten-metre walk speed at 8 weeks. Participants in the treadmill group walked 0.12 m/s faster than usual-physiotherapy "
            "participants (95% CI 0.05 to 0.19). Secondary mood scores did not differ (difference 0.4, 95% CI -1.0 to 1.8).")
    out = _case(GAIT, ("randomised controlled trial", text))
    assert (out["causal_status"], out["direction"]) == ("SUPPORTED", "increase")
    assert "walked 0.12 m/s faster" in out["supporting_evidence"][0]["quote"]
    # a result that names no outcome and no earlier sentence names one: still not linked
    bare = "We randomised 240 adults after stroke to treadmill training or usual physiotherapy. Scores were 4 points higher (95% CI 1 to 7)."
    assert _case(GAIT, ("randomised controlled trial", bare))["causal_status"] == "INSUFFICIENT_EVIDENCE"


def test_scale_that_runs_against_the_outcome_wording_flips_the_direction():
    prop = {**P, "outcome": "fatigue severity", "direction": "decrease"}
    text = ("We randomised 300 adults with hypertension to zelvoratide or placebo. Fatigue severity was rated on a vitality scale on "
            "which higher scores indicate less fatigue. Vitality scores were 5 points higher with zelvoratide than placebo "
            "(95% CI 2 to 8).")
    out = _case(prop, ("randomised controlled trial", text))
    assert (out["causal_status"], out["direction"]) == ("SUPPORTED", "decrease")
    assert any("scale runs the other way" in n for n in out["readings"][0]["notes"])


def test_minimum_follow_up_horizon_sets_aside_short_trials_only():
    prop = {**P, "outcome": "stroke at 5 or more years"}
    short = "We randomised 4,000 adults with hypertension to zelvoratide or placebo. After 1 year, stroke risk ratio was 0.98 (95% CI 0.80 to 1.20)."
    long = ("We randomised 5,000 adults with hypertension to zelvoratide or placebo and followed them for 7 years. "
            "Stroke risk ratio was 0.78 (95% CI 0.66 to 0.92).")
    out = _case(prop, ("randomised controlled trial", short), ("randomised controlled trial", long), track="contradiction")
    assert (out["causal_status"], out["direction"], out["contradiction_class"]) == ("SUPPORTED", "decrease", "DIFFERENT_TIME_HORIZON")


def test_margin_stated_before_its_name_is_read():
    text = ("We randomised 2,000 adults with hypertension to zelvoratide or placebo. A difference of 2 points was prespecified as the "
            "minimal important difference. The difference in stroke-severity score was 0.2 (95% CI -0.6 to 1.0).")
    prop = {**P, "outcome": "stroke-severity score"}
    out = _case(prop, ("randomised controlled trial", text))
    assert (out["causal_status"], out["direction"]) == ("REFUTED", "no_clear_difference")


def test_report_drawn_from_the_same_registry_is_counted_once():
    big = ("Using the national dispensing registry for 2012-2020, we compared 90,000 zelvoratide users with 300,000 non-users. "
           "Zelvoratide use was associated with stroke (adjusted hazard ratio 1.30, 95% CI 1.15 to 1.47).")
    part = ("Using data from the same national dispensing registry for 2016-2020, we compared 7,000 users with 25,000 non-users. "
            "The adjusted hazard ratio for stroke was 1.05 (95% CI 0.85 to 1.30).")
    out = _case({**P, "direction": "increase"}, ("registry cohort", big), ("registry cohort", part), track="contradiction")
    assert (out["causal_status"], out["direction"], out["contradiction_class"]) == ("ASSOCIATION_ONLY", "increase", "COHORT_OVERLAP")


def test_exposure_given_after_deterioration_leaves_the_direction_unclear():
    text = ("Among 30,000 admissions, patients given zelvoratide had more strokes than others (hazard ratio 2.1, 95% CI 1.8 to 2.4). "
            "Zelvoratide was usually started after clinical deterioration.")
    out = _case({**P, "direction": "increase"}, ("retrospective cohort", text))
    assert (out["causal_status"], out["direction"]) == ("ASSOCIATION_ONLY", "unclear")


def test_weakly_adjusted_cohort_against_trials_is_a_methodological_disagreement():
    cohort = ("This registry study compared 40,000 zelvoratide users with 90,000 non-users. Users had more strokes (hazard ratio 1.20, "
              "95% CI 1.05 to 1.37), adjusted for age only. Baseline blood pressure was not adjusted for.")
    out = _case(P, ("randomised controlled trial", TRIAL), ("registry cohort", cohort), track="contradiction")
    assert (out["causal_status"], out["contradiction_class"]) == ("SUPPORTED", "METHODOLOGICAL_DISAGREEMENT")


def test_benefit_on_a_composite_is_a_different_outcome():
    prop = {**P, "outcome": "all-cause mortality"}
    text = ("We randomised 6,000 adults with hypertension to zelvoratide or placebo. The composite of death or stroke was reduced "
            "(hazard ratio 0.85, 95% CI 0.76 to 0.95). For all-cause mortality the hazard ratio was 0.99 (95% CI 0.84 to 1.17).")
    out = _case(prop, ("randomised controlled trial", text), track="contradiction")
    assert out["contradiction_class"] == "DIFFERENT_OUTCOME"
    assert out["causal_status"] == "INSUFFICIENT_EVIDENCE"


def test_population_words_do_not_make_a_marker_trial_an_outcome_trial():
    prop = {"population": "adults with kidney disease", "exposure": "zelvoratide", "comparator": "placebo",
            "outcome": "dialysis for kidney disease", "direction": "decrease"}
    marker = ("In 300 adults with kidney disease, zelvoratide lowered urine protein by 40% relative to placebo (95% CI 30% to 50%). "
              "Clinical events were not an outcome of this study.")
    out = _case(prop, ("randomised controlled trial", marker))
    assert out["causal_status"] == "INSUFFICIENT_EVIDENCE"


def test_treatment_length_is_not_the_follow_up_time():
    prop = {**P, "outcome": "stroke within 180 days"}
    a = "We randomised 2,000 adults with hypertension to zelvoratide or placebo for 14 days. Within 180 days, stroke risk ratio was 0.70 (95% CI 0.56 to 0.88)."
    b = "In 2,200 adults with hypertension given zelvoratide or placebo for 14 days, stroke within 180 days was more common with zelvoratide (risk ratio 1.40, 95% CI 1.12 to 1.75)."
    out = _case(prop, ("randomised controlled trial", a), ("randomised controlled trial", b), track="contradiction")
    assert (out["causal_status"], out["contradiction_class"]) == ("INSUFFICIENT_EVIDENCE", "DIRECT_CONTRADICTION")


def test_benefit_that_fades_over_time_is_context_dependent():
    prop = {**P, "outcome": "blood pressure"}
    text = ("We randomised 3,000 adults with hypertension to zelvoratide or placebo. At 3 months, blood pressure was lower with "
            "zelvoratide (difference -6 mmHg, 95% CI -8 to -4). At 3 years the difference was -0.5 mmHg (95% CI -1.5 to 0.5).")
    out = _case(prop, ("randomised controlled trial", text))
    assert (out["causal_status"], out["direction"]) == ("CONTEXT_DEPENDENT", "unclear")


def test_prespecified_subgroups_with_opposite_effects_are_context_dependent():
    text = ("We randomised 8,000 adults with hypertension to zelvoratide or placebo; diabetes status was a prespecified subgroup. "
            "In the 6,000 participants without diabetes, stroke was less frequent with zelvoratide (HR 0.70, 95% CI 0.60 to 0.82). "
            "In the 2,000 participants with diabetes, events were more frequent (HR 1.35, 95% CI 1.08 to 1.69; p for interaction <0.001).")
    out = _case(P, ("randomised controlled trial with a prespecified subgroup analysis", text))
    assert (out["causal_status"], out["direction"]) == ("CONTEXT_DEPENDENT", "unclear")


def test_ratio_margin_and_in_favour_of_wording():
    powered = ("We randomised 12,000 adults with hypertension. A 20% relative reduction in stroke was prespecified as the smallest "
               "worthwhile effect. Stroke occurred in 4.1% and 4.0% (HR 1.02, 95% CI 0.88 to 1.18).")
    assert _case(P, ("randomised controlled trial of zelvoratide versus placebo", powered))["causal_status"] in ("REFUTED", "INSUFFICIENT_EVIDENCE")
    prop = {**P, "outcome": "headache pain score"}
    fav = ("We randomised 900 adults with hypertension to zelvoratide or placebo. Headache pain scores fell in both groups, a difference "
           "of 1.1 points in favour of placebo (95% CI 0.5 to 1.7).")
    out = _case(prop, ("randomised controlled trial", fav))
    assert (out["causal_status"], out["direction"]) == ("REFUTED", "increase")


def test_or_in_ordinary_words_is_not_an_odds_ratio():
    arms = se.Arms(["zelvor"], ["placeb"], "zelvoratide", "placebo", None, "match", "test")
    sent = se.Sentence(0, "body", 0, 0, 80, "Nausea or vomiting occurred in 20% and 22% (risk difference -2 points, 95% CI -5 to 1).")
    effects = se.parse_effects(sent, arms)
    assert effects and effects[0].measure == "difference"


def test_collection_analysis_default_is_unchanged_and_structured_is_opt_in():
    coll = {"records": [{"id": "S1", "title": "t", "abstract": TRIAL, "facet": "articles", "study_design": "randomised controlled trial"}]}
    plain = analyse_collection(coll, P)
    assert "structured_adjudication" not in plain
    both = analyse_collection(coll, P, structured="rules")
    assert both["structured_adjudication"]["causal_status"] == "SUPPORTED"
    assert {k: v for k, v in both.items() if k != "structured_adjudication"} == plain
