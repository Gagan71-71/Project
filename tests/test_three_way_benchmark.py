import importlib.util
from pathlib import Path
import hashlib
import json
import tempfile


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


def test_three_way_runner_rejects_raw_labels_even_with_forged_status():
    raw_gold = [
        {"title": "Relevant paper", "doi": "10.1234/relevant", "label": "2"},
    ]
    ranked = [{"title": "Relevant paper", "doi": "10.1234/relevant", "original_rank": 1}]
    summary = {}
    module.add_independent_relevance_metrics(
        summary, ranked, ranked, raw_gold, "available_manifest_checked"
    )
    assert summary["independent_gold_metric_status"] == "unavailable_unverified_gold_labels"
    assert "original_precision_at_10" not in summary


def test_three_way_runner_uses_manifest_validated_gold_for_both_orders():
    # Synthetic fixture verifies plumbing only; it is not research ground truth.
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        gold_path = root / "gold.csv"
        gold_path.write_text(
            "title,doi,label\n"
            "Relevant paper,10.1234/relevant,2\n"
            "Irrelevant paper,10.1234/irrelevant,0\n",
            encoding="utf-8",
        )
        manifest = {
            "schema_version": 1,
            "independent_blind_adjudication": True,
            "blinded_to_platform_rank_and_model_scores": True,
            "adjudication_complete": True,
            "independent_annotator_ids": ["reviewer-a", "reviewer-b"],
            "protocol_version": "synthetic-test-v1",
            "adjudication_method": "synthetic_fixture_only",
            "label_scale": {"0": "irrelevant", "1": "adjacent", "2": "direct"},
            "dataset_sha256": hashlib.sha256(gold_path.read_bytes()).hexdigest(),
        }
        manifest_path = root / "gold.manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        gold, metadata = module.load_independent_gold(str(gold_path), str(manifest_path))
        ranked = [{"title": "Relevant paper", "doi": "10.1234/relevant", "original_rank": 1}]
        summary = {}
        module.add_independent_relevance_metrics(
            summary, ranked, ranked, gold, metadata["status"]
        )

    assert summary["independent_gold_metric_status"] == "available_manifest_checked"
    assert summary["original_precision_at_10"] == 1.0
    assert summary["common_model_recall_at_10_labelled_pool"] == 1.0
    assert summary["original_ndcg_at_10"] == 1.0
