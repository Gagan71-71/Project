"""Local PDF screening. PDFs must be supplied by the user or lawfully accessible."""
from pathlib import Path
from .ranker import score_paper


def extract_pdf_text(path):
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("Install pypdf with: pip install pypdf") from exc
    reader = PdfReader(str(path))
    pages = []
    for page in reader.pages:
        try: pages.append(page.extract_text() or "")
        except Exception: pages.append("")
    return "\n".join(pages), len(reader.pages)


def screen_pdf(path, query="Sycophancy in AI"):
    text, pages = extract_pdf_text(path)
    paper = {"title": Path(path).stem, "abstract": "", "full_text": text}
    result = score_paper(paper, query)
    result.update({"file": Path(path).name, "pages": pages, "characters_extracted": len(text),
                   "screening_note": "Local PDF text extraction; scanned image-only PDFs require OCR and are not silently treated as empty evidence."})
    return result
