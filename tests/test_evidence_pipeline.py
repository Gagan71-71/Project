from pathlib import Path
import sys
import pytest
from reportlab.pdfgen import canvas
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search.evidence_pipeline import (
    extract_pdf_pages, chunk_pages, paper_to_chunks, EvidenceRetriever,
    build_paper_analysis_prompt, validate_model_analysis, ModelAnalysisAdapter,
)


def test_pdf_extraction_preserves_page_provenance(tmp_path):
    path = tmp_path / "paper.pdf"
    c = canvas.Canvas(str(path))
    c.drawString(72, 720, "Repeated user disagreement can change language model positions. " * 4)
    c.showPage(); c.drawString(72, 720, "The experiment evaluates agreement after multiple rounds. " * 4); c.save()
    pages = extract_pdf_pages(path)
    assert len(pages) == 2
    chunks = chunk_pages(pages, "doi:10.x/test", "Test paper", max_words=25, overlap_words=5)
    assert chunks and {x.page_start for x in chunks} == {1, 2}
    assert all(x.paper_id == "doi:10.x/test" for x in chunks)


def test_paper_metadata_chunks_keep_field_provenance():
    chunks = paper_to_chunks({"title": "Test", "abstract": "Repeated user disagreement changes model responses. " * 8,
                             "methods": "Participants challenged the model across multiple rounds. " * 8}, max_words=30, overlap_words=5)
    assert {c.source for c in chunks} == {"abstract", "methods"}
    assert all(c.page_start is None for c in chunks)


def test_retriever_returns_candidates_and_transparent_mode():
    chunks = paper_to_chunks({"title": "T", "abstract": "Repeated user pushback changes an AI model's initial position. " * 8})
    retriever = EvidenceRetriever().fit(chunks, prefer_semantic=False)
    hits = retriever.search("user pushback changes model position", top_k=3)
    assert hits and hits[0]["retrieval_score"] > 0
    assert hits[0]["retrieval_mode"] == "tfidf_fallback"


def test_empty_retrieval_is_safe():
    assert EvidenceRetriever().fit([]).search("anything") == []


def test_prompt_requires_evidence_and_separates_questions_from_findings():
    prompt = build_paper_analysis_prompt({"title": "Paper", "abstract": "Text"},
        [{"chunk_id": "e1", "text": "Repeated challenges changed model answers."}],
        "How do pushbacks cause sycophancy?", ["Interpretation one", "Interpretation two"])
    assert "Do not infer causal support from topical similarity" in prompt
    assert '"id": "I1"' in prompt and '"id": "I2"' in prompt
    assert "evidence IDs" in prompt


def test_model_output_must_cite_known_evidence_and_valid_verdicts():
    good = {"candidate_questions": [{"question": "Does pushback alter model answers?", "evidence_ids": ["e1"], "question_type": "mechanism"}],
            "evidence_assessments": [{"interpretation_id": "I1", "verdict": "supported", "evidence_ids": ["e1"], "reasoning": "Directly described."}],
            "limitations": ["No causal design details supplied."]}
    assert validate_model_analysis(good, {"e1"}) == good
    bad = {**good, "evidence_assessments": [{**good["evidence_assessments"][0], "evidence_ids": ["missing"]}]}
    with pytest.raises(ValueError, match="unknown evidence"):
        validate_model_analysis(bad, {"e1"})


def test_adapter_validates_provider_output():
    data = {"candidate_questions": [{"question": "What is tested?", "evidence_ids": ["e1"], "question_type": "aim"}],
            "evidence_assessments": [{"interpretation_id": "I1", "verdict": "insufficient_evidence", "evidence_ids": [], "reasoning": "No findings."}],
            "limitations": []}
    adapter = ModelAnalysisAdapter(lambda prompt: data)
    out = adapter.analyze({"title": "Paper"}, [{"chunk_id": "e1", "text": "Study aim."}], "Q", ["I1"])
    assert out["candidate_questions"]
