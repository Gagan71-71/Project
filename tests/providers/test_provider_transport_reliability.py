"""Retry, Retry-After, timeout, malformed-response and blocked-state handling in the real `_request`."""
from __future__ import annotations

import email.utils
import time

import pytest
import requests
import urllib3

from sycophancy_search import providers
from sycophancy_search.providers import ProviderRequestError, ProviderResponseError, _request, search_all

from provider_fakes import ScriptedResponse as R

OPENALEX = "https://api.openalex.org/works"
OK = {"meta": {"count": 0}, "results": []}


def _last_event():
    return providers._REQUEST_EVENTS[-1]


def _run(name="OpenAlex", query="q"):
    rows, errors, diags = search_all(query, 5, providers=[name], return_diagnostics=True)
    return rows, errors, diags[0]


# --- Retry-After and back-off ------------------------------------------------

def test_429_with_retry_after_seconds_is_honoured_then_succeeds(transport):
    transport.script += [R({}, 429, {"Retry-After": "2"}), R(OK)]
    assert _request(OPENALEX, cache=False) == OK
    assert transport.sleeps == [2.0]
    event = _last_event()
    assert (event["attempts"], event["retries"], event["retry_reasons"]) == (2, 1, ["http_429"])
    assert event["retry_after_s"] == 2.0 and event["error"] == ""


def test_429_with_retry_after_http_date_is_honoured(transport):
    when = email.utils.formatdate(time.time() + 5, usegmt=True)
    transport.script += [R({}, 429, {"Retry-After": when}), R(OK)]
    _request(OPENALEX, cache=False)
    assert 3.0 <= transport.sleeps[0] <= 5.5


def test_retry_after_beyond_cap_fails_fast_as_rate_limited(transport):
    transport.script += [R({}, 429, {"Retry-After": "600"})]
    rows, errors, diag = _run()
    assert rows == [] and diag["status"] == "rate_limited" and diag["status_group"] == "rate_limited"
    assert transport.sleeps[:-1] == []  # only search_all's own inter-provider pause
    assert len(transport.calls) == 1
    assert diag["requests"][0]["retry_after_s"] == 600.0
    assert diag["requests"][0]["response_headers"]["retry-after"] == "600"
    assert "HTTP 429" in diag["error"]


def test_retry_after_of_an_hour_or_more_is_quota_exhausted_and_not_retried(transport):
    # A daily/hourly budget that is used up: no retry, and a status that says waiting
    # (not another network path) is the answer.
    transport.script += [R({}, 429, {"Retry-After": "3600"})]
    rows, errors, diag = _run()
    assert rows == [] and diag["status"] == "quota_exhausted" and diag["status_group"] == "quota_exhausted"
    assert len(transport.calls) == 1
    assert diag["requests"][0]["error_class"] == "quota_exhausted"


def test_persistent_429_exhausts_retries_and_reports_rate_limited(transport):
    transport.script += [R({}, 429) for _ in range(4)]
    _, _, diag = _run()
    assert diag["status"] == "rate_limited" and diag["error_class"] == "http_429"
    assert len(transport.calls) == providers.MAX_ATTEMPTS
    assert diag["retries"] == 3


def test_5xx_then_success_uses_exponential_backoff_with_jitter(transport):
    transport.script += [R({}, 503), R({}, 502), R(OK)]
    assert _request(OPENALEX, cache=False) == OK
    first, second = transport.sleeps
    assert 1.0 <= first < 2.0 and 2.0 <= second < 3.0
    assert _last_event()["retry_reasons"] == ["http_503", "http_502"]
    assert _last_event()["backoff_s"] == pytest.approx(first + second, abs=0.01)


def test_persistent_5xx_is_provider_unavailable_not_empty(transport):
    transport.script += [R({}, 500) for _ in range(4)]
    rows, errors, diag = _run()
    assert rows == [] and errors
    assert diag["status"] == "provider_unavailable" and diag["status_group"] == "unavailable"
    assert diag["error_class"] == "http_5xx"


def test_non_retryable_4xx_is_not_retried_even_if_raise_for_status_is_silent(transport):
    class Silent(R):
        def raise_for_status(self):
            pass
    transport.script += [Silent({"results": []}, 404)]
    with pytest.raises(ProviderRequestError, match="HTTP 404"):
        _request(OPENALEX, cache=False)
    assert len(transport.calls) == 1 and _last_event()["error_class"] == "http_4xx"


@pytest.mark.parametrize("status", [401, 403])
def test_provider_refusal_is_access_refused(transport, status):
    transport.script += [R({}, status)]
    _, _, diag = _run()
    assert diag["status"] == "blocked_provider_refused" and diag["status_group"] == "access_refused"


# --- Timeouts and connection failures ---------------------------------------

def test_timeout_is_passed_to_the_session_and_retried_to_timeout_status(transport):
    transport.script += [requests.Timeout("read timed out") for _ in range(4)]
    _, _, diag = _run()
    assert all(call["timeout"] == 25 for call in transport.calls)
    # A timeout has its own status, distinct from a 5xx / connection failure (RS-03).
    assert diag["status"] == "provider_timeout" and diag["error_class"] == "timeout"
    assert diag["status_group"] == "timeout"
    assert diag["requests"][0]["retry_reasons"] == ["timeout"] * 3


def test_timeout_then_success(transport):
    transport.script += [requests.ConnectTimeout("slow"), R(OK)]
    assert _request(OPENALEX, cache=False) == OK
    assert _last_event()["retry_reasons"] == ["timeout"]


def test_connection_error_exhaustion_is_unavailable(transport):
    transport.script += [requests.ConnectionError("reset") for _ in range(4)]
    _, _, diag = _run()
    assert diag["status"] == "provider_unavailable" and diag["error_class"] == "connection_error"


def test_proxy_tunnel_refusal_is_egress_blocked(transport):
    inner = urllib3.exceptions.ProxyError("proxy", OSError("Tunnel connection failed: 403 Forbidden"))
    transport.script += [requests.exceptions.ProxyError(inner)]
    _, _, diag = _run("arXiv")
    assert diag["status"] == "blocked_egress_host_not_allowed" and diag["status_group"] == "egress_blocked"
    assert len(transport.calls) == 1


def test_unreachable_proxy_is_egress_blocked_and_never_falls_back_to_direct(transport):
    # The configured proxy does not answer: retried (it may be reloading), reported as egress
    # blocked rather than a provider outage, and every attempt still goes to the proxy.
    def refused():
        return requests.exceptions.ProxyError(
            urllib3.exceptions.ProxyError("proxy", ConnectionRefusedError("[Errno 111] Connection refused")))
    transport.script += [refused() for _ in range(4)]
    _, _, diag = _run()
    assert diag["status"] == "blocked_egress_proxy_unreachable" and diag["status_group"] == "egress_blocked"
    assert len(transport.calls) == 4
    assert all(c["proxies"] == {"https": "http://proxy.example:3128"} for c in transport.calls)


def test_proxy_upstream_failure_is_retried_then_unavailable(transport):
    # Squid accepted the CONNECT but could not reach the provider (its 503): a network-path failure.
    def upstream():
        return requests.exceptions.ProxyError(
            urllib3.exceptions.ProxyError("proxy", OSError("Tunnel connection failed: 503 Service Unavailable")))
    transport.script += [upstream() for _ in range(4)]
    _, _, diag = _run()
    assert diag["status"] == "provider_unavailable" and diag["error_class"] == "proxy_upstream_failed"
    assert len(transport.calls) == 4
    assert diag["requests"][0]["proxy_tunnel_status"] == 503


def test_tls_failure_is_its_own_status_and_is_not_retried(transport):
    transport.script += [requests.exceptions.SSLError("certificate verify failed")]
    _, _, diag = _run()
    assert diag["status"] == "blocked_tls_failed" and diag["error_class"] == "tls_error"
    assert len(transport.calls) == 1


def test_diagnostic_headers_are_allowlisted_and_redacted(transport):
    headers = {"Retry-After": "1", "X-Request-ID": "abc-123", "Set-Cookie": "session=secret",
               "Server": "nginx", "Location": "https://evil.example/?api_key=leak"}
    transport.script += [R({}, 503, headers), R(OK)]
    _request(OPENALEX, cache=False)
    transport.script += [R({}, 404, dict(headers, **{"X-Request-ID": "x?api_key=leak"}))]
    with pytest.raises(ProviderRequestError):
        _request(OPENALEX, cache=False)
    kept = _last_event()["response_headers"]
    assert set(kept) <= set(providers._DIAGNOSTIC_HEADERS)
    assert "set-cookie" not in kept and "location" not in kept
    assert "leak" not in str(kept)


# --- Malformed responses ------------------------------------------------------

def test_malformed_json_is_an_error_and_is_not_cached(transport):
    transport.script += [R(raw=b"{not json")]
    rows, _, diag = _run()
    assert rows == [] and diag["status"] == "provider_malformed_response"
    assert diag["error_class"] == "malformed_response" and diag["status_group"] == "malformed_response"
    assert transport.cache_puts == []


def test_unexpected_shape_is_not_reported_as_zero_results(transport):
    transport.script += [R({"meta": {"count": 3}})]  # no "results" list
    _, _, diag = _run()
    assert diag["status"] == "provider_malformed_response" and diag["error_class"] == "malformed_response"
    assert transport.cache_puts == []


def test_request_validator_rejects_payload_before_cache(transport):
    transport.script += [R({"unexpected": True})]
    with pytest.raises(ProviderResponseError):
        _request(OPENALEX, validate=providers._validate_openalex)
    assert transport.cache_puts == []
    assert _last_event()["error_class"] == "malformed_response"


def test_invalid_cached_payload_is_a_miss(transport, monkeypatch):
    monkeypatch.setattr(providers, "_cache_get", lambda *a, **k: {"poisoned": True})
    transport.script += [R(OK)]
    assert _request(OPENALEX, validate=providers._validate_openalex) == OK
    assert len(transport.calls) == 1 and _last_event()["cache_hit"] is False


def test_valid_cached_payload_is_a_hit_without_network(transport, monkeypatch):
    monkeypatch.setattr(providers, "_cache_get", lambda *a, **k: OK)
    assert _request(OPENALEX, validate=providers._validate_openalex) == OK
    assert transport.calls == [] and _last_event()["cache_hit"] is True


# --- Blocked states before any socket ----------------------------------------

def test_egress_not_configured_is_blocked_and_recorded(transport, monkeypatch):
    monkeypatch.delenv("SYCO_PUBLIC_EGRESS_PROXY")
    rows, errors, diag = _run()
    assert rows == [] and diag["status"] == "blocked_egress_not_configured"
    assert diag["called"] is True and diag["requests"][0]["error_class"] == "egress_not_configured"
    assert transport.calls == []
    assert "proxy.example" not in repr(diag)


def test_dns_validation_failure_is_egress_blocked(transport, monkeypatch):
    def fail(*a, **k):
        raise providers.SecureEgressError("Outbound destination failed public DNS validation.")
    monkeypatch.setattr(providers, "validate_public_host", fail)
    _, _, diag = _run("Europe PMC")
    assert diag["status"] == "blocked_egress_dns_failed" and diag["status_group"] == "egress_blocked"
    assert transport.calls == []


def test_missing_required_credential_is_classified(transport, monkeypatch):
    monkeypatch.delenv("PATENTSVIEW_API_KEY", raising=False)
    with pytest.raises(providers.MissingProviderCredential) as raised:
        _request("https://search.patentsview.org/api/v1/patent/", credential="patentsview",
                 credential_required=True, cache=False)
    assert providers.classify_provider_failure(raised.value, providers._REQUEST_EVENTS) == (
        "blocked_missing_credential", "missing_credential")
    assert transport.calls == []


def test_paused_provider_is_classified_as_paused():
    class ProviderPaused(RuntimeError):
        pass
    assert providers.classify_provider_failure(ProviderPaused("paused"))[0] == "provider_paused"


@pytest.mark.parametrize("exc", [RuntimeError("x"), ValueError("x"), KeyError("x"),
                                 ProviderRequestError("x", error_class="http_5xx"),
                                 providers.SecureEgressError("SYCO_PUBLIC_EGRESS_PROXY missing")])
def test_no_failure_maps_to_a_success_status(exc):
    status, _ = providers.classify_provider_failure(exc)
    assert status not in providers.SUCCESS_STATUSES
    assert status in providers.STATUS_GROUPS


def test_genuine_empty_result_is_zero_results(transport):
    transport.script += [R(OK)]
    rows, errors, diag = _run()
    assert rows == [] and errors == [] and diag["status"] == "zero_results"
    assert diag["status_group"] == "success_empty"


def test_errors_and_events_never_echo_secrets(transport, monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", "sk-provider-secret")
    monkeypatch.setenv("OPENALEX_MAILTO", "private@example.org")
    transport.script += [R({}, 500) for _ in range(4)]
    _, errors, diag = _run()
    text = repr(diag) + repr(errors)
    assert "sk-provider-secret" not in text and "private@example.org" not in text
