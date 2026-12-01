"""Deterministic provenance and ranking-contract regressions for IASR/PRI evidence."""

from __future__ import annotations

import hashlib
import itertools

import pytest

from sycophancy_search.evidence_intelligence import (
    EvidenceIntelligence,
    EvidenceItem,
    retrieve_candidates,
)


def _supports(claim, item):
    return {
        "relation": "supports",
        "evidence_ids": [item.evidence_id],
        "confidence": 0.9,
        "rationale": "Deterministic fixture only.",
    }


def test_candidate_selection_preserves_document_and_passage_provenance():
    passage = "Unicode 🙂 passage: aspirin reduced stroke risk in the trial."
    row = {
        "evidence_id": "pdf-p4-1",
        "paper_id": "paper-1",
        "title": "Aspirin trial",
        "text": passage,
        "doi": "https://doi.org/10.1234/Trial",
        "url": "https://journal.example/article?id=7&utm_source=fixture",
        "document_sha256": "ab" * 32,
        "page": "4",
        "page_end": 4,
        "char_start": 120,
        "char_end": 120 + len(passage),
        "offset_unit": "unicode_code_points",
        "extraction_method": "pymupdf",
        "page_text_sha256": "cd" * 32,
        "matched_terms": ["aspirin", "stroke"],
    }

    candidate = retrieve_candidates(
        "aspirin stroke", [EvidenceItem.from_dict(row)], top_k=1
    )[0]

    assert candidate["doi"] == row["doi"]
    assert candidate["url"] == row["url"]
    assert candidate["document_sha256"] == row["document_sha256"]
    assert (candidate["page"], candidate["page_end"]) == (4, 4)
    assert (candidate["char_start"], candidate["char_end"]) == (
        120, 120 + len(passage)
    )
    assert candidate["offset_unit"] == "unicode_code_points"
    assert candidate["extraction_method"] == "pymupdf"
    assert candidate["passage_sha256"] == hashlib.sha256(
        passage.encode("utf-8")
    ).hexdigest()
    assert candidate["provenance"] == {
        "page_text_sha256": "cd" * 32,
        "matched_terms": ["aspirin", "stroke"],
    }


def test_supplied_numeric_zero_identifier_is_preserved():
    item = EvidenceItem.from_dict({
        "evidence_id": 0,
        "paper_id": "paper-0",
        "text": "A source passage.",
    })
    assert item.evidence_id == "0"
    assert item.evidence_id_origin == "supplied"


def test_absent_identifier_is_labelled_as_derived():
    item = EvidenceItem.from_dict({
        "paper_id": "paper-1",
        "text": "A source passage.",
    })
    assert item.evidence_id
    assert item.evidence_id_origin == "derived_content_hash"


def test_passage_hash_mismatch_is_rejected():
    with pytest.raises(ValueError, match="Passage hash does not match"):
        EvidenceItem.from_dict({
            "evidence_id": "e1",
            "text": "Original passage.",
            "passage_sha256": "0" * 64,
        })


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"page": 0}, "positive integer page"),
        ({"page": True}, "positive integer page"),
        ({"page": "2.5"}, "positive integer page"),
        ({"page": 4, "page_end": 3}, "page_end must not precede"),
        ({"char_start": -1}, "non-negative integer character offset"),
        ({"char_start": True}, "non-negative integer character offset"),
        ({"char_start": 8, "char_end": 7}, "char_end must not precede"),
        ({"document_sha256": "1234"}, "64-character hexadecimal digest"),
    ],
)
def test_invalid_source_locations_and_document_hashes_are_rejected(overrides, message):
    row = {"evidence_id": "e1", "paper_id": "p1", "text": "A passage."}
    row.update(overrides)
    with pytest.raises(ValueError, match=message):
        EvidenceItem.from_dict(row)


def test_non_json_safe_extra_provenance_is_rejected():
    with pytest.raises(ValueError, match="JSON-serializable"):
        EvidenceItem.from_dict({
            "evidence_id": "e1",
            "text": "A passage.",
            "custom_provenance": object(),
        })


def test_title_only_and_empty_records_are_excluded_with_reasons():
    calls = []

    def verifier(claim, item):
        calls.append(item.evidence_id)
        return _supports(claim, item)

    result = EvidenceIntelligence(verifier).assess_claim(
        "Aspirin reduces stroke risk",
        [
            {
                "evidence_id": "title-1",
                "paper_id": "p1",
                "title": "Aspirin and stroke",
                "text": "Aspirin and stroke",
            },
            {
                "evidence_id": "metadata-1",
                "paper_id": "p2",
                "source": "metadata",
                "text": "Aspirin reduces stroke risk",
            },
            {"evidence_id": "empty-1", "paper_id": "p3", "text": "  "},
            {
                "evidence_id": "passage-1",
                "paper_id": "p4",
                "source": "abstract",
                "text": "Aspirin reduced stroke risk in the randomized trial.",
            },
        ],
    )

    assert calls == ["passage-1"]
    assert result["verdict"] == "supported"
    assert result["excluded_evidence"] == [
        {
            "evidence_id": "title-1",
            "reason": "title_only_metadata_not_passage_evidence",
        },
        {
            "evidence_id": "metadata-1",
            "reason": "title_only_metadata_not_passage_evidence",
        },
        {"evidence_id": "empty-1", "reason": "empty_text"},
    ]


def test_semantic_ties_are_ranked_by_evidence_id_independent_of_input_order():
    items = [EvidenceItem(eid, "p1", "A passage about aspirin.") for eid in ("c", "a", "b")]

    class TiedRetriever:
        def search(self, claim, top_k):
            return [
                {"evidence_id": eid, "retrieval_score": 0.5, "retrieval_mode": "semantic"}
                for eid in ("c", "a", "b")
            ]

    rankings = {
        tuple(row["evidence_id"] for row in retrieve_candidates(
            "aspirin", list(permutation), top_k=3, retriever=TiedRetriever()
        ))
        for permutation in itertools.permutations(items)
    }
    assert rankings == {("a", "b", "c")}

    candidates = retrieve_candidates(
        "aspirin", items, top_k=3, retriever=TiedRetriever()
    )
    assert [row["rank"] for row in candidates] == [1, 2, 3]
    assert [row["score_status"] for row in candidates] == [
        "available", "available", "available"
    ]


def test_lexical_fallback_ranks_on_the_same_rounded_score_it_reports():
    items = [
        EvidenceItem("b", "p1", "aspirin stroke treatment"),
        EvidenceItem("a", "p1", "aspirin stroke treatment"),
    ]
    candidates = retrieve_candidates("aspirin stroke", items, top_k=2)
    assert [row["evidence_id"] for row in candidates] == ["a", "b"]
    assert [row["rank"] for row in candidates] == [1, 2]
    assert all(row["score_status"] == "available" for row in candidates)
