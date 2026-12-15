"""Unit tests for the real-corpus SciFact benchmark utilities."""
import json

import pytest

from run_scifact_benchmark import (
    _read_jsonl, _read_qrels, metrics, tokenize, validate_qrels_splits,
)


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


def test_read_qrels_parses_tab_delimited_file(tmp_path):
    path = tmp_path / "qrels.tsv"
    path.write_text("query-id\tcorpus-id\tscore\nq1\tdoc1\t1\n", encoding="utf-8")
    assert _read_qrels(path) == {"q1": {"doc1": 1}}


def test_read_qrels_rejects_unexpected_header(tmp_path):
    path = tmp_path / "bad.tsv"
    path.write_text("query\tdoc\trelevance\nq1\tdoc1\t1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unexpected qrels header"):
        _read_qrels(path)


def test_read_jsonl_indexes_records_by_string_id(tmp_path):
    path = tmp_path / "queries.jsonl"
    path.write_text(json.dumps({"_id": 7, "text": "claim"}) + "\n", encoding="utf-8")
    assert _read_jsonl(path) == {"7": {"_id": 7, "text": "claim"}}


def test_qrels_split_validation_rejects_query_leakage():
    with pytest.raises(ValueError, match="leakage"):
        validate_qrels_splits({"q1": {}}, {"q1": {}}, {"q1": "query"})


def test_qrels_split_validation_rejects_missing_queries():
    with pytest.raises(KeyError, match="absent"):
        validate_qrels_splits({"q1": {}}, {"q2": {}}, {"q1": "query"})


def test_qrels_split_validation_accepts_disjoint_complete_splits():
    validate_qrels_splits({"q1": {}}, {"q2": {}}, {"q1": "one", "q2": "two"})
