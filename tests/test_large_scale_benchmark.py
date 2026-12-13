import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("baseline_runner", ROOT / "benchmark/run_100_topic_baseline.py")
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


def test_baseline_manifest_contains_100_unique_topics():
    rows = mod.read_topics()
    assert len(rows) == 100
    assert len({r["topic_id"] for r in rows}) == 100
    assert len({r["query"] for r in rows}) == 100


def test_blind_id_is_stable_and_topic_scoped():
    paper = {"doi": "10.1234/example", "title": "Example paper"}
    a = mod.blind_id("T001", paper)
    assert a == mod.blind_id("T001", paper)
    assert a != mod.blind_id("T002", paper)


def test_flattened_record_preserves_doi_rank_and_provenance():
    topic = {"topic_id": "T001", "query": "AI for early cancer detection"}
    row = mod.flat_record(topic, 1, {"title": "Paper", "doi": "10.1234/paper",
        "relevance_band": "direct", "discovery_queries": ["query A"]})
    assert row["rank"] == 1
    assert row["doi"] == "10.1234/paper"
    assert row["discovery_queries"] == ["query A"]
    assert row["blind_paper_id"]
