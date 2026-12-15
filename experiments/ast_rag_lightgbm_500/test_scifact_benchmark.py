"""Unit tests for the real-corpus SciFact benchmark utilities."""
from run_scifact_benchmark import metrics, tokenize


def test_tokenize_is_case_insensitive_and_drops_punctuation():
    assert tokenize("Evidence-Based CLAIM: 42%") == ["evidence", "based", "claim", "42"]


def test_metrics_perfect_ranking():
    qrels = {"q1": {"d1": 1, "d2": 1, "d3": 0}}
    ranked = {"q1": ["d1", "d2", "d3"]}
    result = metrics(qrels, ranked, k=3)
    assert result["queries"] == 1
    assert result["ndcg@3"] == 1.0
    assert result["recall@3"] == 1.0
    assert result["mrr@3"] == 1.0


def test_metrics_penalizes_relevant_document_below_cutoff():
    qrels = {"q1": {"relevant": 1, "irrelevant": 0}}
    ranked = {"q1": ["irrelevant", "irrelevant-2", "relevant"]}
    result = metrics(qrels, ranked, k=2)
    assert result["recall@2"] == 0.0
    assert result["mrr@2"] == 0.0
    assert result["ndcg@2"] == 0.0


def test_metrics_handles_empty_qrels():
    result = metrics({}, {}, k=10)
    assert result == {"queries": 0, "ndcg@10": 0.0, "recall@10": 0.0, "mrr@10": 0.0}
