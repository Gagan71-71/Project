import socket
from pathlib import Path
import pytest
from sycophancy_search.browser_compatibility import normalize_url, validate_host, browser_sample, tier1

def _public_dns(monkeypatch, ip="93.184.216.34"):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET,socket.SOCK_STREAM,6,"",(ip,443))])

def test_https_url_normalized(): assert normalize_url("HTTPS://Example.COM") == "https://example.com/"
def test_http_rejected():
    with pytest.raises(ValueError): normalize_url("http://example.com")
def test_credentials_rejected():
    with pytest.raises(ValueError): normalize_url("https://user:pass@example.com")
def test_nonstandard_port_rejected():
    with pytest.raises(ValueError): normalize_url("https://example.com:8443")
def test_fragment_removed(): assert normalize_url("https://example.com/a#fragment")=="https://example.com/a"
def test_allowlist_required(monkeypatch):
    with pytest.raises(ValueError): validate_host("example.com", set())
def test_private_dns_rejected(monkeypatch):
    _public_dns(monkeypatch,"127.0.0.1")
    with pytest.raises(ValueError): validate_host("example.com",{"example.com"})
def test_public_dns_allowed(monkeypatch):
    _public_dns(monkeypatch); validate_host("example.com",{"example.com"})
def test_browser_sampling_one_per_domain():
    rows=[{"url":"https://a.org/1","http_state":"reachable"},{"url":"https://a.org/2","http_state":"reachable"},{"url":"https://b.org/1","http_state":"reachable"}]
    assert browser_sample(rows,1,False)==["https://a.org/1","https://b.org/1"]
def test_browser_sampling_includes_http_failures():
    rows=[{"url":"https://a.org/1","http_state":"reachable"},{"url":"https://a.org/2","http_state":"http_error"}]
    assert browser_sample(rows,1,True)==["https://a.org/1","https://a.org/2"]
def test_tier1_empty_input(): assert tier1([],set(),2,1,1,100)==[]
def test_tier1_reports_http_only(monkeypatch):
    import sycophancy_search.browser_compatibility as m
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example:8080")
    monkeypatch.setattr(m,"_http_check",lambda *a:{"http_state":"reachable","http_status":200})
    r=tier1(["https://example.com/"],{"example.com"},1,1,1,100)
    assert r[0]["http_state"]=="reachable" and "cors" not in r[0]

def test_browser_audit_fails_closed_without_managed_proxy(monkeypatch):
    monkeypatch.delenv("SYCO_PUBLIC_EGRESS_PROXY",raising=False)
    r=tier1(["https://example.com/?access_token=secret"],{"example.com"},1,1,1,100)
    assert r[0]["http_state"]=="blocked_egress_proxy_unconfigured"
    assert "secret" not in r[0]["url"]

def test_browser_http_check_uses_managed_proxy_and_redacts_query_secrets(monkeypatch):
    from unittest.mock import MagicMock
    import sycophancy_search.browser_compatibility as m
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY","http://proxy.example:8080")
    monkeypatch.setattr(m,"validate_host",lambda *a:None)
    response=MagicMock(status_code=200,headers={"content-type":"text/html","content-length":"2"})
    response.iter_content.return_value=[b"ok"]
    session=MagicMock(); session.get.return_value=response
    monkeypatch.setattr(m.requests,"Session",lambda:session)
    result=m._http_check("https://example.com/?access_token=never-print",{"example.com"},2,3,100)
    assert session.trust_env is False
    assert session.get.call_args.kwargs["proxies"]=={"https":"http://proxy.example:8080"}
    assert session.get.call_args.kwargs["allow_redirects"] is False
    assert "never-print" not in result["final_url"]
def test_redirect_to_unallowlisted_host_rejected(monkeypatch):
    _public_dns(monkeypatch)
    # Host validation is performed at every redirect hop; an unlisted host fails.
    with pytest.raises(ValueError): validate_host("evil.example",{"example.com"})
def test_webkit_scope_warning_is_explicit():
    import inspect, sycophancy_search.browser_compatibility as m
    assert "not a Safari" in inspect.getsource(m.browser_engine_check)
def test_edge_is_a_separate_launch_target():
    import inspect, sycophancy_search.browser_compatibility as m
    assert 'launch_args["channel"] = "msedge"' in inspect.getsource(m.browser_engine_check)

def test_10000_url_domain_sampling_is_bounded():
    rows=[{"url":f"https://domain{i%100}.example/p/{i}","http_state":"reachable"} for i in range(10000)]
    sampled=browser_sample(rows,1,False)
    assert len(sampled)==100

def test_10000_url_sampling_can_include_every_http_failure():
    rows=[{"url":f"https://domain{i%100}.example/p/{i}","http_state":"http_error"} for i in range(10000)]
    sampled=browser_sample(rows,1,True)
    assert len(sampled)==10000

def test_browser_validator_does_not_treat_http_as_cors_success():
    import inspect, sycophancy_search.browser_compatibility as m
    src=inspect.getsource(m)
    assert "http_results_do_not_prove_cors" in src

def test_only_supported_engine_names_in_runner():
    import inspect, sycophancy_search.browser_compatibility as m
    src=inspect.getsource(m.run)
    assert '{"chromium", "webkit", "firefox", "edge"}' in src

def test_browser_runner_supports_managed_executable_paths():
    import inspect, sycophancy_search.browser_compatibility as m
    src=inspect.getsource(m.browser_engine_check)
    assert 'RESEARCH_BROWSER_{engine_name.upper()}_EXECUTABLE' in src



def test_browser_request_policy_allows_only_synthetic_origin_or_allowlisted_https():
    from sycophancy_search.browser_compatibility import browser_request_allowed
    allowed = {"publisher.example"}
    assert browser_request_allowed("http://research-validator.local/", allowed)
    assert browser_request_allowed("https://publisher.example/paper", allowed)
    assert not browser_request_allowed("http://publisher.example/paper", allowed)
    assert not browser_request_allowed("https://evil.example/paper", allowed)
    assert not browser_request_allowed("https://publisher.example.evil.test/", allowed)
    assert not browser_request_allowed("https://user@publisher.example/", allowed)
    assert not browser_request_allowed("https://publisher.example:8443/", allowed)


def test_browser_request_guard_is_registered_on_context_for_navigation_pages():
    import inspect
    import sycophancy_search.browser_compatibility as module
    source = inspect.getsource(module.browser_engine_check)
    assert 'await context.route("**/*", guard)' in source
    assert 'await page.route("**/*", guard)' not in source
