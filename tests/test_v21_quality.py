import sys, unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from sycophancy_search.strict_screen import screen_paper
from sycophancy_search.engine import merge_records
from sycophancy_search.link_validation import clean_doi, title_similarity, verify_doi, request_status, verify_live_candidate

class V21QualityTests(unittest.TestCase):
    def test_direct_ai_sycophancy(self):
        x=screen_paper({"title":"Sycophancy in Large Language Models","abstract":"We evaluate LLM sycophancy."})
        self.assertEqual(x["strict_relevance_label"],"direct")
        self.assertGreaterEqual(x["strict_relevance_score"],80)

    def test_human_social_sycophancy_not_direct(self):
        x=screen_paper({"title":"Sycophancy in human organizations","abstract":"A study of workplace flattery and social hierarchy."})
        self.assertNotEqual(x["strict_relevance_label"],"direct")

    def test_ai_sycophancy_mention_not_necessarily_direct(self):
        x=screen_paper({"title":"AI literacy and student learning","abstract":"The intervention discusses AI sycophancy as one of several risks."})
        self.assertNotEqual(x["strict_relevance_label"],"direct")

    def test_title_version_deduplication(self):
        rows=[{"title":"Sycophancy in LLMs","doi":"10.1/a","year":2025,"source":"A"},
              {"title":"Sycophancy in LLMs","doi":"10.1/b","year":2025,"source":"B"}]
        merged=merge_records(rows)
        self.assertEqual(len(merged),1)
        self.assertEqual(len(merged[0]["sources"]),2)

    def test_doi_cleanup_and_title_match(self):
        self.assertEqual(clean_doi("https://doi.org/10.1000/ABC"),"10.1000/ABC")
        self.assertGreater(title_similarity("Sycophancy in LLMs","Sycophancy in LLMs"),0.99)

    @patch("sycophancy_search.link_validation.SESSION.get")
    def test_doi_verified_only_after_registry_title_match(self,get):
        resp=MagicMock(status_code=200)
        resp.json.return_value={"message":{"title":["Sycophancy in large language models"],"URL":"https://publisher.example/paper","publisher":"Test"}}
        get.return_value=resp
        out=verify_doi("10.1234/test","Sycophancy in large language models")
        self.assertEqual(out["doi_status"],"verified")

    @patch("sycophancy_search.link_validation.SESSION.head")
    def test_url_status_distinguishes_reachable(self,head):
        resp=MagicMock(status_code=200,url="https://publisher.example/paper")
        head.return_value=resp
        self.assertEqual(request_status("https://publisher.example/paper")["status"],"reachable")


    @patch("sycophancy_search.integrity.audit_record")
    def test_candidate_requires_metadata_and_reachable_landing_link(self,audit):
        audit.return_value={"publication_decision":"publish","integrity_status":"verified",
                            "verified_identifier_types":["doi"]}
        paper={"title":"Sycophancy in LLMs","doi":"10.1234/test","url":"https://publisher.example/article"}
        accepted=verify_live_candidate(paper)
        self.assertIsNotNone(accepted)
        self.assertEqual(accepted["verification_status"],"verified_identity_and_reachable_link")

if __name__=="__main__": unittest.main()
