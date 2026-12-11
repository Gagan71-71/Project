import json
from hashlib import sha256
from pathlib import Path

import pytest
import sycophancy_search.fast_pdf_extraction as pdf_extraction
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


def test_pdf_cache_identity_includes_ocr_dpi_and_native_text_threshold(tmp_path, monkeypatch):
    pdf = tmp_path / "source.pdf"
    pdf.write_bytes(b"stable source bytes")
    cache = tmp_path / "cache"
    ocr_calls = []

    def fake_native_extract(path):
        return ([{"page": 1, "text": "short", "method": "pymupdf",
                  "tables": [], "embedded_images": []}], 1)

    def fake_ocr_page(path, page_index, lang, dpi):
        ocr_calls.append(dpi)
        return f"ocr output at {dpi} dpi"

    monkeypatch.setattr(pdf_extraction, "_native_extract", fake_native_extract)
    monkeypatch.setattr(pdf_extraction, "_ocr_page", fake_ocr_page)

    native_only = extract_pdf(
        pdf, cache_dir=cache, ocr_if_needed=True, ocr_dpi=180, min_native_chars=5,
    )
    ocr_300 = extract_pdf(
        pdf, cache_dir=cache, ocr_if_needed=True, ocr_dpi=300, min_native_chars=6,
    )
    ocr_180 = extract_pdf(
        pdf, cache_dir=cache, ocr_if_needed=True, ocr_dpi=180, min_native_chars=6,
    )
    cached_ocr_180 = extract_pdf(
        pdf, cache_dir=cache, ocr_if_needed=True, ocr_dpi=180, min_native_chars=6,
    )

    assert native_only["pages"][0]["method"] == "pymupdf"
    assert ocr_300["pages"][0]["text"] == "ocr output at 300 dpi"
    assert ocr_180["pages"][0]["text"] == "ocr output at 180 dpi"
    assert ocr_calls == [300, 180]
    assert cached_ocr_180["cache_hit"] is True
    assert cached_ocr_180["pages"][0]["text"] == "ocr output at 180 dpi"


def test_corrupt_or_tampered_pdf_cache_is_rebuilt_from_source(tmp_path, monkeypatch):
    pdf = tmp_path / "source.pdf"
    pdf.write_bytes(b"stable source bytes")
    cache = tmp_path / "cache"
    native_calls = []

    def fake_native_extract(path):
        native_calls.append(path.read_bytes())
        return ([{"page": 1, "text": "original extracted passage",
                  "method": "pymupdf", "tables": [], "embedded_images": []}], 1)

    monkeypatch.setattr(pdf_extraction, "_native_extract", fake_native_extract)

    first = extract_pdf(pdf, cache_dir=cache, ocr_if_needed=False)
    cache_file = next(cache.glob("*.json"))
    envelope = json.loads(cache_file.read_text(encoding="utf-8"))
    envelope["payload"]["pages"][0]["text"] = "tampered extracted passage"
    cache_file.write_text(json.dumps(envelope), encoding="utf-8")

    rebuilt = extract_pdf(pdf, cache_dir=cache, ocr_if_needed=False)
    cached = extract_pdf(pdf, cache_dir=cache, ocr_if_needed=False)

    assert first["cache_hit"] is False
    assert rebuilt["cache_hit"] is False
    assert rebuilt["pages"][0]["text"] == "original extracted passage"
    assert len(native_calls) == 2
    assert cached["cache_hit"] is True


def test_truncated_pdf_cache_is_treated_as_a_miss(tmp_path, monkeypatch):
    pdf = tmp_path / "source.pdf"
    pdf.write_bytes(b"stable source bytes")
    cache = tmp_path / "cache"
    native_calls = []

    def fake_native_extract(path):
        native_calls.append(True)
        return ([{"page": 1, "text": "recovered from the original PDF",
                  "method": "pymupdf", "tables": [], "embedded_images": []}], 1)

    monkeypatch.setattr(pdf_extraction, "_native_extract", fake_native_extract)
    extract_pdf(pdf, cache_dir=cache, ocr_if_needed=False)
    next(cache.glob("*.json")).write_text("{truncated", encoding="utf-8")

    rebuilt = extract_pdf(pdf, cache_dir=cache, ocr_if_needed=False)

    assert rebuilt["cache_hit"] is False
    assert rebuilt["pages"][0]["text"] == "recovered from the original PDF"
    assert len(native_calls) == 2


def test_pdf_changed_during_extraction_is_rejected(tmp_path, monkeypatch):
    pdf = tmp_path / "source.pdf"
    pdf.write_bytes(b"original PDF bytes")

    def mutating_native_extract(path):
        path.write_bytes(b"changed PDF bytes")
        return ([{"page": 1, "text": "text extracted from the old bytes",
                  "method": "pymupdf", "tables": [], "embedded_images": []}], 1)

    monkeypatch.setattr(pdf_extraction, "_native_extract", mutating_native_extract)

    with pytest.raises(RuntimeError, match="PDF changed during extraction"):
        extract_pdf(pdf, ocr_if_needed=False)


@pytest.mark.parametrize("options", [
    {"ocr_if_needed": 1},
    {"ocr_lang": ""},
    {"ocr_lang": " eng "},
    {"ocr_dpi": 0},
    {"ocr_dpi": True},
    {"min_native_chars": -1},
    {"min_native_chars": True},
])
def test_pdf_extraction_rejects_invalid_cache_affecting_options(tmp_path, options):
    pdf = tmp_path / "source.pdf"
    pdf.write_bytes(b"source")

    with pytest.raises(ValueError):
        if "ocr_if_needed" in options:
            extract_pdf(pdf, **options)
        else:
            extract_pdf(pdf, ocr_if_needed=False, **options)


@pytest.mark.parametrize("options", [
    {"chunk_chars": 0},
    {"chunk_chars": -1},
    {"chunk_chars": True},
    {"chunk_chars": 200.5},
    {"chunk_chars": "400"},
    {"overlap": -1},
    {"overlap": True},
    {"overlap": 1400},
])
def test_evidence_chunking_rejects_invalid_chunk_and_overlap_options(options):
    extraction = {
        "file_sha256": "f" * 64,
        "pages": [{"page": 1, "text": "x" * 500, "method": "pymupdf"}],
    }
    with pytest.raises(ValueError):
        to_evidence_chunks(extraction, **options)


def test_evidence_chunking_rejects_mismatched_supplied_page_hash_and_lengths():
    page_text = "A Unicode 🙂 passage with exact source text and offsets."
    base_page = {
        "page": 1,
        "text": page_text,
        "method": "pymupdf",
        "page_text_sha256": sha256(page_text.encode("utf-8")).hexdigest(),
        "characters": len(page_text),
        "page_text_length": len(page_text),
    }
    valid = to_evidence_chunks({"file_sha256": "f" * 64, "pages": [base_page]})
    assert valid[0]["page_text_sha256"] == base_page["page_text_sha256"]

    for changed in (
        {**base_page, "page_text_sha256": "0" * 64},
        {**base_page, "characters": len(page_text) + 1},
        {**base_page, "page_text_length": len(page_text) + 1},
        {**base_page, "characters": True},
    ):
        with pytest.raises(ValueError, match="Page 1"):
            to_evidence_chunks({"file_sha256": "f" * 64, "pages": [changed]})


@pytest.mark.parametrize("page_numbers", [
    [0],
    [True],
    ["1"],
    [1, 1],
    [2, 1],
])
def test_evidence_chunking_rejects_invalid_or_ambiguous_page_numbers(page_numbers):
    pages = [
        {"page": number, "text": f"Source passage for page {index}." * 12, "method": "pymupdf"}
        for index, number in enumerate(page_numbers)
    ]
    with pytest.raises(ValueError, match="page numbers"):
        to_evidence_chunks({"file_sha256": "f" * 64, "pages": pages})


def test_evidence_chunking_rejects_malformed_page_records_and_methods():
    with pytest.raises(ValueError, match="mapping"):
        to_evidence_chunks({"pages": ["not-a-page"]})
    with pytest.raises(ValueError, match="extraction method"):
        to_evidence_chunks({
            "pages": [{"page": 1, "text": "A source passage.", "method": " pymupdf"}],
        })
