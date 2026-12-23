"""The engine must use the ranker's process-lifetime model caches.

Regression: the cached loaders in ranker.py existed (and had passing unit
tests) but engine._semantic_scores / engine._cross_encoder_scores still built a
new model on every call, so production never used the cache.

Isolation: each test uses model names derived from its own node id, so the
process-lifetime cache can never hold a model from another test. The tests
therefore do not clear the ranker's private lru_cache.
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
def model_name(request):
    """Return a factory producing model names unique to the current test."""
    def make(label):
        return f"{request.node.name}::{label}"
    return make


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
    yield built


def test_semantic_model_is_loaded_once_across_searches(fake_models, monkeypatch, model_name):
    a = model_name("embed-a")
    monkeypatch.setenv("EMBEDDING_MODEL", a)
    first = engine._semantic_scores("sycophancy", PAPERS)
    second = engine._semantic_scores("sycophancy", PAPERS)
    assert first == second
    assert fake_models["embed"] == [a]


def test_changing_embedding_model_invalidates_by_key(fake_models, monkeypatch, model_name):
    a, b = model_name("embed-a"), model_name("embed-b")
    monkeypatch.setenv("EMBEDDING_MODEL", a)
    engine._semantic_scores("q", PAPERS)
    monkeypatch.setenv("EMBEDDING_MODEL", b)
    engine._semantic_scores("q", PAPERS)
    monkeypatch.setenv("EMBEDDING_MODEL", a)
    engine._semantic_scores("q", PAPERS)
    # Each distinct model is built exactly once; entries are isolated by name.
    assert fake_models["embed"] == [a, b]


def test_cross_encoder_is_loaded_once_across_searches(fake_models, monkeypatch, model_name):
    a = model_name("cross-a")
    monkeypatch.setenv("RERANKER_MODEL", a)
    engine._cross_encoder_scores("q", PAPERS)
    engine._cross_encoder_scores("q", PAPERS)
    assert fake_models["cross"] == [a]


def test_failed_model_load_is_not_cached(monkeypatch, model_name):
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
    name = model_name("flaky")
    monkeypatch.setenv("EMBEDDING_MODEL", name)
    assert engine._semantic_scores("q", PAPERS) == [0.0, 0.0]  # existing fallback
    assert engine._semantic_scores("q", PAPERS) == [1.0, 1.0]  # retried, not cached
    assert attempts == [name, name]


def test_ranking_is_deterministic_and_input_order_independent():
    papers = PAPERS + [{"title": "Unrelated soil chemistry", "abstract": "Nitrogen."}]
    a = ranker.score_papers(papers, "Sycophancy in AI")
    b = ranker.score_papers(list(reversed(papers)), "Sycophancy in AI")
    by_title = lambda rows: {r["title"]: (r["relevance_score"], r["rank_tier"]) for r in rows}
    assert by_title(a) == by_title(b)
    assert by_title(a) == by_title(ranker.score_papers(papers, "Sycophancy in AI"))
