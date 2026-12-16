"""Credential binding and allowlisting for the new facet providers, through the real `_request`."""
import json
from unittest.mock import patch

import pytest

from sycophancy_search import providers
from sycophancy_search.providers import MissingProviderCredential, ProviderRequestError, _request


class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None):
        self.payload, self.status_code, self.headers, self.closed = payload, status_code, headers or {}, False

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"{self.status_code} at https://search.patentsview.org/api/v1/patent/?q=secret")

    def iter_content(self, chunk_size):
        yield json.dumps(self.payload).encode()

    def json(self):
        return self.payload

    def close(self):
        self.closed = True


@pytest.fixture
def session(monkeypatch):
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example:8080")
    monkeypatch.delenv("PATENTSVIEW_API_KEY", raising=False)
    monkeypatch.delenv("COURTLISTENER_API_TOKEN", raising=False)
    with patch("sycophancy_search.providers.requests.Session") as factory, \
            patch("sycophancy_search.providers.validate_public_host"), \
            patch("sycophancy_search.providers._cache_get", return_value=None), \
            patch("sycophancy_search.providers._cache_put"), \
            patch("sycophancy_search.providers.time.sleep", return_value=None):
        s = factory.return_value
        s.get.return_value = FakeResponse({"ok": True})
        providers._REQUEST_EVENTS.clear()
        yield s


@pytest.mark.parametrize("host", sorted(providers.FACET_PROVIDER_HOSTS))
def test_facet_hosts_are_allowlisted(session, host):
    assert _request(f"https://{host}/x", cache=False) == {"ok": True}


def test_unlisted_host_still_refused(session):
    with pytest.raises(ValueError, match="allowlist"):
        _request("https://patentsview.example.org/x", cache=False)
    session.get.assert_not_called()


def test_missing_required_credential_fails_before_network(session):
    with pytest.raises(MissingProviderCredential, match="PATENTSVIEW_API_KEY"):
        _request("https://search.patentsview.org/api/v1/patent/", credential="patentsview",
                 credential_required=True, cache=False)
    session.get.assert_not_called()
    assert providers._REQUEST_EVENTS[-1]["error"] == "MissingProviderCredential"


def test_required_credential_sent_only_to_its_origin(session, monkeypatch):
    monkeypatch.setenv("PATENTSVIEW_API_KEY", "pv-secret-value")
    _request("https://search.patentsview.org/api/v1/patent/", credential="patentsview",
             credential_required=True, cache=False)
    assert session.get.call_args.kwargs["headers"]["X-Api-Key"] == "pv-secret-value"
    session.get.reset_mock()
    with pytest.raises(ValueError, match="fixed provider origin"):
        _request("https://api.datacite.org/dois", credential="patentsview", cache=False)
    session.get.assert_not_called()
    assert "pv-secret-value" not in repr(providers._REQUEST_EVENTS)


def test_optional_credential_absent_sends_no_auth_header(session):
    _request("https://www.courtlistener.com/api/rest/v4/search/", credential="courtlistener", cache=False)
    assert "Authorization" not in session.get.call_args.kwargs["headers"]


def test_optional_credential_uses_token_scheme(session, monkeypatch):
    monkeypatch.setenv("COURTLISTENER_API_TOKEN", "cl-token")
    _request("https://www.courtlistener.com/api/rest/v4/search/", credential="courtlistener", cache=False)
    assert session.get.call_args.kwargs["headers"]["Authorization"] == "Token cl-token"


def test_malformed_or_unknown_credential_refused_without_echo(session, monkeypatch):
    monkeypatch.setenv("PATENTSVIEW_API_KEY", "bad value\nwith newline")
    with pytest.raises(ValueError) as exc:
        _request("https://search.patentsview.org/x", credential="patentsview", cache=False)
    assert "bad value" not in str(exc.value)
    with pytest.raises(ValueError, match="unknown credential profile"):
        _request("https://search.patentsview.org/x", credential="nope", cache=False)
    session.get.assert_not_called()


def test_raw_authorization_header_is_still_rejected(session):
    with pytest.raises(ValueError, match="unsupported or unsafe header"):
        _request("https://www.courtlistener.com/x", headers={"Authorization": "Token x"}, cache=False)


def test_credential_cannot_combine_with_semantic_scholar_key(session, monkeypatch):
    monkeypatch.setenv("COURTLISTENER_API_TOKEN", "cl-token")
    with pytest.raises(ValueError):
        _request("https://www.courtlistener.com/x", headers={"x-api-key": "k"}, credential="courtlistener", cache=False)
    session.get.assert_not_called()


@pytest.mark.parametrize("status", [401, 403, 429])
def test_http_status_surfaces_as_number_without_url(session, status):
    session.get.return_value = FakeResponse({}, status_code=status)
    with pytest.raises(ProviderRequestError) as exc:
        _request("https://api.datacite.org/dois", cache=False)
    assert f"HTTP {status}" in str(exc.value)
    assert "secret" not in str(exc.value) and "patentsview" not in str(exc.value)
