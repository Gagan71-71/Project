"""Tests for SciFact benchmark parsing, split safety, and mirror handling."""
import json
import zipfile

import pytest

from run_scifact_benchmark import (
    _download_hf_mirror, _read_jsonl, _read_qrels, _safe_extract,
    _valid_layout, metrics, tokenize, validate_qrels_splits,
)


def test_tokenize_is_case_insensitive_and_drops_punctuation():
    assert tokenize("Evidence-Based CLAIM: 42%") == ["evidence", "based", "claim", "42"]


def test_metrics_perfect_ranking():
    qrels = {"q1": {"d1": 1, "d2": 1, "d3": 0}}
    ranked = {"q1": ["d1", "d2", "d3"]}
    result = metrics(qrels, ranked, k=3)
    assert result["ndcg@3"] == 1.0
    assert result["recall@3"] == 1.0
    assert result["mrr@3"] == 1.0


def test_metrics_penalizes_relevant_document_below_cutoff():
    result = metrics({"q1": {"relevant": 1}}, {"q1": ["irrelevant", "relevant"]}, k=1)
    assert result["ndcg@1"] == 0.0
    assert result["recall@1"] == 0.0
    assert result["mrr@1"] == 0.0


def test_metrics_handles_empty_qrels():
    assert metrics({}, {}, k=10) == {
        "queries": 0, "ndcg@10": 0.0, "recall@10": 0.0, "mrr@10": 0.0
    }


def test_read_qrels_parses_tsv(tmp_path):
    path = tmp_path / "qrels.tsv"
    path.write_text("query-id\tcorpus-id\tscore\nq1\tdoc1\t1\n", encoding="utf-8")
    assert _read_qrels(path) == {"q1": {"doc1": 1}}


def test_read_qrels_rejects_wrong_header(tmp_path):
    path = tmp_path / "bad.tsv"
    path.write_text("query\tdoc\trelevance\nq1\tdoc1\t1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unexpected qrels header"):
        _read_qrels(path)


def test_read_jsonl_uses_string_ids(tmp_path):
    path = tmp_path / "queries.jsonl"
    path.write_text(json.dumps({"_id": 7, "text": "claim"}) + "\n", encoding="utf-8")
    assert _read_jsonl(path) == {"7": {"_id": 7, "text": "claim"}}


def test_split_validation_rejects_leakage():
    with pytest.raises(ValueError, match="leakage"):
        validate_qrels_splits({"q1": {}}, {"q1": {}}, {"q1": "query"})


def test_split_validation_rejects_missing_query():
    with pytest.raises(KeyError, match="absent"):
        validate_qrels_splits({"q1": {}}, {"q2": {}}, {"q1": "query"})


def test_valid_layout_requires_all_four_files(tmp_path):
    (tmp_path / "corpus.jsonl").touch()
    assert not _valid_layout(tmp_path)
    (tmp_path / "queries.jsonl").touch()
    (tmp_path / "qrels").mkdir()
    (tmp_path / "qrels" / "train.tsv").touch()
    (tmp_path / "qrels" / "test.tsv").touch()
    assert _valid_layout(tmp_path)


def test_safe_extract_rejects_path_traversal(tmp_path):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../outside.txt", "unsafe")
    with pytest.raises(ValueError, match="Unsafe path"):
        _safe_extract(archive, tmp_path / "destination")


def test_huggingface_mirror_downloads_expected_files(tmp_path, monkeypatch):
    def fake_urlretrieve(url, target):
        target = __import__("pathlib").Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.name.endswith(".jsonl"):
            target.write_text('{"_id":"x","text":"sample"}\n', encoding="utf-8")
        else:
            target.write_text("query-id\tcorpus-id\tscore\nq\td\t1\n", encoding="utf-8")
    monkeypatch.setattr("run_scifact_benchmark.urllib.request.urlretrieve", fake_urlretrieve)
    target = tmp_path / "scifact"
    _download_hf_mirror(target)
    assert _valid_layout(target)
