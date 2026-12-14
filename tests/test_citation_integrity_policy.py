import unittest
from unittest.mock import patch
from sycophancy_search import citation_integrity_agent as agent

class TestFailClosedPolicy(unittest.TestCase):
    @patch("sycophancy_search.citation_integrity_agent.inspect_endpoint")
    @patch("sycophancy_search.citation_integrity_agent._datacite")
    @patch("sycophancy_search.citation_integrity_agent._openalex")
    @patch("sycophancy_search.citation_integrity_agent._crossref")
    def test_only_all_registry_absence_blocks(self, cr, oa, dc, ep):
        absent={"status":"not_found"}
        cr.return_value={**absent,"registry":"crossref"}
        oa.return_value={**absent,"registry":"openalex"}
        dc.return_value={**absent,"registry":"datacite"}
        ep.return_value=None
        r=agent.verify_citation({"doi":"10.9999/fake.123","title":"Fake"})
        self.assertEqual(r["verdict"],"blocked_fake_or_unregistered")
    @patch("sycophancy_search.citation_integrity_agent.inspect_endpoint")
    @patch("sycophancy_search.citation_integrity_agent._datacite")
    @patch("sycophancy_search.citation_integrity_agent._openalex")
    @patch("sycophancy_search.citation_integrity_agent._crossref")
    def test_registry_outage_never_blocks(self, cr, oa, dc, ep):
        cr.return_value={"status":"not_found","registry":"crossref"}
        oa.return_value={"status":"unavailable","registry":"openalex","http":429}
        dc.return_value={"status":"not_found","registry":"datacite"}
        ep.return_value=None
        r=agent.verify_citation({"doi":"10.9999/fake.123","title":"Fake"})
        self.assertEqual(r["verdict"],"unverified_registry_unavailable")
    @patch("sycophancy_search.citation_integrity_agent.inspect_endpoint")
    @patch("sycophancy_search.citation_integrity_agent._datacite")
    @patch("sycophancy_search.citation_integrity_agent._openalex")
    @patch("sycophancy_search.citation_integrity_agent._crossref")
    def test_identifier_title_conflict_blocks(self, cr, oa, dc, ep):
        found={"status":"found","title":"Actual Paper Title","year":2024}
        cr.return_value={**found,"registry":"crossref"}
        oa.return_value={"status":"not_found","registry":"openalex"}
        dc.return_value={"status":"not_found","registry":"datacite"}
        ep.return_value=None
        r=agent.verify_citation({"doi":"10.1234/actual","title":"Different Paper Title","year":2024})
        self.assertEqual(r["verdict"],"blocked_metadata_conflict")

if __name__=="__main__": unittest.main()
