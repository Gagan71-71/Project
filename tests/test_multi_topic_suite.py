import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sycophancy_search.research_dimensions import build_dimension_query_plan
from sycophancy_search.ranker import score_papers


def load_topics():
    with (ROOT / "benchmark/topic_suite/topic_suite_v1.csv").open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_ten_topic_suite_has_one_unchanged_primary_query_and_nine_distinct_topics():
    rows = load_topics()
    assert len(rows) == 10
    assert rows[0]["query"] == "Sycophancy in AI"
    assert len({r["query"] for r in rows}) == 10


def test_all_non_sycophancy_topics_use_generic_dimensions_and_topic_anchor():
    for row in load_topics()[1:]:
        plan = build_dimension_query_plan(row["query"])
        assert len(plan) == 22
        assert all(f'"{row["query"]}"' in p["query"] for p in plan)
        assert not any("sycophancy" in p["query"].lower() for p in plan)


def test_generic_ranker_prefers_topic_match_over_sycophancy_decoy_for_each_topic():
    for row in load_topics()[1:]:
        query = row["query"]
        relevant = {"title": query, "abstract": f"A research study examining {query} and its empirical evidence."}
        decoy = {"title": "Sycophancy in large language models", "abstract": "A study of agreement behavior in AI assistants."}
        scored = score_papers([decoy, relevant], query)
        by_title = {p["title"]: p for p in scored}
        assert by_title[query]["relevance_band"] == "direct", query
        assert by_title[decoy["title"]]["relevance_band"] == "irrelevant", query
