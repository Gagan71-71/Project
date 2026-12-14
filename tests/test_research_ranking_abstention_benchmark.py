"""Ranking reproducibility, abstention traceability and benchmark integrity tests."""
from __future__ import annotations

import itertools
import json
import shutil
from pathlib import Path

import pytest

from sycophancy_search.benchmark import compare, load_independent_gold
from sycophancy_search.benchmark_fixtures import build_fixture_manifest, verify_fixture_manifest
from sycophancy_search.evidence_intelligence import EvidenceIntelligence, EvidenceItem, retrieve_candidates
from sycophancy_search.evidence_pipeline import EvidenceChunk, EvidenceRetriever
from sycophancy_search.research_intelligence_workflows import corpus_fingerprint, verify_claim_against_corpus

ROOT = Path(__file__).resolve().parents[1]


def _items(ids, text="alpha beta passage"):
    return [EvidenceItem(eid, f"paper-{eid}", text) for eid in ids]


# --- Ranking -----------------------------------------------------------------

def test_lexical_ranking_is_identical_for_every_input_permutation_and_repeat():
    items = _items(["d", "b", "a", "c"]) + [EvidenceItem("z", "paper-z", "alpha beta gamma claim words")]
    rankings = set()
    for perm in itertools.permutations(items):
        for _ in range(2):
            rankings.add(tuple(c["evidence_id"] for c in retrieve_candidates("alpha beta gamma", list(perm), top_k=3)))
    assert rankings == {("z", "a", "b")}


def test_ranks_are_contiguous_and_scores_non_increasing():
    out = retrieve_candidates("alpha beta", _items(["a", "b"]) + [EvidenceItem("c", "p", "unrelated")], top_k=3)
    assert [c["rank"] for c in out] == [1, 2, 3]
    scores = [c["candidate_score"] for c in out]
    assert scores == sorted(scores, reverse=True)
    assert all(c["score_status"] == "available" for c in out)


@pytest.mark.parametrize("top_k, expected", [(0, 0), (1, 1), (2, 2), (10, 3)])
def test_top_k_bounds(top_k, expected):
    assert len(retrieve_candidates("alpha", _items(["a", "b", "c"]), top_k=top_k)) == expected


@pytest.mark.parametrize("top_k", [-1, 1.5, True, "3", None])
def test_invalid_top_k_is_rejected(top_k):
    with pytest.raises(ValueError):
        retrieve_candidates("alpha", _items(["a"]), top_k=top_k)


def test_semantic_hits_with_invalid_scores_fall_back_to_lexical():
    class BadRetriever:
        def search(self, claim, top_k):
            return [{"evidence_id": "a", "retrieval_score": float("nan")},
                    {"evidence_id": "b", "retrieval_score": True},
                    {"evidence_id": "c", "retrieval_score": "0.9"},
                    {"evidence_id": "a", "retrieval_score": None},
                    {"evidence_id": "unknown", "retrieval_score": 0.9}]
    out = retrieve_candidates("alpha", _items(["a", "b", "c"]), top_k=2, retriever=BadRetriever())
    assert [c["candidate_method"] for c in out] == ["lexical_fallback", "lexical_fallback"]
    assert [c["evidence_id"] for c in out] == ["a", "b"]


def test_semantic_duplicates_are_deduplicated_before_ranking():
    class DupRetriever:
        def search(self, claim, top_k):
            return [{"evidence_id": "b", "retrieval_score": 0.9}, {"evidence_id": "b", "retrieval_score": 0.95},
                    {"evidence_id": "a", "retrieval_score": 0.9}]
    out = retrieve_candidates("alpha", _items(["a", "b"]), top_k=5, retriever=DupRetriever())
    assert [(c["evidence_id"], c["candidate_score"]) for c in out] == [("a", 0.9), ("b", 0.9)]


def test_lexical_fallback_is_preserved_without_retriever():
    out = retrieve_candidates("alpha", _items(["a"]), top_k=1)
    assert out[0]["candidate_method"] == "lexical_fallback"


def test_tfidf_retriever_rejects_conflicting_duplicate_chunk_ids_and_bad_top_k():
    with pytest.raises(ValueError, match="Conflicting"):
        EvidenceRetriever().fit([EvidenceChunk("a", "p", "t", "one", "pdf"),
                                 EvidenceChunk("a", "p", "t", "two", "pdf")], prefer_semantic=False)
    retriever = EvidenceRetriever().fit([EvidenceChunk("a", "p", "t", "alpha", "pdf")], prefer_semantic=False)
    for bad in (0, True, 1.0):
        with pytest.raises(ValueError):
            retriever.search("alpha", top_k=bad)
    assert len(retriever.search("alpha", top_k=50)) == 1


def test_tfidf_retriever_repeated_fits_produce_identical_results():
    chunks = [EvidenceChunk(f"c{i}", "p", "t", f"alpha beta topic {i % 3}", "pdf") for i in range(9)]
    first = EvidenceRetriever().fit(chunks, prefer_semantic=False).search("alpha topic 1", top_k=5)
    for _ in range(3):
        assert EvidenceRetriever().fit(chunks, prefer_semantic=False).search("alpha topic 1", top_k=5) == first


# --- EvidenceItem validation ---------------------------------------------------

@pytest.mark.parametrize("row", [
    {"evidence_id": "e", "text": "t", "page": "3-4"},
    {"evidence_id": "e", "text": "t", "page": True},
    {"evidence_id": "e", "text": "t", "page": -2},
    {"evidence_id": "e", "text": "t", "page": 2, "page_end": 1},
    {"evidence_id": "e", "text": "t", "char_start": -1},
    {"evidence_id": "e", "text": "t", "char_start": 1.5},
    {"evidence_id": "e", "text": "t", "passage_sha256": "f" * 64},
    {"evidence_id": "e", "text": 5},
    {"evidence_id": False, "text": "t"},
    {"evidence_id": "e", "text": "t", "provenance": "not-a-mapping"},
    {"evidence_id": "e", "text": "t", "extra": float("nan")},
])
def test_evidence_item_rejects_invalid_provenance(row):
    with pytest.raises(ValueError):
        EvidenceItem.from_dict(row)


def test_evidence_item_keeps_unrecognised_provenance_and_aliases():
    item = EvidenceItem.from_dict({"chunk_id": "c", "text": "t", "file_sha256": "AB" * 32,
                                   "quote_start_char": 3, "quote_end_char": 4, "quote_offset_unit": "unicode_code_points",
                                   "source_url": "https://x.example/", "page_start": 2, "section": "Results"})
    assert (item.evidence_id, item.document_sha256, item.char_start, item.char_end) == ("c", "ab" * 32, 3, 4)
    assert (item.offset_unit, item.url, item.page) == ("unicode_code_points", "https://x.example/", 2)
    assert item.provenance == {"section": "Results"}


def test_missing_ids_are_derived_deterministically_and_labelled():
    a = EvidenceItem.from_dict({"paper_id": "p", "text": "same"})
    b = EvidenceItem.from_dict({"paper_id": "p", "text": "same"})
    assert a.evidence_id == b.evidence_id and a.evidence_id_origin == "derived_content_hash"
    assert EvidenceItem.from_dict({"evidence_id": "x", "text": "t"}).evidence_id_origin == "supplied"


# --- Abstention ----------------------------------------------------------------

def _verifier(mapping):
    def verify(claim, item):
        relation, confidence = mapping[item.evidence_id]
        return {"relation": relation, "confidence": confidence, "rationale": "fixture", "evidence_ids": [item.evidence_id]}
    return verify


def test_contradiction_keeps_both_sides_traceable():
    out = EvidenceIntelligence(_verifier({"s": ("supports", 0.9), "c": ("contradicts", 0.8)})).assess_claim(
        "X improves Y", [{"evidence_id": "s", "paper_id": "A", "text": "X improves Y strongly"},
                         {"evidence_id": "c", "paper_id": "B", "text": "X does not improve Y"}])
    assert out["support_evidence_ids"] == ["s"] and out["contradiction_evidence_ids"] == ["c"]
    assert set(out["evidence_ids"]) == {"s", "c"}
    assert out["directional_conclusion"] is None and out["conclusion_withheld"] is True
    assert {r["evidence_ids"][0] for r in out["relations"]} == {"s", "c"}


def test_low_confidence_only_evidence_abstains_with_reason():
    out = EvidenceIntelligence(_verifier({"s": ("supports", 0.3)})).assess_claim(
        "X improves Y", [{"evidence_id": "s", "paper_id": "A", "text": "X may improve Y"}])
    assert out["verdict"] == "insufficient_evidence" and out["abstained"] is True
    assert "no_confident_directional_evidence" in out["abstention_reasons"]
    assert out["evidence_ids"] == ["s"]


def test_partial_support_is_flagged_not_withheld():
    out = EvidenceIntelligence(_verifier({"s": ("supports", 0.9), "n": ("neutral", 0.9)})).assess_claim(
        "X improves Y", [{"evidence_id": "s", "paper_id": "A", "text": "X improves Y"},
                         {"evidence_id": "n", "paper_id": "B", "text": "Y was measured after X"}])
    assert out["verdict"] == "partially_supported"
    assert out["directional_conclusion"] == "supported_with_unresolved_evidence"
    assert out["conclusion_withheld"] is False and "unresolved_evidence" in out["abstention_reasons"]


def test_full_support_has_no_abstention_reasons():
    out = EvidenceIntelligence(_verifier({"s": ("supports", 0.9)})).assess_claim(
        "X improves Y", [{"evidence_id": "s", "paper_id": "A", "text": "X improves Y"}])
    assert out["verdict"] == "supported" and out["abstention_reasons"] == []
    assert out["directional_conclusion"] == "supported"


def test_no_verifier_and_no_passages_report_both_reasons_and_exclusions():
    out = EvidenceIntelligence().assess_claim("X improves Y", [
        {"evidence_id": "t", "title": "X and Y", "text": "X and Y"},
        {"evidence_id": "blank", "text": "   "}])
    assert out["abstention_reasons"] == ["no_verifier_configured", "no_passage_evidence"]
    assert {e["evidence_id"]: e["reason"] for e in out["excluded_evidence"]} == {
        "t": "title_only_metadata_not_passage_evidence", "blank": "empty_text"}


def test_verifier_cannot_cite_an_unsupplied_evidence_id():
    def inventing(claim, item):
        return {"relation": "supports", "confidence": 0.9, "rationale": "r", "evidence_ids": ["invented-id"]}
    with pytest.raises(ValueError, match="unknown evidence ID"):
        EvidenceIntelligence(inventing).assess_claim("X", [{"evidence_id": "real", "text": "X passage"}])


def test_workflow_candidate_mode_excludes_title_only_records():
    out = verify_claim_against_corpus("X improves Y", [
        {"evidence_id": "t", "title": "X improves Y", "text": "X improves Y"},
        {"evidence_id": "p", "text": "In the trial X improved Y."}])
    assert [c["evidence_id"] for c in out["candidates"]] == ["p"]
    assert out["excluded_evidence"] == [{"evidence_id": "t", "reason": "title_only_metadata_not_passage_evidence"}]
    assert out["conclusion_withheld"] is True


def test_corpus_fingerprint_tracks_passage_content():
    base = corpus_fingerprint("q", [{"doi": "10.1234/a"}], [{"evidence_id": "e", "text": "one"}])
    changed = corpus_fingerprint("q", [{"doi": "10.1234/a"}], [{"evidence_id": "e", "text": "two"}])
    assert base["fingerprint_sha256"] != changed["fingerprint_sha256"]
    assert base == corpus_fingerprint("q", [{"doi": "https://doi.org/10.1234/A"}], [{"evidence_id": "e", "text": "one"}])


# --- Benchmark integrity --------------------------------------------------------

def test_repository_benchmark_fixtures_match_their_manifest():
    result = verify_fixture_manifest(ROOT)
    assert result == {"valid": True, "checked": result["checked"], "modified": [], "missing": [],
                      "unlisted": [], "unsafe": []}
    assert result["checked"] >= 50


def test_fixture_manifest_detects_modified_missing_and_unlisted_files(tmp_path):
    for name in ("benchmark/a.csv", "benchmark/sub/b.json", "data/gold_labels.csv"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("title,label\nA,2\n", encoding="utf-8")
    manifest = build_fixture_manifest(tmp_path, reason="test")
    manifest_path = tmp_path / "benchmark" / "FIXTURE_MANIFEST.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    assert verify_fixture_manifest(tmp_path)["valid"] is True

    (tmp_path / "benchmark/a.csv").write_text("title,label\nA,1\n", encoding="utf-8")
    (tmp_path / "benchmark/sub/b.json").unlink()
    (tmp_path / "data/new.csv").write_text("x\n", encoding="utf-8")
    result = verify_fixture_manifest(tmp_path)
    assert (result["valid"], result["modified"], result["missing"], result["unlisted"]) == (
        False, ["benchmark/a.csv"], ["benchmark/sub/b.json"], ["data/new.csv"])


def test_fixture_manifest_ignores_crlf_conversion_and_requires_update_reason(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data/x.csv").write_bytes(b"a,b\n1,2\n")
    (tmp_path / "benchmark").mkdir()
    (tmp_path / "benchmark/FIXTURE_MANIFEST.json").write_text(
        json.dumps(build_fixture_manifest(tmp_path, reason="test")), encoding="utf-8")
    (tmp_path / "data/x.csv").write_bytes(b"a,b\r\n1,2\r\n")
    assert verify_fixture_manifest(tmp_path)["valid"] is True
    with pytest.raises(ValueError, match="reason"):
        build_fixture_manifest(tmp_path, reason=" ")


def test_provisional_gold_labels_cannot_authorize_metrics(tmp_path):
    gold = ROOT / "data" / "gold_labels.csv"
    with pytest.raises(ValueError):
        load_independent_gold(gold, None)
    ours = tmp_path / "ours.csv"; shutil.copy(ROOT / "data" / "system_results_example.csv", ours)
    with pytest.raises(ValueError, match="Both"):
        compare(ours, ours, gold)


def test_compare_records_input_digests_and_is_reproducible(tmp_path):
    ours = tmp_path / "ours.csv"; ours.write_text("title,doi\nA,10.1234/a\n", encoding="utf-8")
    base = tmp_path / "base.csv"; base.write_text("title,doi\nB,10.1234/b\n", encoding="utf-8")
    first, second = compare(ours, base), compare(ours, base)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first["inputs"]["ours"]["status"] == "read" and len(first["inputs"]["ours"]["sha256"]) == 64
    assert first["inputs"]["gold"] is None
    assert first["ours"]["metric_status"] == "unavailable_no_independent_blind_gold_manifest"
