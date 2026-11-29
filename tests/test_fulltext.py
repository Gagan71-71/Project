import sys, tempfile, unittest
from pathlib import Path
from reportlab.pdfgen import canvas
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search.fulltext import extract_pdf_text, screen_pdf

class FullTextTests(unittest.TestCase):
    def test_local_pdf_extraction_and_screening(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "llm_sycophancy.pdf"
            c = canvas.Canvas(str(path)); c.drawString(72, 720, "Sycophancy in large language models")
            c.drawString(72, 700, "We evaluate RLHF and user belief agreement in AI assistants."); c.save()
            text, pages = extract_pdf_text(path)
            self.assertIn("large language models", text)
            self.assertEqual(pages, 1)
            scored = screen_pdf(path)
            self.assertGreater(scored["relevance_score"], 0)
            self.assertEqual(scored["pages"], 1)

if __name__ == "__main__": unittest.main()
