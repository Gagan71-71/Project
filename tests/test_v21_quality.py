import sys, unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from sycophancy_search.strict_screen import screen_paper
from sycophancy_search.engine import merge_records
from sycophancy_search.link_validation import clean_doi, title_similarity, verify_doi, request_status, verify_live_candidate

class V21QualityTests(unittest.TestCase):
    def test_public_link_policy_fails_closed_without_managed_egress_proxy(self):
        from unittest.mock import patch
        with patch.dict("os.environ", {}, clear=True), patch("sycophancy_search.link_validation._public_https_url", return_value=object()):
            self.assertEqual(request_status("https://publisher.example/paper")["status"], "blocked_egress_proxy_unconfigured")

    def test_public_link_policy_rejects_non_https_credentials_and_nonstandard_ports(self):
        from sycophancy_search.link_validation import _public_https_url
        self.assertIsNone(_public_https_url("http://publisher.example/paper"))
        self.assertIsNone(_public_https_url("https://user:pass@publisher.example/paper"))
        self.assertIsNone(_public_https_url("https://publisher.example:8443/paper"))
        self.assertIsNone(_public_https_url("https://127.0.0.1/paper"))
        self.assertIsNone(_public_https_url("https://[::1]/paper"))

    def test_public_link_policy_rejects_mixed_public_private_dns_answers(self):
        from sycophancy_search.link_validation import _public_https_url
        public=("AF_INET", "SOCK_STREAM", 6, "", ("93.184.216.34",443))
        private=("AF_INET", "SOCK_STREAM", 6, "", ("10.1.2.3",443))
        with patch("sycophancy_search.link_validation.socket.getaddrinfo",return_value=[public,private]):
            self.assertIsNone(_public_https_url("https://publisher.example/paper"))

    @patch.dict("os.environ", {"SYCO_PUBLIC_EGRESS_PROXY": "http://egress-proxy.test:8080"})
    def test_public_link_policy_revalidates_redirect_destination(self):
        from urllib.parse import urlsplit
        with patch("sycophancy_search.link_validation._public_https_url",side_effect=[urlsplit("https://publisher.example/"),urlsplit("https://publisher.example/"),None]), \
             patch("sycophancy_search.link_validation.EGRESS_SESSION.head") as head:
            response=MagicMock(status_code=302,headers={"Location":"http://127.0.0.1/private"},is_redirect=True)
            head.return_value=response
            result=request_status("https://publisher.example/paper")
        self.assertEqual(result["status"],"blocked_unsafe_redirect")
        response.close.assert_called_once()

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

    @patch.dict("os.environ", {"SYCO_PUBLIC_EGRESS_PROXY": "http://egress-proxy.test:8080"})
    @patch("sycophancy_search.link_validation._public_https_url", return_value=__import__("urllib.parse", fromlist=["urlsplit"]).urlsplit("https://publisher.example/paper"))
    @patch("sycophancy_search.link_validation.EGRESS_SESSION.head")
    def test_url_status_distinguishes_reachable(self,head,_validated):
        resp=MagicMock(status_code=200,url="https://publisher.example/paper?access_token=temporary-secret")
        resp.is_redirect=False
        head.return_value=resp
        result=request_status("https://publisher.example/paper?access_token=temporary-secret")
        self.assertEqual(result["status"],"reachable")
        self.assertNotIn("temporary-secret",result["final_url"])


    @patch("sycophancy_search.integrity.audit_record")
    def test_candidate_requires_metadata_and_reachable_landing_link(self,audit):
        audit.return_value={"publication_decision":"publish","integrity_status":"verified",
                            "verified_identifier_types":["doi"],"link_check":{"status":"reachable"}}
        paper={"title":"Sycophancy in LLMs","doi":"10.1234/test","url":"https://publisher.example/article"}
        accepted=verify_live_candidate(paper)
        self.assertIsNotNone(accepted)
        self.assertEqual(accepted["verification_status"],"verified_identity_and_reachable_link")

    @patch.dict("os.environ", {}, clear=True)
    @patch("sycophancy_search.integrity.audit_record")
    def test_candidate_keeps_registry_verified_record_when_egress_is_unconfigured(self,audit):
        audit.return_value={"publication_decision":"publish","integrity_status":"verified",
                            "verified_identifier_types":["doi"],"link_check":{"status":"blocked_egress_proxy_unconfigured"}}
        accepted=verify_live_candidate({"title":"Paper","doi":"10.1234/paper"})
        self.assertEqual(accepted["verification_status"],"verified_identifier_link_not_checked")
        self.assertFalse(audit.call_args.kwargs["require_reachable"])

if __name__=="__main__": unittest.main()
