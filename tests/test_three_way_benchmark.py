import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "three_way_benchmark", ROOT / "benchmark" / "three_way_benchmark.py"
)
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def test_three_way_runner_withholds_metrics_without_independent_gold():
    summary = {}
    module.add_independent_relevance_metrics(
        summary, [], [], None, "unavailable_no_independent_blind_gold_manifest"
    )
    assert summary == {
        "independent_gold_metric_status": "unavailable_no_independent_blind_gold_manifest"
    }


def test_three_way_runner_uses_supplied_independent_gold_for_both_orders():
    # Synthetic labels here test metric plumbing only; they are not research ground truth.
    gold = [
        {"title": "Relevant paper", "doi": "10.1234/relevant", "label": "2"},
        {"title": "Irrelevant paper", "doi": "10.1234/irrelevant", "label": "0"},
    ]
    ranked = [{"title": "Relevant paper", "doi": "10.1234/relevant", "original_rank": 1}]
    summary = {}
    module.add_independent_relevance_metrics(
        summary, ranked, ranked, gold, "available_manifest_checked"
    )
    assert summary["independent_gold_metric_status"] == "available_manifest_checked"
    assert summary["original_precision_at_10"] == 1.0
    assert summary["common_model_recall_at_10_labelled_pool"] == 1.0
    assert summary["original_ndcg_at_10"] == 1.0
