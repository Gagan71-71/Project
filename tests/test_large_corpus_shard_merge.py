import csv
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("shard_merge", ROOT / "benchmark/merge_large_corpus_shards.py")
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)

MODELS = {"embeddings": {"minilm": {"model": "m", "status": "loaded", "revision": "r1"}},
          "rerankers": {"ms_marco": {"model": "x", "status": "loaded", "revision": "r2"}}}


def _shard(root, name, topics, models=MODELS, suite="abc"):
    d = root / name / "20261211T000000Z"
    d.mkdir(parents=True)
    report = {
        "status": "AWAITING_BLIND_HUMAN_ADJUDICATION", "run_id": name, "topic_ids": topics,
        "topic_offset": 0, "topic_count": len(topics), "topics_with_candidates": len(topics),
        "provider_errors_total": 1, "raw_provider_candidate_records": 10 * len(topics),
        "unique_topic_candidate_records": 8 * len(topics), "blind_pooled_candidate_count": 2 * len(topics),
        "ranking_rows": 4 * len(topics), "per_provider_requested": 100, "pool_per_system": 20,
        "runtime_seconds": 100, "models": models,
        "retrieval_design": {"frozen_topic_suite_sha256": suite, "ranking_variants": ["bm25_strict"]},
        "systems": {"bm25_strict": {"topics_ranked": len(topics), "mean_ranking_latency_seconds": 2.0,
                                    "median_ranking_latency_seconds": 2.0, "mean_top10_jaccard_vs_bm25": 1.0}},
    }
    (d / "report.json").write_text(json.dumps(report))
    with (d / "blind_adjudication_pool.csv").open("w", newline="", encoding="utf-8-sig") as h:
        w = csv.DictWriter(h, fieldnames=["topic_id", "blind_paper_id"])
        w.writeheader()
        for t in topics:
            w.writerows([{"topic_id": t, "blind_paper_id": "z"}, {"topic_id": t, "blind_paper_id": "a"}])
    return d


def test_merge_sums_counts_and_keeps_blind_order(tmp_path):
    _shard(tmp_path / "in", "s2", ["T003", "T004"])
    _shard(tmp_path / "in", "s1", ["T001", "T002"])
    merged = mod.merge(tmp_path / "in", tmp_path / "out", expected_topics=4)
    assert merged["status"] == "AWAITING_BLIND_HUMAN_ADJUDICATION"
    assert merged["topic_count"] == 4 and merged["provider_errors_total"] == 2
    with (tmp_path / "out/blind_adjudication_pool.csv").open(encoding="utf-8-sig") as h:
        rows = list(csv.DictReader(h))
    assert [(r["topic_id"], r["blind_paper_id"]) for r in rows][:2] == [("T001", "a"), ("T001", "z")]


def test_missing_topics_are_reported_not_filled(tmp_path):
    _shard(tmp_path / "in", "s1", ["T001"])
    merged = mod.merge(tmp_path / "in", tmp_path / "out", expected_topics=100)
    assert merged["status"] == "INCOMPLETE_TOPIC_COVERAGE"
    assert merged["missing_topic_count"] == 99


@pytest.mark.parametrize("kwargs", [
    {"models": {"embeddings": {"minilm": {"model": "m", "status": "loaded", "revision": "OTHER"}},
                "rerankers": MODELS["rerankers"]}},
    {"suite": "different"},
])
def test_merge_refuses_inconsistent_shards(tmp_path, kwargs):
    _shard(tmp_path / "in", "s1", ["T001"])
    _shard(tmp_path / "in", "s2", ["T002"], **kwargs)
    with pytest.raises(SystemExit):
        mod.merge(tmp_path / "in", tmp_path / "out", expected_topics=2)


def test_merge_refuses_overlapping_topics(tmp_path):
    _shard(tmp_path / "in", "s1", ["T001"])
    _shard(tmp_path / "in", "s2", ["T001"])
    with pytest.raises(SystemExit):
        mod.merge(tmp_path / "in", tmp_path / "out", expected_topics=1)
