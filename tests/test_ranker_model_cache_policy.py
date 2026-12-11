import sys
from types import SimpleNamespace

import numpy as np

from sycophancy_search import ranker


def test_citations_and_venue_metadata_do_not_change_relevance_score():
    low_context = {
        "title": "Sycophancy in large language models",
        "abstract": "We evaluate sycophancy in AI language models.",
        "cited_by_count": 0,
        "venue": "",
    }
    high_context = {
        **low_context,
        "cited_by_count": 100000,
        "venue": "Journal of Random Methods",
        "publication_type": "Clinical Trial",
    }
    scored = ranker.score_papers([low_context, high_context], "Sycophancy in AI")
    assert scored[0]["relevance_score"] == scored[1]["relevance_score"]
    assert scored[0]["citation_velocity_context"] == 0
    assert scored[1]["citation_velocity_context"] > 0
    assert scored[1]["venue_metadata_present"] is True


def test_ranker_accepts_numpy_score_arrays():
    paper = {
        "title": "Sycophancy in large language models",
        "abstract": "We evaluate sycophancy in AI language models.",
    }
    result = ranker.score_papers(
        [paper], "Sycophancy in AI",
        semantic_scores=np.asarray([0.5]),
        rerank_scores=np.asarray([0.25]),
    )
    assert result[0]["semantic_score"] == 0.5
    assert result[0]["reranker_score"] == 0.25


def test_sentence_transformer_loader_caches_model(monkeypatch):
    calls = []

    class FakeSentenceTransformer:
        def __init__(self, name):
            calls.append(name)

    fake_module = SimpleNamespace(SentenceTransformer=FakeSentenceTransformer)
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_module)
    ranker._load_semantic_model.cache_clear()
    try:
        first = ranker._load_semantic_model("fake-embedding-model")
        second = ranker._load_semantic_model("fake-embedding-model")
        assert first is second
        assert calls == ["fake-embedding-model"]
    finally:
        ranker._load_semantic_model.cache_clear()


def test_cross_encoder_loader_caches_model(monkeypatch):
    calls = []

    class FakeCrossEncoder:
        def __init__(self, name):
            calls.append(name)

    fake_module = SimpleNamespace(CrossEncoder=FakeCrossEncoder)
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_module)
    ranker._load_cross_encoder_model.cache_clear()
    try:
        first = ranker._load_cross_encoder_model("fake-reranker-model")
        second = ranker._load_cross_encoder_model("fake-reranker-model")
        assert first is second
        assert calls == ["fake-reranker-model"]
    finally:
        ranker._load_cross_encoder_model.cache_clear()
