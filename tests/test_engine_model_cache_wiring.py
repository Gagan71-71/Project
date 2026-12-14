"""The engine must use the ranker's process-lifetime model caches.

Regression: the cached loaders in ranker.py existed (and had passing unit
tests) but engine._semantic_scores / engine._cross_encoder_scores still built a
new model on every call, so production never used the cache.
"""
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from sycophancy_search import engine, ranker

PAPERS = [
    {"title": "Sycophancy in large language models", "abstract": "We evaluate sycophancy."},
    {"title": "Reward hacking in RLHF", "abstract": "Preference models can be gamed."},
]


@pytest.fixture
def fake_models(monkeypatch):
    built = {"embed": [], "cross": []}

    class FakeSentenceTransformer:
        def __init__(self, name):
            built["embed"].append(name)

        def encode(self, texts, normalize_embeddings=True):
            return np.asarray([[1.0, 0.0] for _ in texts])

    class FakeCrossEncoder:
        def __init__(self, name):
            built["cross"].append(name)

        def predict(self, pairs):
            return [0.0 for _ in pairs]

    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(
        SentenceTransformer=FakeSentenceTransformer, CrossEncoder=FakeCrossEncoder))
    # CI sets DISABLE_EMBEDDINGS/DISABLE_RERANKER globally; these tests need models "on".
    monkeypatch.delenv("DISABLE_EMBEDDINGS", raising=False)
    monkeypatch.delenv("DISABLE_RERANKER", raising=False)
    ranker._load_semantic_model.cache_clear()
    ranker._load_cross_encoder_model.cache_clear()
    yield built
    ranker._load_semantic_model.cache_clear()
    ranker._load_cross_encoder_model.cache_clear()


def test_semantic_model_is_loaded_once_across_searches(fake_models, monkeypatch):
    monkeypatch.setenv("EMBEDDING_MODEL", "embed-a")
    first = engine._semantic_scores("sycophancy", PAPERS)
    second = engine._semantic_scores("sycophancy", PAPERS)
    assert first == second
    assert fake_models["embed"] == ["embed-a"]


def test_changing_embedding_model_invalidates_by_key(fake_models, monkeypatch):
    monkeypatch.setenv("EMBEDDING_MODEL", "embed-a")
    engine._semantic_scores("q", PAPERS)
    monkeypatch.setenv("EMBEDDING_MODEL", "embed-b")
    engine._semantic_scores("q", PAPERS)
    monkeypatch.setenv("EMBEDDING_MODEL", "embed-a")
    engine._semantic_scores("q", PAPERS)
    # Each distinct model is built exactly once; entries are isolated by name.
    assert fake_models["embed"] == ["embed-a", "embed-b"]


def test_cross_encoder_is_loaded_once_across_searches(fake_models, monkeypatch):
    monkeypatch.setenv("RERANKER_MODEL", "cross-a")
    engine._cross_encoder_scores("q", PAPERS)
    engine._cross_encoder_scores("q", PAPERS)
    assert fake_models["cross"] == ["cross-a"]


def test_failed_model_load_is_not_cached(monkeypatch):
    attempts = []

    class Flaky:
        def __init__(self, name):
            attempts.append(name)
            if len(attempts) == 1:
                raise OSError("transient download failure")

        def encode(self, texts, normalize_embeddings=True):
            return np.asarray([[1.0, 0.0] for _ in texts])

    monkeypatch.setitem(sys.modules, "sentence_transformers",
                        SimpleNamespace(SentenceTransformer=Flaky))
    monkeypatch.delenv("DISABLE_EMBEDDINGS", raising=False)
    monkeypatch.setenv("EMBEDDING_MODEL", "flaky")
    ranker._load_semantic_model.cache_clear()
    try:
        assert engine._semantic_scores("q", PAPERS) == [0.0, 0.0]  # existing fallback
        assert engine._semantic_scores("q", PAPERS) == [1.0, 1.0]  # retried, not cached
        assert attempts == ["flaky", "flaky"]
    finally:
        ranker._load_semantic_model.cache_clear()


def test_ranking_is_deterministic_and_input_order_independent():
    papers = PAPERS + [{"title": "Unrelated soil chemistry", "abstract": "Nitrogen."}]
    a = ranker.score_papers(papers, "Sycophancy in AI")
    b = ranker.score_papers(list(reversed(papers)), "Sycophancy in AI")
    by_title = lambda rows: {r["title"]: (r["relevance_score"], r["rank_tier"]) for r in rows}
    assert by_title(a) == by_title(b)
    assert by_title(a) == by_title(ranker.score_papers(papers, "Sycophancy in AI"))
