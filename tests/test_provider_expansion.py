import sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search.providers import search_arxiv, search_europe_pmc

class ProviderExpansionTests(unittest.TestCase):
    @patch("sycophancy_search.providers._get_text")
    def test_arxiv_atom_mapping(self, get_text):
        get_text.return_value = """<?xml version="1.0"?>
        <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
          <entry><id>https://arxiv.org/abs/2601.12345v1</id>
          <title> Sycophancy in Language Models </title>
          <summary>Models agree with users.</summary><published>2026-01-10T00:00:00Z</published>
          <author><name>A Researcher</name></author><arxiv:doi>https://doi.org/10.1234/example</arxiv:doi>
          <category term="cs.CL"/></entry></feed>"""
        rows = search_arxiv("sycophancy language models", 10)
        self.assertEqual(rows[0]["arxiv_id"], "2601.12345v1")
        self.assertEqual(rows[0]["doi"], "10.1234/example")
        self.assertEqual(rows[0]["abstract"], "Models agree with users.")

    @patch("sycophancy_search.providers._get")
    def test_europe_pmc_mapping(self, get):
        get.return_value = {"resultList":{"result":[{"title":"AI sycophancy",
            "doi":"10.1000/test","pmid":"12345","pmcid":"PMC123",
            "abstractText":"Abstract text","firstPublicationDate":"2025-02-01",
            "authorString":"A Author","journalTitle":"Test Journal","pubType":"Journal Article"}]}}
        from sycophancy_search.providers import search_europe_pmc
        rows = search_europe_pmc("AI sycophancy", 10)
        self.assertEqual(rows[0]["pmid"], "12345")
        self.assertEqual(rows[0]["year"], 2025)
        self.assertEqual(rows[0]["url"], "https://europepmc.org/articles/PMC123")

if __name__ == "__main__": unittest.main()
