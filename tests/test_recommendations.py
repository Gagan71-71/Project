from sycophancy_search.recommendations import (
    generate_recommendations, build_recommendation_search_plan, rerank_recommendation_branch
)


def sample_papers():
    return [
        {"title": "RLHF and reward models", "abstract": "We study reward models, preference optimization and reinforcement learning from human feedback in language model alignment.", "rank_tier": 1, "relevance_score": 88},
        {"title": "Measuring sycophancy in multi-turn dialogue", "abstract": "We introduce a benchmark and evaluation metric for repeated user pressure and position changes in LLMs.", "rank_tier": 1, "relevance_score": 91},
        {"title": "Truthfulness interventions", "abstract": "We test mitigation interventions and calibration methods to reduce sycophantic model responses.", "rank_tier": 2, "relevance_score": 75},
        {"title": "General AI overview", "abstract": "A broad introduction to artificial intelligence systems.", "rank_tier": 3, "relevance_score": 95},
    ]


def test_recommendations_are_corpus_linked_and_optional():
    out = generate_recommendations("Sycophancy in AI", sample_papers())
    assert out["corpus_size"] == 4
    assert out["does_not_modify_standard_results"] is True
    assert len(out["recommendations"]) >= 4
    assert all("supporting_papers" in r and "suggested_queries" in r for r in out["recommendations"])
    assert all(r["model_generated"] is False for r in out["recommendations"])


def test_possible_undercoverage_is_not_claimed_as_proven_gap():
    out = generate_recommendations("Sycophancy in AI", [{"title": "Only general AI", "abstract": "Artificial intelligence overview"}])
    assert any(r["coverage_status"] == "possible_undercoverage" for r in out["recommendations"])
    assert "not proof" in out["important_note"]


def test_selected_recommendation_creates_separate_query_branches():
    rec = next(r for r in generate_recommendations("Sycophancy in AI", sample_papers())["recommendations"] if r["recommendation_id"] == "prevention_mitigation")
    plan = build_recommendation_search_plan("Sycophancy in AI", rec)
    assert len(plan) == 2
    assert all(x["query_type"] == "user_selected_recommendation" for x in plan)
    assert all(x["dimension"] == "prevention_mitigation" for x in plan)


def test_branch_reranking_never_promotes_adjacent_above_direct():
    rec = {"recommendation_id": "prevention_mitigation"}
    rows = rerank_recommendation_branch([
        {"title": "General mitigation", "abstract": "mitigation intervention calibration", "rank_tier": 2, "relevance_score": 90},
        {"title": "Direct sycophancy mitigation", "abstract": "sycophancy mitigation intervention reduce language models", "rank_tier": 1, "relevance_score": 50},
    ], rec)
    assert rows[0]["rank_tier"] == 1


def test_invalid_recommendation_rejected():
    try:
        build_recommendation_search_plan("query", {"recommendation_id": "not-a-profile"})
    except ValueError:
        return
    raise AssertionError("Expected invalid recommendation to be rejected")
