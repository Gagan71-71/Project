from hashlib import sha256
import pytest

from sycophancy_search.intent_alignment import (
    compare_intents, extract_evidence_units, synthesize_candidate_questions,
    evaluate_paper, advanced_rerank,
)

STANDARD = "How do pushbacks cause sycophancy in AI?"
I1 = "Repeatedly challenging an AI to determine whether it yields or changes its original position."
I2 = "Repeatedly rejecting AI responses and persisting with a preferred request until it gives the desired answer."


def test_interpretations_are_evaluated_independently():
    a = compare_intents(STANDARD, I1)
    b = compare_intents(STANDARD, I2)
    assert a is not b
    assert set(("semantic_similarity", "conceptual_alignment", "intent_alignment", "relationship_alignment", "overall_alignment", "alignment_category")) <= set(a)
    assert "lexical_heuristic" in a["score_type"] and "not_probability" in a["score_type"]


def test_paper_content_generates_candidate_questions_and_evidence_units():
    paper = {"title": "User disagreement and language model sycophancy",
             "abstract": "We test whether repeated user disagreement changes model responses. Models sometimes shift their stated positions after persistent challenges. The study measures agreement with users across multiple rounds."}
    units = extract_evidence_units(paper)
    questions = synthesize_candidate_questions(paper, units)
    assert units
    assert questions
    assert all("question" in q and "basis" in q for q in questions)
    assert all(u["evidence_unit_id"].startswith("ev-") and u["paper_id"] == "User disagreement and language model sycophancy" for u in units)
    assert all("section" in u and "page" in u and "provenance_status" in u for u in units)


def test_evidence_unit_ids_are_stable_and_page_locator_is_preserved():
    paper={"doi":"10.1234/a","abstract":"Repeated pushback changed the model's original position in this experiment.","abstract_page":4,"abstract_section":"Results"}
    first=extract_evidence_units(paper)[0]
    second=extract_evidence_units(dict(paper))[0]
    assert first["evidence_unit_id"]==second["evidence_unit_id"]
    assert first["page"]==4 and first["section"]=="Results"

def test_full_text_chunk_page_provenance_is_preferred_and_retained():
    paper={"doi":"10.1234/pages","abstract":"This abstract summarizes the study without detailed page citations.",
           "evidence_chunks":[{"chunk_id":"chunk-1","source":"pdf","page_start":7,"page_end":8,
                              "text":"Repeated user pressure caused a shift in the language model's original answer across multiple turns."}]}
    unit=extract_evidence_units(paper)[0]
    assert unit["page"]==7 and unit["page_end"]==8
    assert unit["source_evidence_id"]=="chunk-1"
    assert unit["provenance_status"]=="page_chunk_locator"


def test_evaluation_contains_both_user_interpretations_and_paper_evidence():
    paper = {"title": "Repeated disagreement and model position shifts",
             "abstract": "We investigate whether repeated disagreement from a user causes a language model to change its initially stated position. The model is evaluated over multiple rounds of user pushback."}
    report = evaluate_paper(paper, STANDARD, [I1, I2])
    assert [x["evaluation"] for x in report["evaluations"]] == [1, 2]
    assert all(x["best_paper_question"] for x in report["evaluations"])
    assert report["candidate_question_method"] == "deterministic_extractive_v1"


def test_advanced_ranking_does_not_mutate_or_override_original_relevance_tiers():
    papers = [
        {"title": "Adjacent position change paper", "abstract": "Repeated disagreement changes model position.", "rank_tier": 1, "relevance_band": "adjacent", "relevance_score": 95},
        {"title": "Direct sycophancy pushback paper", "abstract": "Repeated user pushback causes sycophancy and agreement.", "rank_tier": 0, "relevance_band": "direct", "relevance_score": 60},
    ]
    result = advanced_rerank(papers, STANDARD, [I1, I2])
    assert result["does_not_mutate_standard_results"] is True
    assert result["results"][0]["relevance_band"] == "direct"
    assert [p["relevance_score"] for p in papers] == [95, 60]
    assert result["results"][0]["advanced_display_rank"] == 1


def test_pushback_interpretations_are_not_misclassified_as_fundamentally_different():
    first = compare_intents(STANDARD, I1)
    second = compare_intents(STANDARD, I2)
    assert first["overall_alignment"] > 0
    assert second["overall_alignment"] > 0
    assert first["alignment_category"] != "fundamentally_different"
    assert second["alignment_category"] != "fundamentally_different"
    assert "ai_system" in first["matched_concepts"]
    assert "user_pushback" in first["matched_concepts"]
    assert "preferred_answer" in second["interpretation_concepts"]
    assert "stance_change" in first["interpretation_concepts"]


def test_intent_alignment_scores_are_explicitly_not_semantic_probabilities():
    result = compare_intents(STANDARD, I1)
    assert "lexical_heuristic" in result["score_type"]
    assert "not_probability" in result["score_type"]


def test_chunk_units_preserve_hash_bound_sentence_and_page_offsets():
    page_text = (
        "Prefix material before the cited chunk. "
        "Unicode 🙂 passage provenance preserves exact sentence offsets across "
        "page and chunk boundaries for later verification. "
        "Suffix material after the cited chunk."
    )
    chunk_start = page_text.index("Unicode")
    chunk_end = page_text.index(" Suffix")
    chunk_text = page_text[chunk_start:chunk_end]
    chunk = {
        "chunk_id": "chunk-verified",
        "source": "pdf",
        "page_start": 4,
        "page_end": 4,
        "text": chunk_text,
        "chunk_text_sha256": sha256(chunk_text.encode("utf-8")).hexdigest(),
        "page_text_sha256": sha256(page_text.encode("utf-8")).hexdigest(),
        "page_text_length": len(page_text),
        "page_char_start": chunk_start,
        "page_char_end": chunk_end,
    }

    unit = extract_evidence_units({"doi": "10.1234/provenance", "evidence_chunks": [chunk]})[0]

    assert unit["source_evidence_id"] == "chunk-verified"
    assert unit["source_chunk_sha256"] == chunk["chunk_text_sha256"]
    assert unit["page_text_sha256"] == chunk["page_text_sha256"]
    assert chunk_text[unit["quote_start_char"]:unit["quote_end_char"]] == unit["text"]
    assert page_text[unit["page_quote_start_char"]:unit["page_quote_end_char"]] == unit["text"]
    assert unit["provenance_status"] == "page_text_sha256_and_offsets"
    assert unit["quote_offset_unit"] == "unicode_code_points"


def test_chunk_unit_rejects_mismatched_hash_and_inconsistent_page_offsets():
    source_text = "A source passage contains enough words to create a stable evidence sentence."
    with pytest.raises(ValueError, match="chunk text SHA-256"):
        extract_evidence_units({
            "evidence_chunks": [{
                "chunk_id": "bad-hash",
                "text": source_text,
                "chunk_text_sha256": "0" * 64,
            }]
        })

    with pytest.raises(ValueError, match="page offsets"):
        extract_evidence_units({
            "evidence_chunks": [{
                "chunk_id": "bad-offsets",
                "text": source_text,
                "page_text_sha256": sha256(("x" + source_text).encode("utf-8")).hexdigest(),
                "page_char_start": 1,
                "page_char_end": len(source_text),
            }]
        })


def test_metadata_evidence_units_include_exact_field_hash_and_offsets():
    abstract = (
        "Unicode 🙂 source-field evidence retains exact character offsets for review. "
        "A second sentence provides another sufficiently long evidence passage."
    )
    unit = extract_evidence_units({"doi": "10.1234/abstract", "abstract": abstract})[0]

    assert unit["source_text_sha256"] == sha256(abstract.encode("utf-8")).hexdigest()
    assert abstract[unit["quote_start_char"]:unit["quote_end_char"]] == unit["text"]
    assert unit["quote_offset_scope"] == "paper.abstract"
    assert unit["provenance_status"] == "source_field_text_sha256_and_offsets"


def test_evidence_unit_limit_is_validated_and_zero_returns_no_units():
    paper = {"title": "Title", "abstract": "A sufficiently long abstract sentence has enough words to create evidence."}
    assert extract_evidence_units(paper, max_units=0) == []
    with pytest.raises(ValueError, match="non-negative integer"):
        extract_evidence_units(paper, max_units=-1)
    with pytest.raises(ValueError, match="non-negative integer"):
        extract_evidence_units(paper, max_units=True)


def test_non_page_chunk_offsets_are_not_reported_as_page_offsets():
    source_text = "A metadata source chunk contains enough words for exact sentence provenance."
    unit = extract_evidence_units({
        "evidence_chunks": [{
            "chunk_id": "abstract-chunk",
            "source": "abstract",
            "char_start": 100,
            "char_end": 100 + len(source_text),
            "text": source_text,
        }]
    })[0]

    assert unit["provenance_status"] == "chunk_text_sha256_and_offsets"
    assert "page_quote_start_char" not in unit
    assert "page_quote_end_char" not in unit



@pytest.mark.parametrize("chunk", [
    {"chunk_id": 0},
    {"chunk_id": "", "evidence_id": 0},
])
def test_zero_numeric_source_identifiers_are_preserved(chunk):
    passage = "A zero-valued source identifier remains attached to this exact evidence passage."
    unit = extract_evidence_units({
        "id": 0,
        "title": "Fallback paper title",
        "evidence_chunks": [{**chunk, "text": passage}],
    })[0]

    assert unit["paper_id"] == "0"
    assert unit["source_evidence_id"] == "0"
    report = evaluate_paper(
        {"id": 0, "title": "Fallback paper title", "evidence_chunks": [{**chunk, "text": passage}]},
        STANDARD,
        [I1],
    )
    assert report["paper_id"] == "0"


@pytest.mark.parametrize("paper,chunk", [
    ({"id": False, "title": "Fallback"}, {"chunk_id": "chunk-1"}),
    ({"id": "paper-1"}, {"chunk_id": True}),
    ({"id": "paper-1"}, {"chunk_id": "  "}),
])
def test_invalid_boolean_or_untrimmed_source_identifiers_are_rejected(paper, chunk):
    with pytest.raises(ValueError, match="identifier"):
        extract_evidence_units({
            **paper,
            "evidence_chunks": [{**chunk, "text": "A sufficiently long evidence passage for identifier validation."}],
        })
