import json
import unittest
import urllib.parse
from unittest.mock import patch
from sycophancy_search import citation_integrity_agent as agent

# The registry lookups are exercised through verify_citation, with the network
# boundary (managed_get, the agent's only egress call) replaced by canned
# registry responses. Only the HTTP layer is faked; the agent's own parsing and
# verdict logic run unmodified.
ABSENT = 404


class FakeResponse:
    def __init__(self, status, payload=None):
        self.status_code = status
        self.headers = {}
        self.content = json.dumps(payload).encode("utf-8") if payload is not None else b""

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def close(self):
        pass


def registry_responses(crossref=None, openalex=None, datacite=None):
    """Map each registry host to a canned response (default: DOI not registered)."""
    by_host = {
        "api.crossref.org": crossref,
        "api.openalex.org": openalex,
        "api.datacite.org": datacite,
    }

    def fake_get(url, **kwargs):
        host = urllib.parse.urlsplit(url).hostname
        response = by_host.get(host)
        return response if response is not None else FakeResponse(ABSENT)

    return fake_get


CROSSREF_FOUND_ACTUAL = FakeResponse(200, {"message": {
    "title": ["Actual Paper Title"],
    "issued": {"date-parts": [[2024]]},
    "author": [],
    "type": "journal-article",
    "URL": "https://doi.org/10.1234/actual",
}})


class TestFailClosedPolicy(unittest.TestCase):
    @patch("sycophancy_search.citation_integrity_agent.inspect_endpoint")
    @patch("sycophancy_search.citation_integrity_agent.managed_get")
    def test_only_all_registry_absence_blocks(self, get, ep):
        get.side_effect = registry_responses()  # every registry reports 404
        ep.return_value = None
        r=agent.verify_citation({"doi":"10.9999/fake.123","title":"Fake"})
        self.assertEqual(r["verdict"],"blocked_fake_or_unregistered")
    @patch("sycophancy_search.citation_integrity_agent.inspect_endpoint")
    @patch("sycophancy_search.citation_integrity_agent.managed_get")
    def test_registry_outage_never_blocks(self, get, ep):
        # crossref 404, openalex rate-limited (429), datacite 404.
        get.side_effect = registry_responses(openalex=FakeResponse(429))
        ep.return_value = None
        r=agent.verify_citation({"doi":"10.9999/fake.123","title":"Fake"})
        self.assertEqual(r["verdict"],"unverified_registry_unavailable")
    @patch("sycophancy_search.citation_integrity_agent.inspect_endpoint")
    @patch("sycophancy_search.citation_integrity_agent.managed_get")
    def test_identifier_title_conflict_blocks(self, get, ep):
        get.side_effect = registry_responses(crossref=CROSSREF_FOUND_ACTUAL)
        ep.return_value = None
        r=agent.verify_citation({"doi":"10.1234/actual","title":"Different Paper Title","year":2024})
        self.assertEqual(r["verdict"],"blocked_metadata_conflict")

if __name__=="__main__": unittest.main()
