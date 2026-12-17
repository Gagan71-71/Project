"""Extended research sources: CORE, Wikidata (entity resolution only), EPO OPS, Lens, OpenCorporates,
GovInfo, Chronicling America, SEC EDGAR, Internet Archive, DocumentCloud and MuckRock.

Every response here is synthetic and inline. The real ``providers._request``
runs against a fake ``requests.Session``; no test reaches the network. These
tests are supplemental: live acceptance is reported separately
(scripts/providers/research_source_acceptance.py).
"""
import json
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from sycophancy_search import providers
from sycophancy_search.facets import archive_sources as arch
from sycophancy_search.facets import patent_sources as pat
from sycophancy_search.facets import reference_sources as ref
from sycophancy_search.facets.search import FACET_PROVIDERS, run_facet_search

SECRETS = {"CORE_API_KEY": "core-secret-1234", "LENS_API_TOKEN": "lens-secret-1234",
           "OPENCORPORATES_API_TOKEN": "oc-secret-1234", "GOVINFO_API_KEY": "govinfo-secret-1234",
           "SEC_EDGAR_USER_AGENT": "Formidable Research ops@example.org",
           "EPO_OPS_CONSUMER_KEY": "epo-key-1234", "EPO_OPS_CONSUMER_SECRET": "epo-secret-1234"}


class FakeResponse:
    def __init__(self, payload=None, status_code=200, text=None):
        self.status_code, self.headers = status_code, {}
        self.raw_body = text.encode() if text is not None else json.dumps(payload).encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Client Error")

    def iter_content(self, chunk_size):
        yield self.raw_body

    def json(self):
        return json.loads(self.raw_body)

    @property
    def text(self):
        return self.raw_body.decode("utf-8")

    def close(self):
        pass


@pytest.fixture
def session(monkeypatch):
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example:8080")
    for k, v in SECRETS.items():
        monkeypatch.setenv(k, v)
    providers._OAUTH_TOKENS.clear()
    with patch("sycophancy_search.providers.requests.Session") as factory, \
            patch("sycophancy_search.providers.validate_public_host"), \
            patch("sycophancy_search.providers._cache_get", return_value=None), \
            patch("sycophancy_search.providers._cache_put"), \
            patch("sycophancy_search.providers.time.sleep", return_value=None):
        providers._REQUEST_EVENTS.clear()
        yield factory.return_value
    providers._OAUTH_TOKENS.clear()


def _sent_headers(call):
    return call.kwargs.get("headers") or {}


def _no_secret_in(text):
    return not any(v in text for k, v in SECRETS.items() if k != "SEC_EDGAR_USER_AGENT")


# ---------------------------------------------------------------- registry wiring

def test_openalex_stays_first_and_every_new_source_is_registered():
    assert list(FACET_PROVIDERS["articles"])[0] == "OpenAlex"
    assert {"CORE", "Wikidata"} <= set(FACET_PROVIDERS["articles"])
    # Owner directive 2026-12-17: Wikipedia is not a research provider in any facet.
    assert not any("wikipedia" in name.lower() for names in FACET_PROVIDERS.values() for name in names)
    assert {"EPO OPS", "Lens.org Patents", "OpenCorporates"} <= set(FACET_PROVIDERS["patents_ip"])
    assert {"GovInfo", "Chronicling America (Library of Congress)", "SEC EDGAR", "Internet Archive",
            "DocumentCloud", "MuckRock"} <= set(FACET_PROVIDERS["primary_sources"])


# ---------------------------------------------------------------- CORE

CORE_BODY = {"totalHits": 2, "results": [
    {"id": 123, "title": "Sycophancy in language models", "abstract": "We measure agreement bias.",
     "doi": "https://doi.org/10.1234/ABC.5", "authors": [{"name": "Ada Example"}], "yearPublished": 2024,
     "publishedDate": "2024-03-01T00:00:00", "downloadUrl": "https://core.ac.uk/download/123.pdf",
     "dataProviders": [{"name": "Example Repository"}], "arxivId": "2403.00001"},
    {"id": 124, "title": "", "abstract": "untitled record is dropped"}]}


def test_core_sends_bearer_key_and_keeps_doi_identity(session):
    session.get.return_value = FakeResponse(CORE_BODY)
    items = ref.search_core("sycophancy", 5)
    assert len(items) == 1
    item = items[0]
    assert item.identifiers == {"core_id": "123", "doi": "10.1234/abc.5", "arxiv_id": "2403.00001"}
    assert item.record_type == "repository_copy"
    # A repository download link is recorded, never promoted to "lawful open full text".
    assert item.access_status == "abstract_available"
    assert item.extension["repository_download_url"] == "https://core.ac.uk/download/123.pdf"
    call = session.get.call_args
    assert _sent_headers(call)["Authorization"] == "Bearer core-secret-1234"
    assert urlsplit(call.args[0]).hostname == "api.core.ac.uk"


def test_core_without_key_is_blocked_before_any_request(session, monkeypatch):
    monkeypatch.delenv("CORE_API_KEY")
    out = run_facet_search("sycophancy", ["articles"], providers={"articles": ["CORE"]})
    assert out["provider_diagnostics"][0]["status"] == "blocked_missing_credential"
    session.get.assert_not_called()


def test_core_malformed_body_is_an_error_not_zero_results(session):
    session.get.return_value = FakeResponse({"unexpected": True})
    out = run_facet_search("sycophancy", ["articles"], providers={"articles": ["CORE"]})
    diag = out["provider_diagnostics"][0]
    assert diag["status"] not in {"success", "zero_results"}
    assert diag["records_returned"] == 0


# ---------------------------------------------------------------- Wikidata (entity resolution only)

def test_wikidata_is_discovery_only_and_wikipedia_has_no_adapter(session):
    session.get.side_effect = [
        FakeResponse({"search": [{"id": "Q42", "label": "Douglas Adams", "description": "English writer"},
                                 {"id": "P31", "label": "instance of"}]}),
    ]
    wd = ref.search_wikidata("douglas adams", 5)
    assert [i.identifiers for i in wd] == [{"wikidata_qid": "Q42"}]
    for item in wd:
        assert item.verification["status"] == ref.DISCOVERY_ONLY
        assert item.extension["evidence_role"] == ref.DISCOVERY_ONLY
    assert not hasattr(ref, "search_wikipedia") and not hasattr(ref, "WIKIPEDIA_ENDPOINT")
    assert "en.wikipedia.org" not in providers.EXTENDED_SOURCE_HOSTS | providers.ALLOWED_PROVIDER_HOSTS


def test_wikidata_maxlag_is_retried_once_then_reported_unavailable_not_as_an_adapter_defect(session):
    # Live run 49994832302 (2026-12-17): Wikidata answered HTTP 200 without a 'search' list and the
    # adapter reported ADAPTER_ERROR. MediaWiki returns busy/maxlag refusals as 200 + {"error": ...}.
    busy = {"error": {"code": "maxlag", "info": "Waiting for a database server: 7 seconds lagged."}}
    session.get.side_effect = [FakeResponse(busy), FakeResponse(busy)]
    with patch("sycophancy_search.providers._cache_put") as cache_put:
        with pytest.raises(providers.ProviderRequestError) as caught:
            ref.search_wikidata("douglas adams", 5)
        cache_put.assert_not_called()
    assert caught.value.error_class == "provider_busy"
    assert session.get.call_count == 2
    from sycophancy_search import provider_acceptance_status as pas
    status, error_class = pas.classify_failure(caught.value, [], credential_supported=False,
                                               credential_set=False, approval_required=False)
    assert (status, error_class) == (pas.TEMPORARILY_UNAVAILABLE, "provider_busy")
    assert pas.mac_fallback_assessment({"status": status, "transport_status": error_class})["recommendation"] \
        == "not_appropriate"


def test_wikidata_recovers_when_the_second_try_answers(session):
    session.get.side_effect = [FakeResponse({"error": {"code": "maxlag"}}),
                               FakeResponse({"search": [{"id": "Q42", "label": "Douglas Adams"}]})]
    assert [i.identifiers for i in ref.search_wikidata("douglas adams", 5)] == [{"wikidata_qid": "Q42"}]


def test_wikidata_other_mediawiki_errors_stay_adapter_errors_and_name_only_a_safe_code(session):
    session.get.side_effect = [FakeResponse({"error": {"code": "badvalue", "info": "secret-ish detail"}})]
    with pytest.raises(providers.ProviderRequestError) as caught:
        ref.search_wikidata("douglas adams", 5)
    assert caught.value.error_class == "provider_error_entry"
    assert "badvalue" in str(caught.value) and "secret-ish" not in str(caught.value)
    session.get.side_effect = [FakeResponse({"error": {"code": "<script>"}})]
    with pytest.raises(providers.ProviderRequestError) as caught:
        ref.search_wikidata("douglas adams", 5)
    assert "<script>" not in str(caught.value)
    assert "Authorization" not in _sent_headers(session.get.call_args_list[0])


# ---------------------------------------------------------------- EPO OPS

EPO_XML = """<?xml version="1.0" encoding="UTF-8"?>
<ops:world-patent-data xmlns:ops="http://ops.epo.org" xmlns="http://www.epo.org/exchange">
 <ops:biblio-search total-result-count="1">
  <ops:search-result><exchange-documents>
   <exchange-document system="ops.epo.org" family-id="5551212" country="EP" doc-number="3000001" kind="B1">
    <bibliographic-data>
     <publication-reference><document-id document-id-type="docdb"><country>EP</country>
       <doc-number>3000001</doc-number><kind>B1</kind><date>20200115</date></document-id></publication-reference>
     <application-reference><document-id document-id-type="docdb"><country>EP</country>
       <doc-number>18000001</doc-number><kind>A</kind><date>20180102</date></document-id></application-reference>
     <invention-title lang="de">Glukosesensor</invention-title>
     <invention-title lang="en">Glucose sensor</invention-title>
     <parties>
      <applicants><applicant data-format="epodoc"><applicant-name><name>EXAMPLE DEVICES INC [US]</name></applicant-name></applicant>
       <applicant data-format="original"><applicant-name><name>Example Devices Inc.</name></applicant-name></applicant></applicants>
      <inventors><inventor data-format="original"><inventor-name><name>Ada Example</name></inventor-name></inventor></inventors>
     </parties>
    </bibliographic-data>
    <abstract lang="en"><p>A sensor that measures glucose.</p></abstract>
   </exchange-document>
  </exchange-documents></ops:search-result>
 </ops:biblio-search>
</ops:world-patent-data>"""


def test_epo_ops_exchanges_client_credentials_then_searches(session):
    session.post.return_value = FakeResponse({"access_token": "epo-access-token", "expires_in": "1199"})
    session.get.return_value = FakeResponse(text=EPO_XML)
    items = pat.search_epo_ops('glucose "sensor" AND ti=x', 10)
    token_call = session.post.call_args
    assert token_call.args[0] == "https://ops.epo.org/3.2/auth/accesstoken"
    assert _sent_headers(token_call)["Authorization"].startswith("Basic ")
    search_call = session.get.call_args
    assert _sent_headers(search_call)["Authorization"] == "Bearer epo-access-token"
    query = parse_qs(urlsplit(search_call.args[0]).query)
    assert query["q"] == ['txt all "glucose sensor ti x"'] and query["Range"] == ["1-10"]
    item = items[0]
    assert item.identifiers == {"publication_number": "EP3000001B1", "application_number": "EP18000001"}
    assert item.title == "Glucose sensor"
    assert item.record_type == "granted_patent_per_kind_code"
    assert item.extension["family_id"] == "5551212" and item.extension["family_origin"] == "source_declared"
    assert item.extension["legal_status"] == "unknown_not_assessed"
    assert item.extension["drawings"] is None
    assert [o["name"] for o in item.organizations] == ["Example Devices Inc."]
    assert item.dates["published"] == "2020-01-15"


def test_epo_ops_needs_both_halves_of_the_client_credential(session, monkeypatch):
    monkeypatch.delenv("EPO_OPS_CONSUMER_SECRET")
    out = run_facet_search("glucose", ["patents_ip"], providers={"patents_ip": ["EPO OPS"]})
    assert out["provider_diagnostics"][0]["status"] == "blocked_missing_credential"
    session.post.assert_not_called()
    session.get.assert_not_called()


def test_epo_ops_rejected_credential_is_reported_without_the_secret(session):
    session.post.return_value = FakeResponse({"error": "invalid_client"}, status_code=401)
    out = run_facet_search("glucose", ["patents_ip"], providers={"patents_ip": ["EPO OPS"]})
    diag = out["provider_diagnostics"][0]
    assert diag["status"] not in {"success", "zero_results"}
    assert _no_secret_in(json.dumps(out))
    session.get.assert_not_called()


@pytest.mark.parametrize("body", ["<!DOCTYPE x [<!ENTITY a 'b'>]><x>&a;</x>", "not xml at all"])
def test_epo_ops_refuses_dtd_and_garbage(body):
    with pytest.raises(pat.MalformedProviderResponse):
        pat.parse_epo_search(body, "q")


# ---------------------------------------------------------------- Lens / OpenCorporates

def test_lens_keeps_kind_code_and_reported_status_as_statement(session):
    session.get.return_value = FakeResponse({"total": 1, "data": [{
        "lens_id": "000-111-222-333-444", "jurisdiction": "US", "doc_number": "20200000001", "kind": "A1",
        "date_published": "2020-01-02", "biblio": {"invention_title": [{"text": "Glucose sensor", "lang": "en"}],
                                                    "parties": {"applicants": [{"extracted_name": {"value": "Example Devices"}}]},
                                                    "application_reference": {"jurisdiction": "US", "doc_number": "16000001"}},
        "families": {"simple_family": {"id": 777}}, "legal_status": {"patent_status": "PENDING"}}]})
    item = pat.search_lens_patents("glucose", 5)[0]
    assert item.identifiers["publication_number"] == "US20200000001A1"
    assert item.record_type == "application_publication_per_kind_code"
    assert item.extension["reported_status"] == "PENDING"
    assert item.extension["legal_status"] == "unknown_not_assessed"
    assert _sent_headers(session.get.call_args)["Authorization"] == "Bearer lens-secret-1234"


def test_opencorporates_never_claims_patent_ownership(session):
    session.get.return_value = FakeResponse({"results": {"companies": [{"company": {
        "name": "Example Devices Inc.", "company_number": "C123", "jurisdiction_code": "us_de",
        "opencorporates_url": "https://opencorporates.com/companies/us_de/C123", "current_status": "Active"}}]}})
    item = pat.search_opencorporates("Example Devices", 5)[0]
    assert item.record_type == "company_registry_record"
    assert "does not show that the entity owns any patent" in item.extension["ownership_note"]
    assert _sent_headers(session.get.call_args)["X-API-TOKEN"] == "oc-secret-1234"


# ---------------------------------------------------------------- official primary sources

def test_govinfo_posts_a_json_search_with_the_key_header(session):
    session.post.return_value = FakeResponse({"count": 1, "results": [{
        "title": "Example Act", "packageId": "PLAW-118publ1", "granuleId": "", "dateIssued": "2024-01-01",
        "collectionCode": "PLAW", "governmentAuthor": ["Congress"],
        "download": {"pdfLink": "https://api.govinfo.gov/packages/PLAW-118publ1/pdf"}}]})
    item = arch.search_govinfo("example act", 5)[0]
    call = session.post.call_args
    assert call.args[0] == "https://api.govinfo.gov/search"
    assert json.loads(call.kwargs["data"])["query"] == "example act"
    assert _sent_headers(call)["X-Api-Key"] == "govinfo-secret-1234"
    assert item.verification["status"] == "registry_record_retrieved"
    assert item.extension["source_class"] == "official_government_publication"
    assert item.source_url == "https://www.govinfo.gov/app/details/PLAW-118publ1"


def test_govinfo_falls_back_to_the_public_demo_key(session, monkeypatch):
    monkeypatch.delenv("GOVINFO_API_KEY")
    session.post.return_value = FakeResponse({"count": 0, "results": []})
    assert arch.search_govinfo("example", 5) == []
    assert _sent_headers(session.post.call_args)["X-Api-Key"] == "DEMO_KEY"
    assert providers._REQUEST_EVENTS[-1]["credential_mode"] == "public_demo_key"


def test_chronicling_america_keeps_lccn_and_page(session):
    session.get.return_value = FakeResponse({"results": [{
        "id": "http://www.loc.gov/resource/sn84026749/1905-01-01/ed-1/?sp=3", "title": "The Example Gazette",
        "date": "1905-01-01", "number_lccn": ["sn84026749"], "page": "3", "location": ["ohio"]}]})
    item = arch.search_chronicling_america("glucose", 5)[0]
    assert item.identifiers["lccn"] == "sn84026749"
    assert item.extension["exact_locator"]["page"] == "3"
    assert item.source_url.startswith("https://www.loc.gov/resource/")


def test_sec_edgar_requires_a_declared_user_agent(session, monkeypatch):
    monkeypatch.delenv("SEC_EDGAR_USER_AGENT")
    out = run_facet_search("Example", ["primary_sources"], providers={"primary_sources": ["SEC EDGAR"]})
    assert out["provider_diagnostics"][0]["status"] == "blocked_missing_credential"
    session.get.assert_not_called()


def test_sec_edgar_looks_up_the_company_then_lists_filings(session):
    session.get.side_effect = [
        FakeResponse({"0": {"cik_str": 320193, "ticker": "EXMP", "title": "Example Devices Inc."}}),
        FakeResponse({"cik": "320193", "name": "Example Devices Inc.", "filings": {"recent": {
            "accessionNumber": ["0000320193-24-000123"], "filingDate": ["2024-11-01"], "form": ["10-K"],
            "primaryDocument": ["exmp-20240928.htm"], "primaryDocDescription": ["10-K"], "reportDate": ["2024-09-28"]}}}),
    ]
    items = arch.search_sec_edgar("Example Devices", 5)
    assert len(items) == 1
    item = items[0]
    assert item.identifiers["document_id"] == "SEC 0000320193-24-000123"
    assert item.source_url == ("https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/"
                               "exmp-20240928.htm")
    urls = [c.args[0] for c in session.get.call_args_list]
    assert urls[1] == "https://data.sec.gov/submissions/CIK0000320193.json"
    assert all(_sent_headers(c)["User-Agent"] == "Formidable Research ops@example.org" for c in session.get.call_args_list)


# ---------------------------------------------------------------- third-party archives

def test_third_party_archives_are_never_presented_as_official(session):
    session.get.side_effect = [
        FakeResponse({"response": {"numFound": 1, "docs": [{"identifier": "example-foia-1", "title": "FOIA release",
                                                            "mediatype": "texts", "date": "1999-01-01"}]}}),
        FakeResponse({"count": 1, "results": [{"id": 2401, "slug": "memo", "title": "Memo", "access": "public",
                                               "source": "Example Agency", "page_count": 4},
                                              {"id": 2402, "slug": "x", "title": "Private", "access": "private"}]}),
        FakeResponse({"count": 1, "results": [{"id": 77, "title": "Records about glucose", "status": "done",
                                               "absolute_url": "/foi/example-77/", "agency": 12}]}),
    ]
    ia = arch.search_internet_archive("foia", 5)
    dc = arch.search_documentcloud("memo", 5)
    mr = arch.search_muckrock("glucose", 5)
    assert [i.title for i in dc] == ["Memo"]
    for item in ia + dc:
        assert item.extension["source_class"] == "third_party_archive_copy"
        assert item.verification["status"] == "mirror_record_retrieved"
        assert item.verification["is_original_source"] is False
    assert mr[0].extension["source_class"] == "foia_request_record"
    assert mr[0].source_url == "https://www.muckrock.com/foi/example-77/"
    assert dc[0].extension["uploader_stated_source"] == "Example Agency"
    for call in session.get.call_args_list:
        assert "Authorization" not in _sent_headers(call)


# ---------------------------------------------------------------- transport host policy

def test_every_new_endpoint_host_is_on_the_fixed_allowlist():
    hosts = {urlsplit(u).hostname for u in (
        ref.CORE_SEARCH_ENDPOINT, ref.WIKIDATA_ENDPOINT, pat.EPO_SEARCH_ENDPOINT,
        pat.LENS_PATENT_ENDPOINT, pat.OPENCORPORATES_ENDPOINT, arch.GOVINFO_SEARCH_ENDPOINT, arch.CHRONAM_ENDPOINT,
        arch.SEC_TICKERS_ENDPOINT, arch.SEC_SUBMISSIONS_ENDPOINT, arch.IA_SEARCH_ENDPOINT,
        arch.DOCUMENTCLOUD_ENDPOINT, arch.MUCKROCK_ENDPOINT)}
    assert hosts <= providers.EXTENDED_SOURCE_HOSTS


def test_credentials_are_bound_to_their_own_origin(session):
    # A Lens token must never be attached to a request for another host.
    with pytest.raises(Exception):
        providers._get("https://api.core.ac.uk/v3/search/works/", {"q": "x"}, credential="lens",
                       credential_required=True)
    session.get.assert_not_called()


def test_presence_only_credential_status_never_returns_values(monkeypatch):
    monkeypatch.setenv("CORE_API_KEY", "core-secret-1234")
    monkeypatch.delenv("GOVINFO_API_KEY", raising=False)
    monkeypatch.delenv("EPO_OPS_CONSUMER_SECRET", raising=False)
    assert providers.credential_profile_status("core") == {"profile": "core", "env": ["CORE_API_KEY"], "state": "configured"}
    assert providers.credential_profile_status("govinfo")["state"] == "public_fallback"
    assert providers.credential_profile_status("epo_ops")["state"] == "missing"
    assert "core-secret-1234" not in json.dumps([providers.credential_profile_status(p) for p in
                                                 ("core", "govinfo", "epo_ops", "lens")])


def test_muckrock_sends_its_token_only_when_configured(session, monkeypatch):
    monkeypatch.setenv("MUCKROCK_API_TOKEN", "mr-token-value")
    session.get.side_effect = [FakeResponse({"count": 0, "results": []})]
    assert arch.search_muckrock("glucose", 5) == []
    assert _sent_headers(session.get.call_args_list[0])["Authorization"] == "Token mr-token-value"
    assert "mr-token-value" not in repr(providers._REQUEST_EVENTS)
