from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sycophancy_search.study_appraisal import recommend_risk_of_bias_framework


def test_randomized_trial_routes_to_result_level_rob2():
    result = recommend_risk_of_bias_framework("randomized controlled trial")
    assert result["framework"] == "RoB 2"
    assert result["assessment_unit"].startswith("specific result")
    assert result["human_review_required"] is True


def test_cluster_and_crossover_trials_select_specific_rob2_variants():
    assert recommend_risk_of_bias_framework("cluster randomized trial")["variant"] == "cluster"
    assert recommend_risk_of_bias_framework("randomised crossover trial")["variant"] == "crossover"


def test_observational_intervention_study_routes_to_robins_i():
    result = recommend_risk_of_bias_framework("prospective cohort study")
    assert result["framework"] == "ROBINS-I"
    assert "target-trial" in result["assessment_unit"]


def test_missing_design_abstains_from_framework_selection():
    result = recommend_risk_of_bias_framework(None)
    assert result["status"] == "insufficient_design_information"
    assert result["framework"] is None


def test_non_intervention_question_does_not_misapply_intervention_tool():
    result = recommend_risk_of_bias_framework("randomized trial", question_type="diagnostic_accuracy")
    assert result["status"] == "framework_not_routed"
    assert result["framework"] is None


def test_unrecognized_design_does_not_fall_back_to_a_generic_score():
    result = recommend_risk_of_bias_framework("qualitative phenomenology")
    assert result["status"] == "framework_not_routed"
    assert result["framework"] is None


def test_nonrandomized_label_is_not_misclassified_as_randomized():
    result = recommend_risk_of_bias_framework("non-randomized cohort study")
    assert result["framework"] == "ROBINS-I"
