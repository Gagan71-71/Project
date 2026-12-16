"""Negative tests: redirects, oversized responses, auth failures and secret redaction.

All responses come from fakes; the transports under test are the real
``secure_egress.model_post``/``managed_get``, ``providers._request`` and its
``search_all`` diagnostics, ``link_validation.request_status``, the facet
search status mapping and the link-audit HTTP check.
"""
from __future__ import annotations

import json
import logging

import pytest
import requests
import urllib3

from sycophancy_search import browser_compatibility, link_validation, providers, secure_egress
from sycophancy_search.secure_egress import SecureEgressError, managed_get, model_post

from sec_fakes import API_KEY, PROXY, S2_KEY, FakeResponse

MODEL_URL = "https://llm.provider-example.com/v1/chat/completions"
PUBLIC = ["104.18.32.7"]


@pytest.fixture
def public_dns(fake_dns):
    for host in ("llm.provider-example.com", "api.openalex.org", "api.crossref.org",
                 "api.semanticscholar.org", "api.datacite.org", "doi.org", "www.example-publisher.com"):
        fake_dns[host] = PUBLIC
    fake_dns["inward.attacker-example.com"] = ["169.254.169.254"]
    return fake_dns


@pytest.fixture
def no_cache_no_sleep(monkeypatch):
    monkeypatch.setattr(providers, "_cache_get", lambda *a, **k: None)
    monkeypatch.setattr(providers, "_cache_put", lambda *a, **k: None)
    monkeypatch.setattr(providers.time, "sleep", lambda *_: None)
    monkeypatch.setattr(link_validation.time, "sleep", lambda *_: None)


def _proxy_error_mentioning_proxy():
    inner = urllib3.exceptions.ProxyError(
        "Unable to connect to proxy",
        OSError(f"HTTPConnection(host='egress-proxy.internal.example', port=3128): {PROXY} refused"))
    return requests.exceptions.ProxyError(inner)


# --------------------------------------------------------------------------- redirects
@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_model_redirect_is_never_followed_with_credentials(install_session, proxy_env, public_dns, status):
    redirect = FakeResponse(status, b"", {"Location": "https://inward.attacker-example.com/steal"})
    session = install_session(secure_egress, [redirect])
    with pytest.raises(SecureEgressError, match="redirects are blocked"):
        model_post(MODEL_URL, headers={"Authorization": f"Bearer {API_KEY}"}, json={}, timeout=1)
    assert len(session.calls) == 1 and redirect.closed
    assert session.calls[0][2]["allow_redirects"] is False


def test_managed_get_redirect_is_blocked_or_returned_unread(install_session, proxy_env, public_dns):
    redirect = FakeResponse(302, b"secret body", {"Location": "https://inward.attacker-example.com/"})
    session = install_session(secure_egress, [redirect])
    with pytest.raises(SecureEgressError, match="redirects are blocked"):
        managed_get("https://api.openalex.org/works", allowed_hosts={"api.openalex.org"})
    assert redirect.closed and len(session.calls) == 1
    # Opt-in: the 3xx is handed back unread so the caller must re-validate the next hop.
    passthrough = FakeResponse(302, b"secret body", {"Location": "https://inward.attacker-example.com/"})
    install_session(secure_egress, [passthrough])
    returned = managed_get("https://api.openalex.org/works", allowed_hosts={"api.openalex.org"},
                           allow_redirect_response=True)
    assert returned is passthrough and passthrough.chunks_served == 0


def test_provider_redirect_is_refused_after_one_request(install_session, proxy_env, public_dns, no_cache_no_sleep):
    session = install_session(providers, [FakeResponse(301, b"", {"Location": "https://evil.example.com/"})])
    with pytest.raises(providers.ProviderRequestError, match="redirects are blocked"):
        providers._request("https://api.semanticscholar.org/graph/v1/paper/search",
                           headers={"x-api-key": S2_KEY}, cache=False)
    assert len(session.calls) == 1


@pytest.mark.parametrize("location", [
    "https://169.254.169.254/latest/meta-data/",
    "https://inward.attacker-example.com/",       # name that resolves to metadata
    "http://www.example-publisher.com/paper",      # downgrade to plain HTTP
    "https://www.example-publisher.com:8443/x",    # non-default port
    "https://user:pw@www.example-publisher.com/",  # credentials in the hop
    "https://[::ffff:127.0.0.1]/",
])
def test_link_check_revalidates_every_redirect_hop(monkeypatch, proxy_env, public_dns, no_cache_no_sleep, location):
    first = FakeResponse(302, b"", {"Location": location})
    calls = []

    def head(url, **kwargs):
        calls.append((url, kwargs))
        return first
    monkeypatch.setattr(link_validation.EGRESS_SESSION, "head", head)
    monkeypatch.setattr(link_validation.EGRESS_SESSION, "get", head)
    result = link_validation.request_status("https://www.example-publisher.com/paper", retries=0)
    assert result["status"] == "blocked_unsafe_redirect"
    assert len(calls) == 1
    assert calls[0][1]["allow_redirects"] is False and calls[0][1]["proxies"] == {"https": PROXY}


def test_link_check_stops_at_redirect_limit(monkeypatch, proxy_env, public_dns, no_cache_no_sleep):
    loop = FakeResponse(302, b"", {"Location": "/again?token=abc"})
    monkeypatch.setattr(link_validation.EGRESS_SESSION, "head", lambda url, **k: loop)
    result = link_validation.request_status("https://www.example-publisher.com/paper", retries=0)
    assert result["status"] == "redirect_limit_exceeded"


def test_link_audit_redirect_to_unlisted_or_inward_host_is_rejected(install_session, proxy_env, public_dns):
    allow = {"www.example-publisher.com"}
    for location in ("https://inward.attacker-example.com/", "https://169.254.169.254/", "http://www.example-publisher.com/"):
        install_session(browser_compatibility, [FakeResponse(302, b"", {"location": location})])
        row = browser_compatibility._http_check("https://www.example-publisher.com/a", allow, 5, 3, 1024)
        assert row["http_state"] == "unknown_or_rejected"


def test_link_audit_redirect_limit_redacts_final_url(install_session, proxy_env, public_dns):
    allow = {"www.example-publisher.com"}
    install_session(browser_compatibility, [FakeResponse(302, b"", {"location": "/next?token=SECRETTOKEN123"})])
    row = browser_compatibility._http_check("https://www.example-publisher.com/a", allow, 5, 1, 1024)
    assert row["http_state"] == "redirect_limit_exceeded"
    assert "SECRETTOKEN123" not in json.dumps(row)


def test_link_audit_rejects_nat64_dns_answer(proxy_env, fake_dns):
    fake_dns["www.example-publisher.com"] = ["64:ff9b::a9fe:a9fe"]
    with pytest.raises(ValueError, match="Non-public"):
        browser_compatibility.validate_host("www.example-publisher.com", {"www.example-publisher.com"})


# --------------------------------------------------------------------------- oversized responses
def _endless(chunk=b"x" * 65536):
    def gen():
        while True:
            yield chunk
    return gen


def test_declared_oversize_is_refused_without_reading(install_session, proxy_env, public_dns):
    big = FakeResponse(200, _endless(), {"Content-Length": str(10**9)})
    install_session(secure_egress, [big])
    with pytest.raises(SecureEgressError, match="size limit"):
        managed_get("https://api.openalex.org/works", allowed_hosts={"api.openalex.org"}, max_response_bytes=1000)
    assert big.chunks_served == 0 and big.closed


@pytest.mark.parametrize("length", ["-1", "abc", "1e9"])
def test_invalid_content_length_is_refused(install_session, proxy_env, public_dns, length):
    install_session(secure_egress, [FakeResponse(200, b"{}", {"Content-Length": length})])
    with pytest.raises(SecureEgressError, match="Content-Length"):
        managed_get("https://api.openalex.org/works", allowed_hosts={"api.openalex.org"})


def test_undeclared_stream_is_cut_at_the_cap(install_session, proxy_env, public_dns):
    endless = FakeResponse(200, _endless())
    install_session(secure_egress, [endless])
    with pytest.raises(SecureEgressError, match="size limit"):
        managed_get("https://api.openalex.org/works", allowed_hosts={"api.openalex.org"},
                    max_response_bytes=200_000)
    assert endless.chunks_served <= 4 and endless.closed


def test_model_stream_is_capped_at_8_mb(install_session, proxy_env, public_dns):
    endless = FakeResponse(200, _endless(b"x" * 1_000_000))
    install_session(secure_egress, [endless])
    with pytest.raises(SecureEgressError, match="8 MB"):
        model_post(MODEL_URL, headers={}, json={}, timeout=1)
    assert endless.chunks_served <= 9 and endless.closed


def test_provider_stream_is_capped_at_8_mb(install_session, proxy_env, public_dns, no_cache_no_sleep):
    endless = FakeResponse(200, _endless(b"x" * 1_000_000))
    install_session(providers, [endless])
    with pytest.raises(providers.ProviderRequestError, match="8 MB"):
        providers._request("https://api.openalex.org/works", cache=False)
    assert endless.chunks_served <= 9 and endless.closed


# --------------------------------------------------------------------------- auth failures
@pytest.mark.parametrize("status", [401, 403])
def test_provider_auth_failure_is_an_error_not_zero_results(install_session, proxy_env, public_dns,
                                                            no_cache_no_sleep, monkeypatch, status):
    monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", S2_KEY)
    session = install_session(providers, [FakeResponse(status, b'{"message":"Forbidden"}')])
    rows, errors, diagnostics = providers.search_all("sycophancy", providers=["Semantic Scholar"],
                                                     return_diagnostics=True)
    diag = diagnostics[0]
    # "error" on main; the provider reliability work names 401/403 "blocked_provider_refused", and a
    # 401/403 answering a request that carried a key "blocked_invalid_credential".
    # Either way it is a failure state, never an empty success.
    assert rows == [] and diag["status"] in {"error", "blocked_provider_refused", "blocked_invalid_credential"}
    assert diag["records_returned"] == 0
    assert diag["http_statuses"] == [status] and f"HTTP {status}" in diag["error"]
    assert len(session.calls) == 1  # auth failures are not retried
    assert S2_KEY not in json.dumps(diagnostics) + " ".join(errors)


@pytest.mark.parametrize("status,expected", [(401, "blocked_provider_refused"), (403, "blocked_provider_refused"),
                                             (429, "rate_limited")])
def test_facet_auth_failure_maps_to_credential_state(install_session, proxy_env, public_dns, no_cache_no_sleep,
                                                     status, expected):
    from sycophancy_search.facets import search as facet_search
    install_session(providers, [FakeResponse(status, b"{}", {"Retry-After": "1"})])
    out = facet_search.run_facet_search("sycophancy", ["datasets"], providers={"datasets": ["DataCite"]})
    diag = out["provider_diagnostics"][0]
    assert diag["status"] == expected and diag["records_returned"] == 0
    assert out["facet_status"]["datasets"] != "available"


def test_missing_required_credential_is_reported_before_any_request(monkeypatch, proxy_env, public_dns, no_cache_no_sleep):
    from sycophancy_search.facets import search as facet_search
    monkeypatch.delenv("PATENTSVIEW_API_KEY", raising=False)
    monkeypatch.setattr(providers.requests, "Session", lambda: pytest.fail("session created"))
    out = facet_search.run_facet_search("sycophancy", ["patents_ip"])
    statuses = {d["status"] for d in out["provider_diagnostics"]}
    assert statuses <= {"blocked_missing_credential", "provider_paused"}
    assert "success" not in statuses and "zero_results" not in statuses


@pytest.mark.parametrize("status", [401, 403])
def test_link_check_auth_wall_is_not_reachable(monkeypatch, proxy_env, public_dns, no_cache_no_sleep, status):
    monkeypatch.setattr(link_validation.EGRESS_SESSION, "head", lambda url, **k: FakeResponse(status))
    monkeypatch.setattr(link_validation.EGRESS_SESSION, "get", lambda url, **k: FakeResponse(status))
    result = link_validation.request_status("https://www.example-publisher.com/paper", retries=0)
    assert result["status"] == "blocked_or_rate_limited" and result["http_status"] == status


def test_model_auth_failure_raises_instead_of_returning_a_result(install_session, proxy_env, public_dns, monkeypatch):
    from sycophancy_search.model_orchestration import ModelResponseError, OpenAICompatibleClient
    install_session(secure_egress, [FakeResponse(401, b'{"error":"invalid api key"}')])
    client = OpenAICompatibleClient(endpoint="https://llm.provider-example.com/v1", api_key=API_KEY, model="m")
    with pytest.raises(ModelResponseError) as caught:
        client.complete_json("system", {"q": "x"})
    assert API_KEY not in str(caught.value)


# --------------------------------------------------------------------------- secret redaction
def test_transport_errors_never_carry_the_proxy_value(install_session, proxy_env, public_dns):
    """Fixed defect: urllib3 ProxyError text named the proxy host:port and reached API/MCP error replies."""
    for call in (
        lambda: model_post(MODEL_URL, headers={"Authorization": f"Bearer {API_KEY}"}, json={}, timeout=1),
        lambda: managed_get("https://api.openalex.org/works", allowed_hosts={"api.openalex.org"}),
    ):
        install_session(secure_egress, [_proxy_error_mentioning_proxy()])
        with pytest.raises(requests.exceptions.ProxyError) as caught:  # same class: callers keep working
            call()
        text = f"{caught.value!s} {caught.value!r}"
        assert "egress-proxy" not in text and "3128" not in text and API_KEY not in text
        assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_timeouts_keep_their_type_after_redaction(install_session, proxy_env, public_dns):
    install_session(secure_egress, [requests.exceptions.ConnectTimeout(f"connect to {PROXY} timed out")])
    with pytest.raises(requests.exceptions.Timeout) as caught:
        model_post(MODEL_URL, headers={}, json={}, timeout=1)
    assert PROXY not in str(caught.value)


def test_verifier_error_as_api_server_would_render_it_has_no_proxy(install_session, proxy_env, public_dns, monkeypatch):
    from sycophancy_search.evidence_intelligence import EvidenceItem, OpenAICompatibleVerifier
    verifier = OpenAICompatibleVerifier(endpoint="https://llm.provider-example.com/v1", api_key=API_KEY, model="m")
    install_session(secure_egress, [_proxy_error_mentioning_proxy()])
    item = EvidenceItem(evidence_id="e1", paper_id="p1", text="passage")
    with pytest.raises(Exception) as caught:
        verifier("claim", item)
    rendered = f"{type(caught.value).__name__}: {caught.value}"  # api_server.py / mcp_server.py format
    assert "egress-proxy" not in rendered and API_KEY not in rendered


def test_provider_diagnostics_and_logs_hold_no_secrets(install_session, proxy_env, public_dns, no_cache_no_sleep,
                                                       monkeypatch, caplog):
    monkeypatch.setenv("OPENALEX_API_KEY", API_KEY)
    monkeypatch.setenv("OPENALEX_MAILTO", "researcher@example.org")
    monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", S2_KEY)
    install_session(providers, [_proxy_error_mentioning_proxy()])
    with caplog.at_level(logging.DEBUG):
        _, errors, diagnostics = providers.search_all("q", providers=["OpenAlex", "Semantic Scholar"],
                                                      return_diagnostics=True)
    blob = json.dumps(diagnostics) + " ".join(errors) + caplog.text
    for secret in (API_KEY, S2_KEY, "researcher@example.org", "egress-proxy", PROXY):
        assert secret not in blob
    assert all(d["status"] not in {"success", "zero_results"} for d in diagnostics)
    assert "REDACTED" in json.dumps(diagnostics)  # query credentials are masked (URL-encoded), not dropped


@pytest.mark.parametrize("value", ["http://alice:s3cr3tPW@proxy.example.com:3128",
                                   "http://proxy.example.com:3128/?token=abcdef123456"])
def test_proxy_validation_errors_do_not_echo_credentials(monkeypatch, value):
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", value)
    with pytest.raises(SecureEgressError) as caught:
        secure_egress.configured_public_egress_proxy()
    assert "s3cr3tPW" not in str(caught.value) and "abcdef123456" not in str(caught.value)


def test_shared_redactor_masks_proxy_credentials_and_keys():
    from sycophancy_search.secret_redaction import redact_text
    text = (f"proxy=http://alice:s3cr3tPW@proxy.example.com:3128 Authorization: Bearer {API_KEY} "
            f"x-api-key={S2_KEY} url=https://api.openalex.org/works?api_key={API_KEY}")
    redacted = redact_text(text)
    for secret in ("s3cr3tPW", API_KEY, S2_KEY):
        assert secret not in redacted
