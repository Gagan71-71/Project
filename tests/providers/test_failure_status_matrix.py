"""RS-03 / RS-04: every failure class has its own user-visible status, for every scholarly provider.

Classes: unavailable, invalid credentials, rate limited, timeout, malformed
response, proxy/egress failure (not configured, host refused by the proxy) and
no results. Each is injected through the scripted transport (no network) for
each of the six providers, through ``search_all`` and through the articles facet.
"""
from __future__ import annotations

import pytest
import requests
import urllib3

from sycophancy_search import providers
from sycophancy_search.facets import search as facet_search

from provider_fakes import ScriptedResponse as R

ALL = ["OpenAlex", "Crossref", "Semantic Scholar", "arXiv", "Europe PMC", "PubMed"]
# Providers whose requests can carry a credential, and the variable that supplies it.
CREDENTIAL_ENV = {"OpenAlex": "OPENALEX_API_KEY", "Semantic Scholar": "SEMANTIC_SCHOLAR_API_KEY",
                  "PubMed": "NCBI_API_KEY"}
EMPTY = {
    "OpenAlex": {"meta": {"count": 0}, "results": []},
    "Crossref": {"status": "ok", "message": {"total-results": 0, "items": []}},
    "Semantic Scholar": {"total": 0, "offset": 0},
    "arXiv": '<feed xmlns="http://www.w3.org/2005/Atom"></feed>',
    "Europe PMC": {"hitCount": 0},
    "PubMed": {"esearchresult": {"count": "0", "retmax": "0", "retstart": "0", "idlist": []}},
}
MALFORMED = {name: {"unexpected": True} for name in ALL} | {"arXiv": "<html>maintenance page</html>"}


def _tunnel_refused():
    return requests.exceptions.ProxyError(
        urllib3.exceptions.ProxyError("proxy", OSError("Tunnel connection failed: 403 Forbidden")))


def _invalid_credential(provider):
    if provider == "PubMed":  # NCBI answers a bad key with HTTP 400 and an "API key invalid" body
        return [R({"error": "API key invalid", "type": "invalid"}, status=400)]
    return [R({"message": "Forbidden"}, status=403)]


SCENARIOS = {
    "unavailable": lambda p: [R({"message": "unavailable"}, status=503)] * 4,
    "invalid_credentials": _invalid_credential,
    "rate_limited": lambda p: [R({"message": "slow down"}, status=429)] * 4,
    "timeout": lambda p: [requests.Timeout("read timed out")] * 4,
    "malformed_response": lambda p: [R(MALFORMED[p])],
    "egress_host_not_allowed": lambda p: [_tunnel_refused()],
    "egress_not_configured": None,  # no request is made
    "no_results": lambda p: [R(EMPTY[p])],
}
EXPECTED = {
    "unavailable": "provider_unavailable",
    "invalid_credentials": "blocked_invalid_credential",
    "rate_limited": "rate_limited",
    "timeout": "provider_timeout",
    "malformed_response": "provider_malformed_response",
    "egress_host_not_allowed": "blocked_egress_host_not_allowed",
    "egress_not_configured": "blocked_egress_not_configured",
    "no_results": "zero_results",
}


@pytest.fixture
def clean_env(monkeypatch):
    for name in ("OPENALEX_API_KEY", "SEMANTIC_SCHOLAR_API_KEY", "NCBI_API_KEY", "NCBI_EMAIL"):
        monkeypatch.delenv(name, raising=False)


def _arrange(transport, monkeypatch, provider, failure):
    if failure == "egress_not_configured":
        monkeypatch.delenv("SYCO_PUBLIC_EGRESS_PROXY", raising=False)
        return
    if failure == "invalid_credentials" and provider in CREDENTIAL_ENV:
        monkeypatch.setenv(CREDENTIAL_ENV[provider], "configured-but-wrong-key-123")
    transport.script += SCENARIOS[failure](provider)


def _expected(provider, failure):
    if failure == "invalid_credentials" and provider not in CREDENTIAL_ENV:
        # No credential exists for this provider; a 401/403 is the provider refusing the request.
        return "blocked_provider_refused"
    return EXPECTED[failure]


@pytest.mark.parametrize("failure", list(SCENARIOS))
@pytest.mark.parametrize("provider", ALL)
def test_each_failure_class_has_its_own_status(transport, monkeypatch, clean_env, provider, failure):
    _arrange(transport, monkeypatch, provider, failure)
    rows, _errors, diags = providers.search_all("q", 5, providers=[provider], return_diagnostics=True)
    diag = diags[0]
    assert rows == [] and diag["status"] == _expected(provider, failure)
    assert diag["status_label"] == providers.status_label(diag["status"])
    if failure != "no_results":
        assert diag["status"] not in providers.SUCCESS_STATUSES


@pytest.mark.parametrize("provider", ALL)
def test_statuses_and_labels_are_pairwise_distinct_per_provider(transport, monkeypatch, clean_env, provider):
    seen = {}
    for failure in SCENARIOS:
        with monkeypatch.context() as patch:
            transport.script.clear()
            _arrange(transport, patch, provider, failure)
            _, _, diags = providers.search_all("q", 5, providers=[provider], return_diagnostics=True)
            seen[failure] = (diags[0]["status"], diags[0]["status_label"], diags[0]["status_group"])
    statuses = [s for s, _, _ in seen.values()]
    labels = [label for _, label, _ in seen.values()]
    assert len(set(statuses)) == len(SCENARIOS), seen
    assert len(set(labels)) == len(SCENARIOS), seen


@pytest.mark.parametrize("failure", ["timeout", "malformed_response", "invalid_credentials", "unavailable"])
@pytest.mark.parametrize("provider", ["Semantic Scholar", "PubMed", "Europe PMC"])
def test_articles_facet_shows_the_same_status(transport, monkeypatch, clean_env, provider, failure):
    _arrange(transport, monkeypatch, provider, failure)
    out = facet_search.run_facet_search("q", ["articles"], providers={"articles": [provider]})
    diag = out["provider_diagnostics"][0]
    assert diag["status"] == _expected(provider, failure)
    assert diag["status_label"] == providers.status_label(diag["status"])
    assert out["facet_status"]["articles"] == "unavailable"


def test_every_status_has_a_distinct_label():
    assert set(providers.STATUS_LABELS) == set(providers.STATUS_GROUPS)
    assert len(set(providers.STATUS_LABELS.values())) == len(providers.STATUS_LABELS)
    for status, label in providers.STATUS_LABELS.items():
        if status in providers.SUCCESS_STATUSES:
            assert label.startswith("Searched")
        else:
            assert label.startswith(("Not searched", "Search failed"))
