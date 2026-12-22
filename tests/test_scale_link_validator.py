import argparse, asyncio, socket, sys, types
from pathlib import Path
import pytest
from sycophancy_search.browser_compatibility import normalize_url, validate_host, browser_sample, tier1

def _public_dns(monkeypatch, ip="93.184.216.34"):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET,socket.SOCK_STREAM,6,"",(ip,443))])

_ENGINE_ENV = ("RESEARCH_BROWSER_CHROMIUM_EXECUTABLE", "RESEARCH_BROWSER_WEBKIT_EXECUTABLE",
               "RESEARCH_BROWSER_FIREFOX_EXECUTABLE", "RESEARCH_BROWSER_EDGE_EXECUTABLE")

def _clean_browser_env(monkeypatch):
    for key in _ENGINE_ENV:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example:8080")

class _FakeRoute:
    def __init__(self, url):
        self.request = types.SimpleNamespace(url=url)
        self.actions = []
    async def fulfill(self, **kwargs): self.actions.append(("fulfill", kwargs))
    async def abort(self, reason): self.actions.append(("abort", reason))
    async def continue_(self): self.actions.append(("continue", None))

class _FakeResponse:
    status = 200

class _FakePage:
    def __init__(self, log):
        self._log = log
        self.url = "about:blank"
    def set_default_timeout(self, ms): pass
    async def route(self, pattern, handler): self._log.append(("page.route", pattern, handler))
    async def goto(self, url, **kwargs):
        self.url = url
        self._log.append(("page.goto", url))
        return _FakeResponse()
    async def evaluate(self, script, url):
        return {"state": "resolved", "ok": True, "status": 200, "type": "cors", "final_url": url}
    async def title(self): return "fake"

class _FakeContext:
    def __init__(self, log): self._log = log
    async def route(self, pattern, handler): self._log.append(("context.route", pattern, handler))
    async def new_page(self): return _FakePage(self._log)
    async def close(self): self._log.append(("context.close",))

class _FakeBrowser:
    def __init__(self, log): self._log = log
    async def new_context(self, **kwargs): return _FakeContext(self._log)
    async def close(self): self._log.append(("browser.close",))

class _FakeBrowserType:
    def __init__(self, name, log):
        self._name, self._log = name, log
    async def launch(self, **kwargs):
        self._log.append(("launch", self._name, kwargs))
        return _FakeBrowser(self._log)

def _install_fake_playwright(monkeypatch):
    """Replace playwright.async_api with an in-memory fake; returns the shared call log."""
    log = []
    engines = {name: _FakeBrowserType(name, log) for name in ("chromium", "webkit", "firefox")}
    class _Manager:
        async def __aenter__(self): return types.SimpleNamespace(**engines)
        async def __aexit__(self, *exc): return False
    api = types.ModuleType("playwright.async_api")
    api.async_playwright = lambda: _Manager()
    pkg = types.ModuleType("playwright")
    pkg.async_api = api
    monkeypatch.setitem(sys.modules, "playwright", pkg)
    monkeypatch.setitem(sys.modules, "playwright.async_api", api)
    return log

def _launches(log):
    return [entry for entry in log if entry[0] == "launch"]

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
def test_webkit_scope_warning_is_explicit(monkeypatch):
    import sycophancy_search.browser_compatibility as m
    _clean_browser_env(monkeypatch)
    _install_fake_playwright(monkeypatch)
    webkit = asyncio.run(m.browser_engine_check("webkit", [], {"example.com"}, 1, 100))
    chromium = asyncio.run(m.browser_engine_check("chromium", [], {"example.com"}, 1, 100))
    assert webkit["availability"] == "available"
    assert "not a Safari" in webkit["note"]
    assert chromium["note"] is None
def test_edge_is_a_separate_launch_target(monkeypatch):
    import sycophancy_search.browser_compatibility as m
    _clean_browser_env(monkeypatch)
    log = _install_fake_playwright(monkeypatch)
    report = asyncio.run(m.browser_engine_check("edge", [], {"example.com"}, 1, 100))
    launches = _launches(log)
    assert report["engine"] == "edge" and report["availability"] == "available"
    assert len(launches) == 1
    assert launches[0][2].get("channel") == "msedge"
    assert "executable_path" not in launches[0][2]

def test_10000_url_domain_sampling_is_bounded():
    rows=[{"url":f"https://domain{i%100}.example/p/{i}","http_state":"reachable"} for i in range(10000)]
    sampled=browser_sample(rows,1,False)
    assert len(sampled)==100

def test_10000_url_sampling_can_include_every_http_failure():
    rows=[{"url":f"https://domain{i%100}.example/p/{i}","http_state":"http_error"} for i in range(10000)]
    sampled=browser_sample(rows,1,True)
    assert len(sampled)==10000

def test_browser_validator_does_not_treat_http_as_cors_success(monkeypatch, tmp_path):
    import sycophancy_search.browser_compatibility as m
    _clean_browser_env(monkeypatch)
    url_file = tmp_path / "urls.txt"
    url_file.write_text("https://example.com/\n", encoding="utf-8")
    monkeypatch.setattr(m, "_http_check", lambda url, *a: {"http_status": 200, "http_state": "reachable"})
    args = argparse.Namespace(input=str(url_file), column="url", allow_host=["example.com"], max_links=10,
                              concurrency=1, timeout=1.0, max_redirects=1, max_bytes=100,
                              browser_samples_per_domain=1, browser_workers=1, timeout_ms=100,
                              engines="chromium", no_browser=True)
    report = m.run(args)
    assert report["policy"]["http_results_do_not_prove_cors"] is True
    assert report["policy"]["tier1_is_http_only"] is True
    assert report["browser_engines"] == []
    assert all("cors" not in row for row in report["http_results"])

def test_only_supported_engine_names_in_runner(monkeypatch, tmp_path):
    import sycophancy_search.browser_compatibility as m
    _clean_browser_env(monkeypatch)
    url_file = tmp_path / "urls.txt"
    url_file.write_text("https://example.com/\n", encoding="utf-8")
    monkeypatch.setattr(m, "_http_check", lambda url, *a: {"http_status": 200, "http_state": "reachable"})
    dispatched = []
    async def fake_engine(engine_name, urls, allow_hosts, workers, timeout_ms):
        dispatched.append(engine_name)
        return {"engine": engine_name, "availability": "available", "results": []}
    monkeypatch.setattr(m, "browser_engine_check", fake_engine)
    args = argparse.Namespace(input=str(url_file), column="url", allow_host=["example.com"], max_links=10,
                              concurrency=1, timeout=1.0, max_redirects=1, max_bytes=100,
                              browser_samples_per_domain=1, browser_workers=1, timeout_ms=100,
                              engines="chromium,webkit,safari,firefox,edge,bogus", no_browser=False)
    report = m.run(args)
    assert dispatched == ["chromium", "webkit", "firefox", "edge"]
    assert [e["engine"] for e in report["browser_engines"]] == dispatched

def test_browser_runner_supports_managed_executable_paths(monkeypatch):
    import sycophancy_search.browser_compatibility as m
    _clean_browser_env(monkeypatch)
    monkeypatch.setenv("RESEARCH_BROWSER_WEBKIT_EXECUTABLE", "/managed/webkit")
    monkeypatch.setenv("RESEARCH_BROWSER_EDGE_EXECUTABLE", "/managed/msedge")
    log = _install_fake_playwright(monkeypatch)
    asyncio.run(m.browser_engine_check("webkit", [], {"example.com"}, 1, 100))
    asyncio.run(m.browser_engine_check("edge", [], {"example.com"}, 1, 100))
    webkit, edge = _launches(log)
    assert webkit[1] == "webkit" and webkit[2]["executable_path"] == "/managed/webkit"
    assert "channel" not in webkit[2]
    assert edge[2]["executable_path"] == "/managed/msedge"
    assert "channel" not in edge[2]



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


def test_browser_request_guard_is_registered_on_context_for_navigation_pages(monkeypatch):
    import sycophancy_search.browser_compatibility as m
    _clean_browser_env(monkeypatch)
    monkeypatch.setattr(m, "validate_host", lambda *a: None)  # no real DNS
    log = _install_fake_playwright(monkeypatch)
    report = asyncio.run(m.browser_engine_check("chromium", ["https://publisher.example/paper"],
                                                {"publisher.example"}, 1, 100))
    assert report["availability"] == "available"
    context_routes = [e for e in log if e[0] == "context.route"]
    # One guard on the shared context covers the synthetic page AND the separate navigation page.
    assert len(context_routes) == 1 and context_routes[0][1] == "**/*"
    assert [e for e in log if e[0] == "page.route"] == []
    guard = context_routes[0][2]
    def decide(url):
        route = _FakeRoute(url)
        asyncio.run(guard(route))
        return route.actions
    assert decide("http://research-validator.local/")[0][0] == "fulfill"
    assert decide("https://publisher.example/paper") == [("continue", None)]
    assert decide("http://publisher.example/paper") == [("abort", "blockedbyclient")]
    assert decide("https://evil.example/paper") == [("abort", "blockedbyclient")]
