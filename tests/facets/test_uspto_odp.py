"""USPTO Open Data Portal adapter: normalisation, identity, status and transport safety.

Every response here is synthetic (tests/facets/fixtures/uspto_odp_search.json and
inline bodies). No test reaches the network: the real ``providers._request`` runs
against a fake ``requests.Session``.
"""
import json
import logging
from pathlib import Path
from unittest.mock import patch

import pytest
import requests

from sycophancy_search import providers
from sycophancy_search.facets import uspto_odp
from sycophancy_search.facets.search import FACET_PROVIDERS, run_facet_search

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "uspto_odp_search.json").read_text())
SECRET = "odp-test-secret-value-123"


class FakeResponse:
    def __init__(self, payload=None, status_code=200, headers=None, raw=None):
        self.payload, self.status_code, self.headers = payload, status_code, headers or {}
        self.raw_body = raw if raw is not None else json.dumps(payload).encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Client Error")

    def iter_content(self, chunk_size):
        yield self.raw_body

    def json(self):
        return json.loads(self.raw_body)

    def close(self):
        pass


@pytest.fixture
def transport(monkeypatch):
    """Real _request; fake socket layer. Yields the fake session and the sleep mock."""
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example:8080")
    monkeypatch.setenv("USPTO_ODP_API_KEY", SECRET)
    with patch("sycophancy_search.providers.requests.Session") as factory, \
            patch("sycophancy_search.providers.validate_public_host"), \
            patch("sycophancy_search.providers._cache_get", return_value=None), \
            patch("sycophancy_search.providers._cache_put"), \
            patch("sycophancy_search.providers.time.sleep", return_value=None) as sleep:
        session = factory.return_value
        session.get.return_value = FakeResponse(FIXTURE)
        providers._REQUEST_EVENTS.clear()
        yield session, sleep


def odp_only(**kw):
    return run_facet_search("glucose sensor", ["patents_ip"], providers={"patents_ip": [uspto_odp.PROVIDER]}, **kw)


# ---------------------------------------------------------------- normalisation

def test_normalisation_keeps_identity_dates_people_and_provenance():
    items = uspto_odp.parse_odp_response(FIXTURE, "glucose sensor", retrieved_at="2026-12-16T00:00:00+00:00")
    assert [i.identifiers["application_number"] for i in items] == ["16000001", "17000002", "17000003"]
    grant = items[0]
    assert grant.provider == "USPTO Open Data Portal" and grant.facet == "patents_ip"
    assert grant.identifiers == {"application_number": "16000001", "patent_number": "US11000001",
                                 "publication_number": "US20190000001A1"}
    assert grant.dates == {"filed": "2019-02-01", "granted": "2021-06-01", "published": "2019-08-01",
                           "priority": None}
    assert [p["name"] for p in grant.people] == ["Ada Example", "Bo Sample"]
    assert all(p["role"] == "inventor" for p in grant.people)
    assert grant.organizations == [{"name": "Example Devices Inc.", "role": "applicant",
                                    "source": "USPTO Open Data Portal"}]
    assert grant.classifications == ["A61B 5/145", "A61B5/14532"]
    assert grant.provenance["endpoint"] == "https://api.uspto.gov/api/v1/patent/applications/search"
    assert grant.provenance["retrieved_at"] == "2026-12-16T00:00:00+00:00"
    assert grant.provenance["native_id"] == "16000001"
    assert grant.provenance["request_identifier"] == "00000000-test-0000-0000-000000000000"
    assert grant.access_status == "metadata_only" and grant.license_status == "licence_unknown"
    assert grant.extension["effective_filing_date"] == "2018-08-01"
    # Only the first-named people are supplied for the application, and that is said.
    app = items[1]
    assert app.people[0]["name"] == "Cy Placeholder" and "first-named" in app.people[0]["note"]
    assert app.organizations[0]["role"] == "applicant"


def test_grant_requires_patent_number_and_grant_date_never_status_text():
    grant, application, partial = uspto_odp.parse_odp_response(FIXTURE, "q")
    assert grant.record_type == "granted_patent" and grant.extension["document_status"] == "granted_patent"
    assert application.record_type == "patent_application"
    assert "patent_number" not in application.identifiers and application.dates["granted"] is None
    assert partial.record_type == "unknown_document_status"
    assert "patent_number" not in partial.identifiers and partial.dates["granted"] is None
    assert partial.extension["reported_patent_number"] == "11500003"
    # "Patented Case" status text alone never makes a grant.
    row = json.loads(json.dumps(FIXTURE["patentFileWrapperDataBag"][1]))
    row["applicationMetaData"]["applicationStatusDescriptionText"] = "Patented Case"
    only = uspto_odp.parse_odp_response({"count": 1, "patentFileWrapperDataBag": [row]}, "q")[0]
    assert only.record_type == "patent_application"


def test_legal_status_is_not_assessed_and_reported_status_is_labelled():
    grant, application, partial = uspto_odp.parse_odp_response(FIXTURE, "q")
    for item in (grant, application, partial):
        assert item.extension["legal_status"] == "unknown_not_assessed"
    reported = application.extension["reported_application_status"]
    assert reported["text"] == "Non Final Action Mailed" and reported["code"] == "41"
    assert reported["date"] == "2024-01-10"
    assert "not a legal-status assessment" in reported["label"] and "not legal advice" in reported["label"]
    assert partial.extension["reported_application_status"] is None


def test_continuity_only_where_supplied_and_no_family_inferred():
    grant, application, _ = uspto_odp.parse_odp_response(FIXTURE, "q")
    assert grant.extension["continuity"] == [{
        "relation": "parent", "application_number": "15999999", "relationship": "is a Continuation of",
        "relationship_code": "CON", "filing_date": "2018-08-01", "patent_number": "10999999",
        "reported_status": "Patented Case", "origin": "source_declared",
        "verification": "source_declared_unverified"}]
    assert application.extension["continuity"] == []
    assert grant.extension["family_id"] is None and application.extension["family_id"] is None


def test_query_is_sent_as_plain_terms():
    params = uspto_odp.build_odp_params('glucose AND sensor:"housing" (A61B*)', 500)
    assert params == {"q": "glucose sensor housing A61B", "offset": 0, "limit": 50}
    with pytest.raises(ValueError):
        uspto_odp.build_odp_params(' :"()" AND ')


# ---------------------------------------------------------------- transport and statuses

def test_success_through_real_transport_sends_key_only_as_header(transport, caplog):
    session, _ = transport
    caplog.set_level(logging.DEBUG)
    out = odp_only()
    diag = out["provider_diagnostics"][0]
    assert diag["status"] == "success" and diag["records_returned"] == 3
    call = session.get.call_args
    url = call.args[0]
    assert url.startswith("https://api.uspto.gov/api/v1/patent/applications/search?")
    assert "q=glucose+sensor" in url and "limit=20" in url
    assert call.kwargs["headers"]["X-API-KEY"] == SECRET
    assert call.kwargs["allow_redirects"] is False
    assert SECRET not in url
    assert SECRET not in repr(providers._REQUEST_EVENTS)
    assert SECRET not in json.dumps(out["provider_diagnostics"]) and SECRET not in caplog.text
    assert {r["item"].record_type for r in out["results"]} == {
        "granted_patent", "patent_application", "unknown_document_status"}


def test_missing_key_is_blocked_with_no_request(transport, monkeypatch):
    session, _ = transport
    monkeypatch.delenv("USPTO_ODP_API_KEY")
    out = odp_only()
    diag = out["provider_diagnostics"][0]
    assert diag["status"] == "blocked_missing_credential" and diag["records_returned"] == 0
    assert "USPTO_ODP_API_KEY" in diag["error"]
    session.get.assert_not_called()
    assert out["facet_status"] == {"patents_ip": "unavailable"}


def test_key_is_never_sent_to_another_host(transport):
    session, _ = transport
    with pytest.raises(ValueError, match="fixed provider origin"):
        providers._request("https://api.datacite.org/dois", credential="uspto_odp", cache=False)
    session.get.assert_not_called()


def test_rate_limited_after_retries_honours_retry_after(transport):
    session, sleep = transport
    session.get.return_value = FakeResponse({"error": "Too Many Requests"}, status_code=429,
                                            headers={"Retry-After": "7"})
    diag = odp_only()["provider_diagnostics"][0]
    assert diag["status"] == "rate_limited" and diag["records_returned"] == 0
    assert diag["http_statuses"] == [429]
    assert session.get.call_count == 4
    assert [c.args[0] for c in sleep.call_args_list] == [7.0, 7.0, 7.0]


def test_rate_limit_then_success_recovers(transport):
    session, _ = transport
    session.get.side_effect = [FakeResponse({}, status_code=429, headers={"Retry-After": "2"}),
                               FakeResponse(FIXTURE)]
    assert odp_only()["provider_diagnostics"][0]["status"] == "success"


def test_malformed_json_is_an_error_not_zero_results(transport):
    session, _ = transport
    session.get.return_value = FakeResponse(raw=b"<html>gateway</html>")
    diag = odp_only()["provider_diagnostics"][0]
    assert diag["status"] == "error" and diag["records_returned"] == 0


@pytest.mark.parametrize("body", [
    [], {"unexpected": True}, {"count": 3, "patentFileWrapperDataBag": []},
    {"count": "many", "patentFileWrapperDataBag": []}, {"patentFileWrapperDataBag": "nope"},
    {"count": 1, "patentFileWrapperDataBag": [{"applicationMetaData": {"inventionTitle": "No number"}}]},
])
def test_unexpected_shapes_are_errors_not_zero_results(transport, body):
    session, _ = transport
    session.get.return_value = FakeResponse(body)
    diag = odp_only()["provider_diagnostics"][0]
    assert diag["status"] == "error" and "MalformedProviderResponse" in diag["error"]


def test_zero_results_only_on_a_real_200_empty_response(transport):
    session, _ = transport
    session.get.return_value = FakeResponse({"count": 0, "patentFileWrapperDataBag": []})
    diag = odp_only()["provider_diagnostics"][0]
    assert diag["status"] == "zero_results" and diag["http_statuses"] == [200]


def test_http_404_is_not_turned_into_zero_results(transport):
    session, _ = transport
    session.get.return_value = FakeResponse({"error": "No matching records"}, status_code=404)
    assert odp_only()["provider_diagnostics"][0]["status"] == "error"


def test_timeout_is_an_error(transport):
    session, _ = transport
    session.get.side_effect = requests.Timeout("read timed out")
    diag = odp_only()["provider_diagnostics"][0]
    assert diag["status"] == "error" and "Timeout" in diag["error"]
    assert session.get.call_count == 4


def test_refused_key_is_reported_as_provider_refusal(transport):
    session, _ = transport
    session.get.return_value = FakeResponse({"message": "Forbidden"}, status_code=403)
    assert odp_only()["provider_diagnostics"][0]["status"] == "blocked_provider_refused"


def test_proxy_refusal_is_egress_host_not_allowed(transport):
    session, _ = transport
    session.get.side_effect = requests.exceptions.ProxyError(
        OSError("Tunnel connection failed: 403 Forbidden"))
    assert odp_only()["provider_diagnostics"][0]["status"] == "blocked_egress_host_not_allowed"


def test_no_egress_proxy_is_reported_as_not_configured(transport, monkeypatch):
    session, _ = transport
    monkeypatch.delenv("SYCO_PUBLIC_EGRESS_PROXY")
    assert odp_only()["provider_diagnostics"][0]["status"] == "blocked_egress_not_configured"
    session.get.assert_not_called()


# ---------------------------------------------------------------- facet wiring

_KEYED_PATENT_SOURCES = {"EPO OPS": ("EPO_OPS_CONSUMER_KEY", "EPO_OPS_CONSUMER_SECRET"),
                         "Lens.org Patents": ("LENS_API_TOKEN",),
                         "OpenCorporates": ("OPENCORPORATES_API_TOKEN",)}


def _without_other_patent_keys(monkeypatch):
    for names in _KEYED_PATENT_SOURCES.values():
        for name in names:
            monkeypatch.delenv(name, raising=False)


def test_patents_facet_tries_odp_and_keeps_patentsview_paused(transport, monkeypatch):
    session, _ = transport
    monkeypatch.delenv("USPTO_ODP_API_KEY")
    _without_other_patent_keys(monkeypatch)
    assert list(FACET_PROVIDERS["patents_ip"]) == ["USPTO Open Data Portal", "USPTO PatentsView", "EPO OPS",
                                                   "Lens.org Patents", "OpenCorporates"]
    out = run_facet_search("glucose sensor", ["patents_ip"])
    status = {d["provider"]: d["status"] for d in out["provider_diagnostics"]}
    assert status == {"USPTO Open Data Portal": "blocked_missing_credential",
                      "USPTO PatentsView": "provider_paused",
                      **{name: "blocked_missing_credential" for name in _KEYED_PATENT_SOURCES}}
    session.get.assert_not_called()
    session.post.assert_not_called()


def test_patents_facet_with_key_returns_odp_records_and_still_reports_pause(transport, monkeypatch):
    _without_other_patent_keys(monkeypatch)
    out = run_facet_search("glucose sensor", ["patents_ip"])
    status = {d["provider"]: d["status"] for d in out["provider_diagnostics"]}
    assert status == {"USPTO Open Data Portal": "success", "USPTO PatentsView": "provider_paused",
                      **{name: "blocked_missing_credential" for name in _KEYED_PATENT_SOURCES}}
    assert out["facet_status"] == {"patents_ip": "partially_available"}
    assert len(out["results"]) == 3
