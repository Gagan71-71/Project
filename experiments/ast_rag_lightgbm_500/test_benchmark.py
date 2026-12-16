"""Regression tests for the synthetic AST/LightGBM ranking experiment.

These tests validate invariants and metric behavior; they do not treat synthetic
benchmark scores as evidence of real-world retrieval quality.
"""
import math

from run_benchmark import ast_profile, evaluate, make_dataset, make_source, ndcg_at_k


def test_ast_profile_extracts_functions_calls_and_attributes():
    source = """
def authorize_payment(record):
    return gateway.authorize(record.payment_token)
"""
    profile = ast_profile(source)
    assert profile["valid"] == 1.0
    assert "authorize_payment" in profile["functions"]
    assert "authorize" in profile["calls"]
    assert "payment_token" in profile["attrs"]
    assert profile["node_count"] > 0


def test_ast_profile_fails_closed_for_invalid_python():
    profile = ast_profile("def broken(:\n    pass")
    assert profile["valid"] == 0.0
    assert profile["functions"] == set()
    assert profile["calls"] == set()
    assert profile["attrs"] == set()
    assert profile["node_count"] == 0.0


def test_ast_profile_handles_non_string_input():
    profile = ast_profile(None)
    assert profile["valid"] == 0.0


def test_make_source_emits_distinct_support_and_counterevidence_paths():
    support = make_source("validate_inventory", "inventory validation", "available_units",
                          "reserved_units", "supports", 0)
    contradiction = make_source("validate_inventory", "inventory validation", "available_units",
                                "reserved_units", "contradicts", 0)
    assert "def validate_inventory(record)" in support
    assert "def legacy_validate_inventory(record)" in contradiction
    assert "force_override" not in support
    assert "force_override" in contradiction


def test_ndcg_at_k_perfect_ranking_is_one():
    assert ndcg_at_k([2, 1, 0], [0, 1, 2], 3) == 1.0


def test_ndcg_at_k_worst_ranking_is_below_perfect():
    assert ndcg_at_k([2, 1, 0], [2, 1, 0], 3) < 1.0


def test_ndcg_at_k_empty_relevance_is_zero():
    assert ndcg_at_k([0, 0], [0, 1], 2) == 0.0


def test_ndcg_at_k_respects_cutoff():
    assert ndcg_at_k([2, 0, 0], [0, 1, 2], 1) == 1.0


def test_make_dataset_has_ten_candidates_per_query_and_no_label_features():
    rows = make_dataset(40, seed=19)
    assert len(rows) == 400
    for qid in range(40):
        group = [row for row in rows if row["qid"] == qid]
        assert len(group) == 10
        assert {row["label"] for row in group} == {0, 1, 2}
        assert all(len(row["features"]) == 10 for row in group)
        assert all(math.isfinite(float(value)) for row in group for value in row["features"])
        assert all("label" not in row["features"] for row in group)


def test_evaluate_reports_support_and_counterevidence_separately():
    rows = [
        {"qid": 1, "label": 2, "polarity": "support", "score": 3.0},
        {"qid": 1, "label": 2, "polarity": "contradiction", "score": 2.0},
        {"qid": 1, "label": 0, "polarity": "irrelevant", "score": 1.0},
    ]
    result = evaluate(rows, "score", {1})
    assert result["queries"] == 1
    assert result["ndcg_at_5"] == 1.0
    assert result["recall_at_5"] == 1.0
    assert result["counterevidence_coverage_at_5"] == 1.0
    assert result["mrr"] == 1.0


def test_evaluate_empty_query_set_is_well_defined():
    result = evaluate([], "score", set())
    assert result == {
        "queries": 0,
        "ndcg_at_5": 0.0,
        "recall_at_5": 0.0,
        "counterevidence_coverage_at_5": 0.0,
        "mrr": 0.0,
    }
