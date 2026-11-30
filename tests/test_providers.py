import sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search.providers import search_openalex, search_crossref, search_semantic_scholar

class FakeResponse:
    def __init__(self, payload): self.payload = payload
    def raise_for_status(self): pass
    def json(self): return self.payload

class ProviderTests(unittest.TestCase):
    def test_provider_diagnostics_redact_api_keys_and_email_values(self):
        from sycophancy_search.providers import _redact_url, _redact_text
        self.assertNotIn("secret-token", _redact_url("https://api.example/work?api_key=secret-token&mailto=private@example.org"))
        self.assertNotIn("private@example.org", _redact_url("https://api.example/work?api_key=secret-token&mailto=private@example.org"))
        self.assertNotIn("secret-token", _redact_text("GET https://api.example/work?api_key=secret-token"))

    @patch("sycophancy_search.providers.requests.get")
    def test_openalex_abstract_reconstruction(self, get):
        get.return_value = FakeResponse({"results":[{"title":"LLM Sycophancy", "doi":"https://doi.org/10.1/test", "publication_year":2025,
            "authorships":[], "abstract_inverted_index":{"Language":[0],"models":[1],"agree":[2]}, "keywords":[], "primary_location":{}, "ids":{}, "cited_by_count":2, "referenced_works":[], "is_retracted":True, "updated_date":"2026-11-20"}]})
        rows = search_openalex("Sycophancy in AI")
        self.assertEqual(rows[0]["abstract"], "Language models agree")
        self.assertEqual(rows[0]["doi"], "10.1/test")
        self.assertTrue(rows[0]["is_retracted"])
        self.assertEqual(rows[0]["updated_date"], "2026-11-20")

    @patch("sycophancy_search.providers.requests.get")
    def test_crossref_normalization(self, get):
        get.return_value = FakeResponse({"message":{"items":[{"title":["Sycophancy in LLMs"],"DOI":"10.2/x","abstract":"<jats:p>LLM sycophancy</jats:p>","published":{"date-parts":[[2026]]},"author":[],"URL":"https://doi.org/10.2/x", "update-to":[{"type":"retraction"}] }]}})
        rows = search_crossref("Sycophancy in AI")
        self.assertEqual(rows[0]["year"], 2026)
        self.assertIn("LLM sycophancy", rows[0]["abstract"])
        self.assertEqual(rows[0]["crossref_update_to"][0]["type"], "retraction")

    @patch("sycophancy_search.providers.requests.get")
    def test_semantic_scholar_mapping(self, get):
        get.return_value = FakeResponse({"data":[{"title":"Sycophancy","abstract":"LLM agreement","year":2025,"authors":[{"name":"A"}],"externalIds":{"DOI":"10.3/x"},"url":"https://example.org","citationCount":3,"fieldsOfStudy":["Computer Science"],"paperId":"abc"}]})
        rows = search_semantic_scholar("Sycophancy in AI")
        self.assertEqual(rows[0]["semantic_scholar_id"], "abc")
        self.assertEqual(rows[0]["doi"], "10.3/x")

    @patch("sycophancy_search.providers.time.sleep", return_value=None)
    @patch("sycophancy_search.providers.PROVIDERS")
    def test_search_all_reports_zero_results_and_errors(self, providers, sleep):
        providers.__iter__.return_value = iter(["OpenAlex", "Crossref"])
        providers.__contains__.side_effect = lambda k: k in ("OpenAlex", "Crossref")
        providers.__getitem__.side_effect = {"OpenAlex": lambda q,n: [], "Crossref": lambda q,n: (_ for _ in ()).throw(RuntimeError("offline"))}.__getitem__
        from sycophancy_search.providers import search_all
        rows, errors, diagnostics = search_all("Sycophancy in AI", 10, return_diagnostics=True)
        self.assertEqual(rows, [])
        self.assertEqual(len(errors), 1)
        self.assertEqual(diagnostics[0]["status"], "zero_results")
        self.assertEqual(diagnostics[1]["status"], "error")
        self.assertIn("offline", diagnostics[1]["error"])

if __name__ == "__main__": unittest.main()
