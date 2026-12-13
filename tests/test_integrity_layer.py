import sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from sycophancy_search.integrity import classify_identifiers, audit_record, verify_identifier

class IntegrityTests(unittest.TestCase):
    def test_recognizes_supported_identifier_formats(self):
        ids=classify_identifiers({"doi":"10.1234/abc","arxiv_id":"2505.13995v2",
          "pmid":"12345678","pmcid":"PMC1234567","openalex_id":"W123456789",
          "semantic_scholar_id":"a"*40})
        self.assertTrue(all(v["format_valid"] for v in ids.values()))

    def test_rejects_bad_identifier_format(self):
        ids=classify_identifiers({"doi":"not-a-doi","arxiv_id":"arxiv-fake"})
        self.assertFalse(ids["doi"]["format_valid"])
        self.assertFalse(ids["arxiv_id"]["format_valid"])

    @patch("sycophancy_search.integrity.verify_identifier")
    @patch("sycophancy_search.integrity.request_status")
    def test_publish_requires_verified_identifier_and_reachable_link(self,link,verify):
        verify.return_value={"status":"verified","registry":"Crossref","registry_title":"A real paper"}
        link.return_value={"status":"reachable","http_status":200}
        with patch("sycophancy_search.integrity.request_status",return_value={"status":"reachable","http_status":200}):
            with patch("sycophancy_search.integrity.verify_identifier",return_value={"status":"verified","registry":"Crossref","registry_title":"A real paper"}):
                out=audit_record({"title":"A real paper","doi":"10.1234/real","url":"https://publisher.example/paper"})
        self.assertEqual(out["publication_decision"],"publish")

    @patch("sycophancy_search.integrity.verify_identifier")
    @patch("sycophancy_search.integrity.request_status")
    def test_identifier_title_mismatch_rejected(self,link,verify):
        verify.return_value={"status":"title_mismatch","title_similarity":0.2}
        out=audit_record({"title":"Expected title","doi":"10.1234/wrong","url":"https://publisher.example/paper"})
        self.assertEqual(out["publication_decision"],"reject")

    @patch("sycophancy_search.integrity.verify_identifier")
    @patch("sycophancy_search.integrity.request_status")
    def test_network_or_blocked_link_quarantined_not_fake(self,link,verify):
        verify.return_value={"status":"verified"}
        link.return_value={"status":"blocked_or_rate_limited"}
        out=audit_record({"title":"A real paper","doi":"10.1234/real","url":"https://publisher.example/paper"})
        self.assertEqual(out["publication_decision"],"quarantine")

    def test_missing_identifier_quarantined(self):
        out=audit_record({"title":"Paper with no identity","url":"https://example.org"})
        self.assertEqual(out["publication_decision"],"quarantine")


    def test_shortened_registry_title_is_accepted(self):
        from sycophancy_search.link_validation import title_similarity
        self.assertGreaterEqual(title_similarity("‘Glazing models’: sycophancy and the dynamics of synthetic feedback", "‘Glazing models’"), 0.88)

    @patch("sycophancy_search.integrity.verify_identifier")
    @patch("sycophancy_search.integrity.request_status")
    def test_conflicting_identifiers_go_to_manual_review(self,link,verify):
        def side_effect(kind,*args,**kwargs):
            return {"status":"verified"} if kind=="openalex_id" else {"status":"title_mismatch"}
        verify.side_effect=side_effect
        link.return_value={"status":"reachable","http_status":200}
        out=audit_record({"title":"A real paper title","doi":"10.1234/wrong","openalex_id":"W123456789","url":"https://publisher.example/paper"})
        self.assertEqual(out["publication_decision"],"manual_review")

    @patch("sycophancy_search.integrity.verify_identifier",return_value={"status":"verified"})
    @patch("sycophancy_search.integrity.request_status",return_value={"status":"reachable","http_status":200})
    def test_verified_doi_can_supply_canonical_landing_url(self,link,verify):
        out=audit_record({"title":"A real paper title","doi":"10.1234/real"})
        self.assertEqual(out["publication_decision"],"publish")
        self.assertIn("doi.org/10.1234/real",out["link_check"]["url"])

if __name__=="__main__": unittest.main()
