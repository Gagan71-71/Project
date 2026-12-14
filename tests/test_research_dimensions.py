import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search.research_dimensions import build_dimension_query_plan, dimension_coverage, SYCOPHANCY_DIMENSIONS
from sycophancy_search.engine import run_search, merge_records


def test_plan_covers_all_research_dimensions_with_separate_queries():
    plan = build_dimension_query_plan("Sycophancy in AI")
    assert len(plan) == len(SYCOPHANCY_DIMENSIONS) * 2
    assert len({x["dimension"] for x in plan}) == len(SYCOPHANCY_DIMENSIONS)
    assert all(x["query_type"] == "dimension" for x in plan)
    assert all(x["dimension"] in {d.key for d in SYCOPHANCY_DIMENSIONS} for x in plan)


def test_non_sycophancy_topics_use_generic_topic_anchored_dimensions():
    plan = build_dimension_query_plan("AI in supply chain forecasting")
    assert len(plan) == 22
    assert all('"AI in supply chain forecasting"' in x["query"] for x in plan)
    assert not any("sycophancy" in x["query"].lower() for x in plan)
    assert len({x["dimension"] for x in plan}) == 11


def test_merge_preserves_multi_dimension_discovery_provenance():
    rows = [
        {"title": "A study of AI sycophancy", "doi": "10.1/a", "source": "OpenAlex",
         "discovery_dimensions": ["mechanisms"], "discovery_queries": ["q1"], "discovery_query_types": ["dimension"]},
        {"title": "A study of AI sycophancy", "doi": "10.1/a", "source": "Crossref",
         "discovery_dimensions": ["outcomes_harms"], "discovery_queries": ["q2"], "discovery_query_types": ["dimension"]},
    ]
    merged = merge_records(rows)
    assert len(merged) == 1
    assert set(merged[0]["discovery_dimensions"]) == {"mechanisms", "outcomes_harms"}
    assert set(merged[0]["discovery_queries"]) == {"q1", "q2"}


@patch("sycophancy_search.engine.search_all")
def test_run_executes_exact_query_then_dimension_queries(search_all):
    search_all.return_value = ([{"title": "AI sycophancy study", "doi": "10.1/x",
                                 "abstract": "Research on sycophancy in language models.",
                                 "source": "OpenAlex"}], [], [])
    result = run_search(iterations=2, max_queries_per_iteration=3, providers=["OpenAlex"],
                        verify_records=False, use_embeddings=False, use_reranker=False,
                        use_llm_verifier=False, use_citations=False)
    assert search_all.call_args_list[0].args[0] == "Sycophancy in AI"
    assert search_all.call_count == 4  # exact baseline + first three dimension branches
    assert result["query_controls"]["dimension_queries_executed"] == 3
    assert result["research_dimension_coverage"]["dimensions_total"] == len(SYCOPHANCY_DIMENSIONS)
    assert result["papers"][0]["discovery_dimensions"]


def test_dimension_coverage_counts_distinct_records():
    result = dimension_coverage([
        {"title": "A", "discovery_dimensions": ["mechanisms"]},
        {"title": "B", "discovery_dimensions": ["mechanisms", "outcomes_harms"]},
    ])
    counts = {x["key"]: x["unique_records"] for x in result["dimensions"]}
    assert counts["mechanisms"] == 2
    assert counts["outcomes_harms"] == 1


@patch("sycophancy_search.engine.search_all")
def test_default_budget_reaches_all_eleven_dimension_seeds(search_all):
    def response_for_query(q, **kwargs):
        # A distinct synthetic record per query makes the discovery provenance auditable.
        slug = str(abs(hash(q)))
        return ([{"title": f"Sycophancy research record {slug}", "doi": f"10.9999/{slug}",
                  "abstract": "A study of sycophancy in AI language models and user interaction.",
                  "source": "OpenAlex"}], [], [])
    search_all.side_effect = response_for_query
    result = run_search(iterations=8, max_queries_per_iteration=4, providers=["OpenAlex"],
                        verify_records=False, use_embeddings=False, use_reranker=False,
                        use_llm_verifier=False, use_citations=False)
    assert search_all.call_count == 27  # baseline + 22 dimension branches + bounded lexical branches
    assert result["query_controls"]["dimension_queries_executed"] == 22
    assert result["research_dimension_coverage"]["dimensions_with_records"] == 11


@patch("sycophancy_search.engine.search_all")
def test_empty_exact_query_does_not_stop_dimension_discovery(search_all):
    def response_for_query(q, **kwargs):
        if q == "Sycophancy in AI":
            return ([], ["simulated baseline provider failure"], [])
        slug = str(abs(hash(q)))
        return ([{"title": f"Sycophancy research record {slug}", "doi": f"10.9998/{slug}",
                  "abstract": "A study of sycophancy in AI language models.", "source": "OpenAlex"}], [], [])
    search_all.side_effect = response_for_query
    result = run_search(iterations=8, max_queries_per_iteration=4, providers=["OpenAlex"],
                        verify_records=False, use_embeddings=False, use_reranker=False,
                        use_llm_verifier=False, use_citations=False)
    assert result["query_controls"]["dimension_queries_executed"] == 22
    assert len(result["papers"]) > 0
