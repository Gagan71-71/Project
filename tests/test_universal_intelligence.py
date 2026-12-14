from sycophancy_search.universal_intelligence import classify_intents, technical_depth, diversify_rank, add_universal_signals


def test_intent_classifier_supports_multiple_search_domains():
    row = {"title": "Benchmark evaluation of privacy regulations", "abstract": "A comparative study of compliance methods and policy impact."}
    intents = classify_intents(row)
    assert "measurement_benchmarks" in intents
    assert "comparison" in intents
    assert "policy_governance" in intents


def test_technical_depth_is_a_label_not_a_quality_score():
    shallow = technical_depth({"title": "What is cloud computing?"})
    deep = technical_depth({"title": "API architecture benchmark", "abstract": "We evaluate algorithms, statistical methods, validation protocols and system implementation."})
    assert deep["technical_depth_score"] > shallow["technical_depth_score"]
    assert deep["technical_depth_label"] == "technical"


def test_mmr_diversifies_without_crossing_relevance_tiers():
    rows = [
        {"title": "AI sycophancy benchmark evaluation dataset", "abstract": "A benchmark study of AI sycophancy.", "relevance_score": 95, "rank_tier": 0, "relevance_band": "direct"},
        {"title": "AI sycophancy benchmark evaluation dataset extended", "abstract": "A benchmark study of AI sycophancy and evaluation.", "relevance_score": 94, "rank_tier": 0, "relevance_band": "direct"},
        {"title": "AI sycophancy mitigation interventions", "abstract": "Methods to reduce AI sycophancy and improve truthfulness.", "relevance_score": 80, "rank_tier": 0, "relevance_band": "direct"},
        {"title": "Human agreeableness and social behavior", "abstract": "A related social psychology topic.", "relevance_score": 99, "rank_tier": 1, "relevance_band": "adjacent"},
    ]
    ranked = diversify_rank(rows, top_k=4)
    assert [r["relevance_band"] for r in ranked] == ["direct", "direct", "direct", "adjacent"]
    assert ranked[0]["display_rank"] == 1
    assert all("intent_clusters" in r for r in ranked)
    assert all("diversity_score" in r for r in ranked)


def test_signals_do_not_mutate_raw_relevance_score():
    row = {"title": "API implementation guide", "relevance_score": 42.5, "rank_tier": 0}
    tagged = add_universal_signals([row])[0]
    assert tagged["relevance_score"] == 42.5
    assert row == {"title": "API implementation guide", "relevance_score": 42.5, "rank_tier": 0}


def test_top_k_is_bounded_and_honored():
    rows = [{"title": f"Research item {i}", "abstract": f"Unique topic {i} method results", "relevance_score": 100-i, "rank_tier": 0} for i in range(130)]
    assert len(diversify_rank(rows, top_k=100)) == 100
    assert len(diversify_rank(rows, top_k=25)) == 25
