"""Negative tests: proxy configuration and destination validation on the real code paths.

Every entry point that can open an outbound connection is driven with a fake
``requests.Session`` and a fake resolver. Each test asserts the request is
refused *before* a session is created (and, for proxy faults, before any DNS
lookup), so no credential or research content can leave the process.
"""
from __future__ import annotations

import pytest

from sycophancy_search import link_validation, providers, secure_egress
from sycophancy_search.secure_egress import (
    SecureEgressError, canonicalize_public_https_url, configured_public_egress_proxy,
    managed_get, model_post, validate_model_endpoint, validate_public_host,
)

from sec_fakes import PROXY, FakeResponse

MODEL_URL = "https://llm.provider-example.com/v1/chat/completions"


def _no_session(monkeypatch):
    def forbidden():
        raise AssertionError("a requests.Session was created for a request that must be refused")
    monkeypatch.setattr(secure_egress.requests, "Session", forbidden)


# --------------------------------------------------------------------------- proxy configuration
MALFORMED_PROXIES = [
    pytest.param("socks5://proxy.example.com:1080", id="socks-scheme"),
    pytest.param("ftp://proxy.example.com:21", id="ftp-scheme"),
    pytest.param("proxy.example.com:3128", id="no-scheme"),
    pytest.param("http://user:hunter2@proxy.example.com:3128", id="credentials"),
    pytest.param("http://user@proxy.example.com:3128", id="username-only"),
    pytest.param("http://@proxy.example.com:3128", id="empty-userinfo"),
    pytest.param("http://proxy.example.com:3128/path", id="path"),
    pytest.param("http://proxy.example.com:3128/?a=1", id="query"),
    pytest.param("http://proxy.example.com:3128/#frag", id="fragment"),
    pytest.param(" http://proxy.example.com:3128", id="leading-space"),
    pytest.param("http://proxy.example.com:3128\n", id="trailing-newline"),
    pytest.param("http://proxy.exa mple.com:3128", id="inner-space"),
    pytest.param("http://proxy.example.com\t:3128", id="tab"),
    pytest.param("http://proxy.example.com:3128\x7f", id="del-control"),
    pytest.param("http://proxy.example.com\\@evil.example:3128", id="backslash"),
    pytest.param("http://%70roxy.example.com:3128", id="percent-encoded-host"),
    pytest.param("http://proxy.example.com:99999", id="port-out-of-range"),
    pytest.param("http://", id="no-host"),
]


@pytest.mark.parametrize("value", ["", "   "], ids=["empty", "whitespace-only"])
def test_missing_proxy_fails_closed(monkeypatch, value):
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", value)
    with pytest.raises(SecureEgressError, match="SYCO_PUBLIC_EGRESS_PROXY is configured"):
        configured_public_egress_proxy()


def test_unset_proxy_fails_closed(monkeypatch):
    monkeypatch.delenv("SYCO_PUBLIC_EGRESS_PROXY", raising=False)
    with pytest.raises(SecureEgressError):
        configured_public_egress_proxy()


@pytest.mark.parametrize("value", MALFORMED_PROXIES)
def test_malformed_proxy_is_rejected_without_echoing_it(monkeypatch, value):
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", value)
    with pytest.raises(SecureEgressError) as caught:
        configured_public_egress_proxy()
    message = str(caught.value)
    assert value.strip() not in message
    assert "hunter2" not in message and "proxy.example.com" not in message


@pytest.mark.parametrize("value", ["http://proxy.example.com:3128", "https://proxy.example.com",
                                   "http://10.0.0.5:3128", "http://[fd00::5]:3128"])
def test_well_formed_operator_proxy_is_accepted(monkeypatch, value):
    # The proxy is operator infrastructure, so a private address is legitimate here.
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", value)
    assert configured_public_egress_proxy() == value


@pytest.mark.xfail(strict=False, reason="Residual: syntactically odd but harmless proxy forms are "
                   "accepted today; tightening belongs to validate_public_egress_proxy_value (PR #145).")
@pytest.mark.parametrize("value", ["http://proxy.example.com:0", "http://proxy.example.com:",
                                   "http://proxy.example.com:3128?", "http://proxy.example.com:3128#"])
def test_degenerate_proxy_forms_should_be_rejected(monkeypatch, value):
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", value)
    with pytest.raises(SecureEgressError):
        configured_public_egress_proxy()


@pytest.mark.parametrize("value", [None, "socks5://proxy.example.com:1080"], ids=["missing", "malformed"])
def test_every_transport_refuses_before_dns_or_socket(monkeypatch, fake_dns, value):
    if value is None:
        monkeypatch.delenv("SYCO_PUBLIC_EGRESS_PROXY", raising=False)
    else:
        monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", value)
    fake_dns["api.openalex.org"] = ["104.18.0.1"]
    fake_dns["llm.provider-example.com"] = ["104.18.0.2"]
    _no_session(monkeypatch)
    monkeypatch.setattr(providers, "_cache_get", lambda *a, **k: None)

    with pytest.raises(SecureEgressError):
        model_post(MODEL_URL, headers={"Authorization": "Bearer x"}, json={}, timeout=1)
    with pytest.raises(SecureEgressError):
        managed_get("https://api.openalex.org/works", allowed_hosts={"api.openalex.org"})
    with pytest.raises(SecureEgressError):
        providers._request("https://api.openalex.org/works", cache=False)
    status = link_validation.request_status("https://api.openalex.org/works")
    assert status["status"] == "blocked_egress_proxy_unconfigured"
    assert fake_dns.lookups == []


# --------------------------------------------------------------------------- destinations
BLOCKED_LITERALS = [
    # private IPv4
    "10.0.0.1", "172.16.5.4", "192.168.1.1", "100.64.0.1", "198.18.0.1",
    # loopback / unspecified / broadcast / reserved / multicast
    "127.0.0.1", "127.1.2.3", "0.0.0.0", "255.255.255.255", "240.0.0.1", "224.0.0.251",
    # link-local incl. cloud metadata endpoints
    "169.254.1.1", "169.254.169.254", "fe80::1", "fd00:ec2::254",
    # IPv6 private / loopback / documentation / multicast
    "::1", "::", "fc00::1", "2001:db8::1", "ff02::1",
    # IPv4-mapped and translated IPv6 forms of private or metadata targets
    "::ffff:127.0.0.1", "::ffff:169.254.169.254", "::ffff:10.0.0.1", "::ffff:8.8.8.8",
    "64:ff9b::a9fe:a9fe", "64:ff9b::7f00:1", "::a9fe:a9fe", "::7f00:1",
    "2002:a9fe:a9fe::1", "64:ff9b:1::a9fe:a9fe",
]


@pytest.mark.parametrize("ip", BLOCKED_LITERALS)
def test_non_public_ip_literals_are_refused_everywhere(monkeypatch, proxy_env, ip):
    host = f"[{ip}]" if ":" in ip else ip
    url = f"https://{host}/latest/meta-data/"
    _no_session(monkeypatch)
    with pytest.raises(SecureEgressError):
        validate_public_host(ip)
    with pytest.raises(SecureEgressError):
        canonicalize_public_https_url(url)
    with pytest.raises(SecureEgressError):
        validate_model_endpoint(f"https://{host}/v1", resolve_public_dns=False)
    with pytest.raises(SecureEgressError):
        model_post(f"https://{host}/v1/chat/completions", headers={}, json={}, timeout=1)
    # Even when a caller (wrongly) allowlists the literal, the public-address check still refuses.
    with pytest.raises(SecureEgressError):
        managed_get(url, allowed_hosts={ip})
    assert link_validation.request_status(url)["status"] == "missing_or_invalid_url"


ENCODED_LOOPBACK_OR_METADATA = [
    "2130706433",            # decimal 127.0.0.1
    "2852039166",            # decimal 169.254.169.254
    "0x7f000001",            # hex
    "0x7f.0x0.0x0.0x1",      # dotted hex
    "0177.0.0.1",            # octal
    "017700000001",          # octal integer
    "0251.0376.0251.0376",   # octal metadata
    "127.1",                 # short form
    "127.0.0.1.",            # root-dot alias
    "localhost", "LOCALHOST", "foo.localhost", "metadata.google.internal",
    "printer.local", "svc.home.arpa", "evil.onion", "xn--",
    "%31%32%37.0.0.1",       # percent-encoded authority
    "[::ffff:7f00:1]", "127.0.0.1:443@evil.example",
]


@pytest.mark.parametrize("host", ENCODED_LOOPBACK_OR_METADATA)
def test_alternative_ip_encodings_and_special_names_are_refused(monkeypatch, proxy_env, fake_dns, host):
    _no_session(monkeypatch)
    url = f"https://{host}/v1"
    with pytest.raises(SecureEgressError):
        canonicalize_public_https_url(url)
    with pytest.raises(SecureEgressError):
        validate_model_endpoint(url)
    with pytest.raises(SecureEgressError):
        managed_get(url, allowed_hosts={"api.openalex.org"})
    # providers._request refuses ambiguous raw authorities with SecureEgressError and
    # non-allowlisted hosts with ValueError; both happen before cache, DNS and socket.
    with pytest.raises((ValueError, SecureEgressError)):
        providers._request(url, cache=False)
    # None of these forms may even reach the resolver.
    assert fake_dns.lookups == []


@pytest.mark.parametrize("answers", [
    ["127.0.0.1"], ["169.254.169.254"], ["10.1.2.3"], ["::1"], ["fe80::1"],
    ["93.184.216.34", "10.0.0.7"],          # one private answer among public ones
    ["2606:4700::1", "::ffff:127.0.0.1"],   # mapped loopback hidden in AAAA
    ["64:ff9b::a9fe:a9fe"],                 # NAT64 route to metadata
    ["224.0.0.1"],
], ids=["loopback", "metadata", "private", "v6-loopback", "v6-link-local", "mixed", "mapped",
        "nat64", "multicast"])
def test_hostname_resolving_to_non_public_address_is_refused(monkeypatch, proxy_env, fake_dns, answers):
    """DNS-rebinding style: an allowlisted-looking name that resolves inward."""
    fake_dns["rebind.attacker-example.com"] = answers
    fake_dns["api.openalex.org"] = answers
    _no_session(monkeypatch)
    with pytest.raises(SecureEgressError, match="public IP|public DNS|not permitted"):
        canonicalize_public_https_url("https://rebind.attacker-example.com/x")
    with pytest.raises(SecureEgressError):
        model_post("https://rebind.attacker-example.com/v1/chat/completions", headers={}, json={}, timeout=1)
    with pytest.raises(SecureEgressError):
        managed_get("https://api.openalex.org/works", allowed_hosts={"api.openalex.org"})
    monkeypatch.setattr(providers, "_cache_get", lambda *a, **k: None)
    with pytest.raises(SecureEgressError):
        providers._request("https://api.openalex.org/works", cache=False)


def test_empty_dns_answer_is_refused(monkeypatch, proxy_env, fake_dns):
    fake_dns["empty.provider-example.com"] = []
    with pytest.raises(SecureEgressError, match="no DNS addresses"):
        validate_public_host("empty.provider-example.com")


def test_dns_failure_is_a_refusal_not_an_empty_result(monkeypatch, proxy_env, fake_dns):
    _no_session(monkeypatch)
    with pytest.raises(SecureEgressError, match="failed public DNS validation"):
        validate_public_host("nxdomain.provider-example.com")
    monkeypatch.setattr(providers, "_cache_get", lambda *a, **k: None)
    monkeypatch.setattr(providers.time, "sleep", lambda *_: None)
    _, errors, diagnostics = providers.search_all("sycophancy", providers=["OpenAlex"],
                                                  return_diagnostics=True)
    # "error" on main; the provider reliability work names it "blocked_egress_dns_failed".
    assert diagnostics[0]["status"] in {"error", "blocked_egress_dns_failed"}
    assert diagnostics[0]["records_returned"] == 0
    assert "DNS" in diagnostics[0]["error"] and errors


def test_public_destination_is_accepted_and_canonicalized(proxy_env, fake_dns):
    fake_dns["llm.provider-example.com"] = ["104.18.32.7", "2606:4700::6810:2007"]
    assert canonicalize_public_https_url("https://LLM.Provider-Example.com/v1") == \
        "https://llm.provider-example.com/v1"
    assert validate_model_endpoint("https://llm.provider-example.com/v1/") == \
        "https://llm.provider-example.com/v1"


@pytest.mark.parametrize("url", [
    "https://evil.example.com/works",            # not on the allowlist
    "https://api.openalex.org.evil.example/works",
    "https://evil.example/@api.openalex.org/",
    "http://api.openalex.org/works",             # plain HTTP
    "https://api.openalex.org:8443/works",       # non-default port
    "https://user:pw@api.openalex.org/works",    # userinfo
])
def test_unapproved_provider_origin_is_refused_before_cache_dns_or_socket(monkeypatch, proxy_env, fake_dns, url):
    _no_session(monkeypatch)
    monkeypatch.setattr(providers, "_cache_get", lambda *a, **k: pytest.fail("cache consulted"))
    with pytest.raises((ValueError, SecureEgressError)):
        providers._request(url)
    with pytest.raises(SecureEgressError):
        managed_get(url, allowed_hosts={"api.openalex.org"})
    assert fake_dns.lookups == []


def test_ambient_proxy_variables_are_ignored(install_session, proxy_env, fake_dns):
    fake_dns["api.openalex.org"] = ["104.18.0.1"]
    session = install_session(secure_egress, [FakeResponse(200, b"{}")])
    managed_get("https://api.openalex.org/works", allowed_hosts={"api.openalex.org"})
    method, url, kwargs = session.calls[0]
    assert session.trust_env is False
    assert kwargs["proxies"] == {"https": PROXY}
    assert kwargs["allow_redirects"] is False and kwargs["stream"] is True
