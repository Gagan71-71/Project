from hashlib import sha256
from pathlib import Path
from reportlab.pdfgen import canvas
from sycophancy_search.fast_pdf_extraction import extract_pdf, to_evidence_chunks


def _make_pdf(path: Path):
    c = canvas.Canvas(str(path))
    c.drawString(72, 720, "A study of research methods and evidence extraction.")
    c.drawString(72, 700, "The paper reports a randomized experiment with measured outcomes.")
    c.showPage()
    c.drawString(72, 720, "Limitations include sample size and external validity.")
    c.save()


def test_native_pdf_extraction_has_page_provenance_and_cache(tmp_path):
    pdf = tmp_path / "sample.pdf"
    _make_pdf(pdf)
    cache = tmp_path / "cache"
    result = extract_pdf(pdf, ocr_if_needed=False, cache_dir=cache)
    assert result["page_count"] == 2
    assert result["characters_extracted"] > 50
    assert result["pages"][0]["page"] == 1
    cached = extract_pdf(pdf, ocr_if_needed=False, cache_dir=cache)
    assert cached["cache_hit"] is True


def test_evidence_chunks_keep_page_and_stable_ids(tmp_path):
    pdf = tmp_path / "sample.pdf"
    _make_pdf(pdf)
    result = extract_pdf(pdf, ocr_if_needed=False)
    chunks = to_evidence_chunks(result, chunk_chars=250, overlap=30)
    assert chunks
    assert all(x["page"] in {1, 2} for x in chunks)
    assert all(x["evidence_id"] and x["text"] for x in chunks)


def test_missing_pdf_raises(tmp_path):
    import pytest
    with pytest.raises(FileNotFoundError):
        extract_pdf(tmp_path / "missing.pdf")


def test_pymupdf_extracts_table_cells_when_layout_is_detectable(tmp_path):
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    pdf = tmp_path / "table.pdf"
    table = Table([["Measure", "Group A", "Group B"], ["Mean", "12", "18"], ["SD", "2", "3"]])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)]))
    SimpleDocTemplate(str(pdf)).build([Paragraph("Results", getSampleStyleSheet()["Normal"]), Spacer(1, 20), table])
    result = extract_pdf(pdf, ocr_if_needed=False)
    assert result["pages"][0]["tables"]
    assert result["pages"][0]["tables"][0]["rows"][1] == ["Mean", "12", "18"]


def test_evidence_chunks_bind_exact_page_text_hash_and_offsets():
    page_text = (
        "  Unicode 🙂 passage provenance keeps exact page offsets stable across "
        "extraction and later research workflows.  "
    )
    extraction = {
        "file_sha256": "f" * 64,
        "file_name": "source.pdf",
        "pages": [{"page": 3, "text": page_text, "method": "pymupdf"}],
    }

    chunks = to_evidence_chunks(extraction, chunk_chars=200, overlap=0)

    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk["page_text_sha256"] == sha256(page_text.encode("utf-8")).hexdigest()
    assert chunk["chunk_text_sha256"] == sha256(chunk["text"].encode("utf-8")).hexdigest()
    assert page_text[chunk["page_char_start"]:chunk["page_char_end"]] == chunk["text"]
    assert chunk["page_text_length"] == len(page_text)
    assert chunk["quote_offset_unit"] == "unicode_code_points"
