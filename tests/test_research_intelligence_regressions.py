"""Regression tests for research-intelligence defects found on de95b27.

Each test here exercises an API that already existed on the baseline and
failed (or crashed) there; see TEST_EVIDENCE.md for the baseline run.
"""
from __future__ import annotations

import itertools
import json
import sys

import pytest

from sycophancy_search.benchmark import _evaluate_rows
from sycophancy_search.evidence_intelligence import EvidenceIntelligence, EvidenceItem, retrieve_candidates
from sycophancy_search.evidence_pipeline import EvidenceChunk, EvidenceRetriever
from sycophancy_search.research_intelligence_workflows import build_research_intelligence_report


def _supports(claim, item):
    return {"relation": "supports", "confidence": 0.9, "rationale": "fixture", "evidence_ids": [item.evidence_id]}


# --- Provenance carried through retrieval ---------------------------------

def test_candidates_preserve_document_identity_offsets_and_passage_hash():
    row = {"evidence_id": "e1", "paper_id": "paper", "text": "aspirin reduces stroke risk",
           "doi": "10.1234/abc", "url": "https://example.org/a", "document_sha256": "ab" * 32,
           "page": 4, "char_start": 12, "char_end": 39, "extraction_method": "pymupdf"}
    candidate = retrieve_candidates("aspirin stroke", [EvidenceItem.from_dict(row)], top_k=1)[0]
    assert candidate["doi"] == "10.1234/abc"
    assert candidate["url"] == "https://example.org/a"
    assert candidate["document_sha256"] == "ab" * 32
    assert (candidate["page"], candidate["char_start"], candidate["char_end"]) == (4, 12, 39)
    assert len(candidate["passage_sha256"]) == 64
    assert candidate["extraction_method"] == "pymupdf"


def test_supplied_falsy_evidence_id_is_preserved_not_replaced():
    assert EvidenceItem.from_dict({"evidence_id": 0, "text": "t"}).evidence_id == "0"


def test_page_numbers_are_normalized_to_integers():
    assert EvidenceItem.from_dict({"evidence_id": "e", "text": "t", "page": "3"}).page == 3


# --- Deterministic ranking -------------------------------------------------

def test_tfidf_retriever_ranking_is_independent_of_input_order():
    chunks = [EvidenceChunk(cid, "p", "t", "alpha beta gamma delta", "pdf") for cid in ("d", "b", "a", "c")]
    rankings = {
        tuple(hit["chunk_id"] for hit in EvidenceRetriever().fit(list(perm), prefer_semantic=False).search("zzz", top_k=2))
        for perm in itertools.permutations(chunks)
    }
    assert rankings == {("a", "b")}


def test_tfidf_retriever_collapses_identical_duplicate_chunks():
    chunk = EvidenceChunk("a", "p", "t", "alpha beta", "pdf")
    hits = EvidenceRetriever().fit([chunk, chunk], prefer_semantic=False).search("alpha", top_k=5)
    assert [h["chunk_id"] for h in hits] == ["a"]


def test_semantic_hits_with_tied_scores_are_ranked_by_evidence_id():
    items = [EvidenceItem(eid, "p", "alpha passage") for eid in ("c", "a", "b")]

    class TiedRetriever:
        def search(self, claim, top_k):
            return [{"evidence_id": eid, "retrieval_score": 0.5, "retrieval_mode": "semantic"} for eid in ("c", "a", "b")]

    out = retrieve_candidates("alpha", items, top_k=3, retriever=TiedRetriever())
    assert [c["evidence_id"] for c in out] == ["a", "b", "c"]


# --- Abstention and passage evidence ----------------------------------------

def test_title_only_metadata_is_not_treated_as_passage_evidence():
    calls = []

    def verifier(claim, item):
        calls.append(item.evidence_id)
        return _supports(claim, item)

    out = EvidenceIntelligence(verifier).assess_claim("Aspirin prevents stroke", [
        {"evidence_id": "t1", "paper_id": "p1", "title": "Aspirin and stroke", "text": "Aspirin and stroke"},
        {"evidence_id": "t2", "paper_id": "p2", "title": "Other", "text": "Aspirin prevents stroke", "source": "metadata"},
    ])
    assert calls == []
    assert out["verdict"] == "insufficient_evidence"
    assert out["abstained"] is True


def test_contradictory_evidence_withholds_a_directional_conclusion():
    def verifier(claim, item):
        relation = "supports" if item.paper_id == "A" else "contradicts"
        return {"relation": relation, "confidence": 0.9, "rationale": "fixture", "evidence_ids": [item.evidence_id]}

    out = EvidenceIntelligence(verifier).assess_claim("X improves Y", [
        {"evidence_id": "s", "paper_id": "A", "text": "X improves Y"},
        {"evidence_id": "c", "paper_id": "B", "text": "X does not improve Y"},
    ])
    assert out["verdict"] == "mixed"
    assert out["conclusion_withheld"] is True
    assert "contradictory_evidence" in out["abstention_reasons"]


# --- Benchmark input validation ---------------------------------------------

@pytest.mark.parametrize("bad_row", [None, "string-row", 42, ["list"]])
def test_benchmark_counts_malformed_system_rows_instead_of_crashing(bad_row):
    out = _evaluate_rows([bad_row, {"title": "Relevant"}], [{"title": "Relevant", "label": 2}],
                         ks=(1,), gold_verified=True)
    assert out["malformed_returned_rows"] == 1
    assert out["metrics"]["1"]["precision_at_k"] == 1.0


def test_benchmark_counts_malformed_gold_rows_as_invalid():
    out = _evaluate_rows([], [None, "x", {"title": "Ok", "label": 2}])
    assert out["invalid_or_unlabelled_gold_rows"] == 2
    assert out["gold_pool_size"] == 1


def test_benchmark_reports_duplicate_returned_rows():
    out = _evaluate_rows([{"title": "Same"}, {"title": "Same"}], [])
    assert out["returned_unique"] == 1
    assert out["duplicate_returned_rows"] == 1


# --- Report identity ---------------------------------------------------------

def test_report_id_distinguishes_different_corpora_of_equal_size():
    a = build_research_intelligence_report("q", [{"doi": "10.1234/a", "title": "A"}])
    b = build_research_intelligence_report("q", [{"doi": "10.1234/b", "title": "B"}])
    assert a["report_id"] != b["report_id"]


def test_report_id_is_independent_of_record_order():
    papers = [{"doi": "10.1234/a", "title": "A"}, {"doi": "10.1234/b", "title": "B"}]
    assert (build_research_intelligence_report("q", papers)["report_id"]
            == build_research_intelligence_report("q", list(reversed(papers)))["report_id"])


# --- CLI ---------------------------------------------------------------------

def test_cli_compare_passes_the_gold_manifest_and_withholds_metrics_without_one(tmp_path, monkeypatch, capsys):
    from sycophancy_search import cli
    ours = tmp_path / "ours.csv"; ours.write_text("title\nA\n", encoding="utf-8")
    base = tmp_path / "base.csv"; base.write_text("title\nB\n", encoding="utf-8")
    output = tmp_path / "out.json"
    monkeypatch.setattr(sys, "argv", ["sycophancy-search", "compare", "--ours", str(ours),
                                      "--baseline", str(base), "--output", str(output)])
    cli.main()
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["independent_gold_evaluation"]["metrics_emitted"] is False
    assert result["ours"]["metrics"] == {}
