import importlib.util
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "large_corpus_ablation",
    ROOT / "benchmark/run_large_corpus_retrieval_ablation.py",
)
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


def test_frozen_topic_suite_has_100_unique_queries():
    topics = mod.read_topics(100)
    assert len(topics) == 100
    assert len({row["topic_id"] for row in topics}) == 100
    assert len({row["query"] for row in topics}) == 100


def test_blind_identifier_is_stable_and_topic_scoped():
    paper = {"doi": "10.1234/example", "title": "Example paper"}
    first = mod.stable_blind_id("T001", paper)
    assert first == mod.stable_blind_id("T001", paper)
    assert first != mod.stable_blind_id("T002", paper)


def test_top10_jaccard_measures_overlap_without_scores():
    a = [{"doi": f"10.1/{i}"} for i in range(10)]
    b = [{"doi": f"10.1/{i}"} for i in range(5, 15)]
    assert mod.top10_jaccard(a, b) == 1 / 3


def test_empty_candidate_embedding_is_safe():
    assert mod.embed_scores(object(), mod.EMBEDDING_SPECS["minilm"], "query", []) == []


def test_reranker_probabilities_are_not_sigmoid_transformed_twice():
    class ProbabilityModel:
        def predict(self, pairs, batch_size, show_progress_bar):
            return [0.9, 0.1]

    papers = [{"title": "A"}, {"title": "B"}]
    result = mod.rerank_scores(ProbabilityModel(), "query", papers, [0, 1])
    assert result == [0.9, 0.1]


def test_reranker_logits_are_sigmoid_normalized():
    class LogitModel:
        def predict(self, pairs, batch_size, show_progress_bar):
            return [2.0, -2.0]

    papers = [{"title": "A"}, {"title": "B"}]
    result = mod.rerank_scores(LogitModel(), "query", papers, [0, 1])
    assert result[0] > 0.8
    assert result[1] < 0.2


def test_relevance_tier_remains_primary_over_model_score(monkeypatch):
    rows = [
        {"title": "Adjacent", "rank_tier": 1, "relevance_score": 99.0, "cited_by_count": 999},
        {"title": "Direct", "rank_tier": 0, "relevance_score": 1.0, "cited_by_count": 0},
        {"title": "Irrelevant", "rank_tier": 2, "relevance_score": 100.0, "cited_by_count": 9999},
    ]
    monkeypatch.setattr(mod, "score_papers", lambda *args, **kwargs: [dict(row) for row in rows])
    result = mod.ranked_variant([], "query", top_k=3)
    assert [row["title"] for row in result] == ["Direct", "Adjacent", "Irrelevant"]


def test_topic_offset_selects_disjoint_shards_covering_the_suite():
    shards = [mod.read_topics(25, offset) for offset in (0, 25, 50, 75)]
    ids = [row["topic_id"] for shard in shards for row in shard]
    assert len(ids) == 100 and len(set(ids)) == 100
    assert ids == [row["topic_id"] for row in mod.read_topics(100)]


def test_topic_offset_outside_suite_is_rejected():
    import pytest
    with pytest.raises(ValueError):
        mod.read_topics(30, 80)


def test_cached_revision_reads_hub_ref(tmp_path, monkeypatch):
    # Runs with or without the optional huggingface_hub package (the QA matrix
    # does not install it): cached_revision only needs constants.HF_HUB_CACHE.
    import sys
    import types
    try:
        from huggingface_hub import constants
    except ImportError:
        constants = types.SimpleNamespace(HF_HUB_CACHE="")
        monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(constants=constants))
    ref = tmp_path / "models--org--name" / "refs"
    ref.mkdir(parents=True)
    (ref / "main").write_text("a" * 40)
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(tmp_path))
    assert mod.cached_revision("org/name") == "a" * 40
    assert mod.cached_revision("org/missing") is None


def test_proxy_reachable_detects_listening_and_closed_ports():
    import socket
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    try:
        assert mod.proxy_reachable(f"http://127.0.0.1:{port}", attempts=1)
    finally:
        server.close()
    assert not mod.proxy_reachable(f"http://127.0.0.1:{port}", attempts=1, timeout=1)
    assert not mod.proxy_reachable("not-a-url", attempts=1)


PILOT_QUERIES = [
    "GLP-1 receptor agonists type 2 diabetes cardiovascular outcomes",
    "Fabry disease migalastat renal cardiac outcomes",
    "CAR T cell therapy systemic lupus erythematosus clinical trial 2024 2025",
    "SGLT2 inhibitors NLRP3 inflammasome cardiovascular mechanism randomized trial",
    "vitamin D supplementation cardiovascular events randomized controlled trial null negative meta-analysis",
]


def test_pilot_suite_holds_the_five_protocol_queries_verbatim_and_in_order():
    topics = mod.read_topics(5, 0, mod.PILOT_TOPIC_FILE)
    assert [t["query"] for t in topics] == PILOT_QUERIES
    assert [t["role"] for t in topics] == ["high_volume_common", "rare_long_tail", "recent_temporal",
                                          "mechanistic_causal", "contradictory_negative"]
    assert all(t["domain"] == "biomedical" for t in topics)
    protocol = (ROOT / "docs/RESEARCH_ACCEPTANCE_BENCHMARK_25.md").read_text(encoding="utf-8")
    for query in PILOT_QUERIES:
        assert f"`{query}`" in protocol


def test_pilot_suite_range_is_bounded():
    with pytest.raises(ValueError):
        mod.read_topics(6, 0, mod.PILOT_TOPIC_FILE)


def test_unfrozen_topic_files_are_refused(tmp_path):
    rogue = tmp_path / "topic_suite_100_v1.csv"
    rogue.write_text("topic_id,query,domain,role\nX1,anything,x,y\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Not a frozen topic suite"):
        mod.read_topics(1, 0, rogue)
    with pytest.raises(ValueError, match="Not a frozen topic suite"):
        mod.read_topics(1, 0, ROOT / "benchmark/topic_suite/other.csv")


def test_default_suite_is_still_the_frozen_100_topic_suite():
    assert len(mod.read_topics(100)) == 100
