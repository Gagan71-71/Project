import socket
import socketserver
import threading
from urllib.parse import urlsplit

import pytest

from sycophancy_search.secure_egress import (
    SecureEgressError, managed_get, model_post, validate_model_endpoint,
)


def test_model_endpoint_rejects_private_and_credential_bearing_destinations():
    for endpoint in (
        "http://model.example/v1", "https://user:pass@model.example/v1",
        "https://model.example:8443/v1", "https://model.example/v1?token=leak",
        "https://127.0.0.1/v1", "https://[::1]/v1",
    ):
        with pytest.raises(SecureEgressError):
            validate_model_endpoint(endpoint, resolve_public_dns=False)


def test_model_request_requires_explicit_managed_proxy_before_network(monkeypatch):
    monkeypatch.delenv("SYCO_PUBLIC_EGRESS_PROXY", raising=False)
    import sycophancy_search.secure_egress as egress
    called=[]
    monkeypatch.setattr(egress, "validate_model_endpoint", lambda *a, **k: called.append(True))
    with pytest.raises(SecureEgressError, match="SYCO_PUBLIC_EGRESS_PROXY"):
        model_post("https://model.example/v1/chat/completions", headers={"Authorization":"Bearer hidden"}, json={}, timeout=1)
    assert called==[]


def test_managed_get_does_not_issue_dns_queries_before_proxy_configuration(monkeypatch):
    monkeypatch.delenv("SYCO_PUBLIC_EGRESS_PROXY",raising=False)
    import sycophancy_search.secure_egress as egress
    called=[]
    monkeypatch.setattr(egress,"validate_public_host",lambda *a:called.append(True))
    with pytest.raises(SecureEgressError,match="SYCO_PUBLIC_EGRESS_PROXY"):
        managed_get("https://api.openalex.org/works",allowed_hosts={"api.openalex.org"})
    assert called==[]


def test_model_request_uses_only_explicit_proxy_and_never_follows_redirects(monkeypatch):
    import sycophancy_search.secure_egress as egress
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example:8080")
    monkeypatch.setattr(egress, "validate_model_endpoint", lambda *a, **k: a[0])

    class Response:
        status_code = 307
        closed = False
        def close(self): self.closed = True

    class Session:
        def __init__(self): self.trust_env=True; self.call=None
        def post(self, *args, **kwargs): self.call=(args,kwargs); return Response()
        def close(self): pass
    session=Session()
    monkeypatch.setattr(egress.requests, "Session", lambda:session)
    monkeypatch.setenv("HTTPS_PROXY", "http://attacker.example:8888")
    with pytest.raises(SecureEgressError, match="redirects are blocked"):
        model_post("https://model.example/v1/chat/completions", headers={"Authorization":"Bearer key"}, json={}, timeout=1)
    assert session.trust_env is False
    assert session.call[1]["proxies"] == {"https":"http://proxy.example:8080"}
    assert session.call[1]["allow_redirects"] is False


def test_model_response_is_bounded_before_json_parsing(monkeypatch):
    import sycophancy_search.secure_egress as egress
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example:8080")
    monkeypatch.setattr(egress, "validate_model_endpoint", lambda *a, **k: a[0])
    class Response:
        status_code=200; headers={}; closed=False
        def iter_content(self, size): yield b"x"*8_000_001
        def close(self): self.closed=True
    class Session:
        def post(self,*a,**k): return response
        def close(self): pass
    response=Response()
    monkeypatch.setattr(egress.requests,"Session",Session)
    with pytest.raises(SecureEgressError,match="8 MB"):
        model_post("https://model.example/v1/chat/completions",headers={},json={},timeout=1)
    assert response.closed


def test_model_endpoint_rejects_mixed_public_and_private_dns(monkeypatch):
    public=(socket.AF_INET,socket.SOCK_STREAM,6,"",("93.184.216.34",443))
    private=(socket.AF_INET,socket.SOCK_STREAM,6,"",("169.254.169.254",443))
    monkeypatch.setattr(socket,"getaddrinfo",lambda *a,**k:[public,private])
    with pytest.raises(SecureEgressError,match="public IP"):
        validate_model_endpoint("https://model.example.org/v1")


def test_real_connection_attempt_is_sent_to_configured_policy_proxy(monkeypatch):
    """Real local TCP proxy test: simulates a DNS-rebinding block at the proxy."""
    import sycophancy_search.secure_egress as egress
    accepted=[]
    class Proxy(socketserver.BaseRequestHandler):
        def handle(self):
            data=b""
            while b"\r\n\r\n" not in data and len(data)<8192:
                chunk=self.request.recv(1024)
                if not chunk: break
                data+=chunk
            line=data.split(b"\r\n",1)[0].decode("ascii","replace")
            accepted.append(line)
            # Test proxy's configured DNS view maps this public-looking name to a
            # private address and blocks CONNECT before a tunnel can be established.
            if line == "CONNECT rebinding.example.org:443 HTTP/1.0" or line == "CONNECT rebinding.example.org:443 HTTP/1.1":
                status="403 Forbidden"
            else:
                status="403 Forbidden"
            self.request.sendall(f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())

    try:
        server=socketserver.ThreadingTCPServer(("127.0.0.1",0),Proxy)
    except PermissionError:
        pytest.skip("Local socket binding is restricted in this runtime")
    server.daemon_threads=True
    thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY",f"http://127.0.0.1:{server.server_address[1]}")
    # The application DNS check observes a public address; the independent proxy
    # fixture uses a private mapping, modeling a rebinding race at connection time.
    monkeypatch.setattr(egress, "validate_public_host", lambda host, port: None)
    real_dns=socket.getaddrinfo
    def fake_dns(host,*args,**kwargs):
        if host=="rebinding.example.org":
            return [(socket.AF_INET,socket.SOCK_STREAM,6,"",("93.184.216.34",443))]
        return real_dns(host,*args,**kwargs)
    monkeypatch.setattr(socket,"getaddrinfo",fake_dns)
    try:
        with pytest.raises(Exception):
            model_post("https://rebinding.example.org/v1/chat/completions",headers={"Authorization":"Bearer secret"},json={},timeout=2)
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=2)
    assert accepted and accepted[0].startswith("CONNECT rebinding.example.org:443 HTTP/")


def test_real_provider_get_uses_proxy_and_does_not_follow_proxy_redirect(monkeypatch):
    accepted=[]
    class Proxy(socketserver.BaseRequestHandler):
        def handle(self):
            data=b""
            while b"\r\n\r\n" not in data and len(data)<8192:
                chunk=self.request.recv(1024)
                if not chunk: break
                data+=chunk
            accepted.append(data.split(b"\r\n",1)[0].decode("ascii","replace"))
            self.request.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
    try:
        server=socketserver.ThreadingTCPServer(("127.0.0.1",0),Proxy)
    except PermissionError:
        pytest.skip("Local socket binding is restricted in this runtime")
    server.daemon_threads=True
    thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY",f"http://127.0.0.1:{server.server_address[1]}")
    import sycophancy_search.secure_egress as egress
    monkeypatch.setattr(egress,"validate_public_host",lambda host,port:None)
    try:
        with pytest.raises(Exception):
            managed_get("https://api.crossref.org/works?rows=1",allowed_hosts={"api.crossref.org"},timeout=2)
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=2)
    assert accepted and accepted[0].startswith("CONNECT api.crossref.org:443 HTTP/")



@pytest.mark.parametrize("content_length", ["not-a-number", "-1"])
def test_invalid_content_length_is_rejected_and_response_closed(monkeypatch, content_length):
    import sycophancy_search.secure_egress as egress
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example:8080")
    monkeypatch.setattr(egress, "validate_model_endpoint", lambda *a, **k: a[0])

    class Response:
        status_code = 200
        headers = {"Content-Length": content_length}
        closed = False
        def iter_content(self, size):
            yield b'"payload"'
        def close(self):
            self.closed = True

    response = Response()
    class Session:
        def post(self, *args, **kwargs):
            return response
        def close(self):
            pass
    monkeypatch.setattr(egress.requests, "Session", Session)

    with pytest.raises(SecureEgressError, match="invalid Content-Length"):
        model_post("https://model.example/v1/chat/completions", headers={}, json={}, timeout=1)
    assert response.closed


def test_bounded_model_response_is_closed_after_body_is_buffered(monkeypatch):
    import sycophancy_search.secure_egress as egress
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example:8080")
    monkeypatch.setattr(egress, "validate_model_endpoint", lambda *a, **k: a[0])

    class Response:
        status_code = 200
        headers = {"Content-Length": "9"}
        closed = False
        def iter_content(self, size):
            yield bytes([34]) + b"payload" + bytes([34])
        def close(self):
            self.closed = True
        def json(self):
            import json
            return json.loads(self._content)

    response = Response()
    class Session:
        def post(self, *args, **kwargs):
            return response
        def close(self):
            pass
    monkeypatch.setattr(egress.requests, "Session", Session)

    result = model_post("https://model.example/v1/chat/completions", headers={}, json={}, timeout=1)
    assert response.closed
    assert result.json() == "payload"

@pytest.mark.parametrize("url", [
    "https://@api.openalex.org/works",
    "https://api.openalex.org%2e.evil/works",
    "https://api.openalex.org\\evil.example/works",
    "https://api.openalex.org\n/works",
])
def test_managed_get_rejects_ambiguous_url_authority_before_dns(monkeypatch, url):
    import sycophancy_search.secure_egress as egress

    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example:8080")
    dns_calls = []
    monkeypatch.setattr(egress, "validate_public_host", lambda *args: dns_calls.append(args))

    with pytest.raises(SecureEgressError):
        managed_get(url, allowed_hosts={"api.openalex.org"})

    assert dns_calls == []


@pytest.mark.parametrize("proxy", [
    "http://@proxy.example:8080",
    "http://proxy%2eexample:8080",
    "http://proxy.example\ninternal:8080",
])
def test_proxy_rejects_ambiguous_authority_and_control_characters(monkeypatch, proxy):
    import sycophancy_search.secure_egress as egress

    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", proxy)
    with pytest.raises(SecureEgressError):
        egress.configured_public_egress_proxy()


def test_public_host_normalizes_idna_before_dns(monkeypatch):
    import sycophancy_search.secure_egress as egress

    public = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
    queried = []
    def fake_getaddrinfo(host, port, **kwargs):
        queried.append(host)
        return [public]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    egress.validate_public_host("exämple.org", 443)

    assert queried == ["xn--exmple-cua.org"]

@pytest.mark.parametrize("endpoint", [
    "https://@93.184.216.34/v1",
    "https://93.184.216.34%2eexample/v1",
    "https://93.184.216.34\\evil.example/v1",
    "https://93.184.216.34\n/v1",
])
def test_model_endpoint_rejects_ambiguous_authority_before_dns(endpoint):
    with pytest.raises(SecureEgressError):
        validate_model_endpoint(endpoint, resolve_public_dns=False)




@pytest.mark.parametrize("hostname", [
    "localhost",
    "api..openalex.org",
    ".api.openalex.org",
    "api.openalex.org.",
    "api.openalex.org..",
    "api_openalex.org",
    "-api.openalex.org",
    "api-.openalex.org",
    "a" * 64 + ".example.org",
    "a" * 63 + "." + "b" * 63 + "." + "c" * 63 + "." + "d" * 63,
    "api.123",
    "2130706433",
    "0177.0.0.1",
    "0x7f000001",
    "metadata.local",
    "service.internal",
    "host.example.test",
])
def test_public_host_rejects_ambiguous_or_non_public_dns_names_before_resolution(monkeypatch, hostname):
    import sycophancy_search.secure_egress as egress

    def unexpected_dns(*args, **kwargs):
        pytest.fail("invalid DNS names must be rejected before resolution")

    monkeypatch.setattr(egress.socket, "getaddrinfo", unexpected_dns)
    with pytest.raises(SecureEgressError):
        egress.validate_public_host(hostname, 443)


@pytest.mark.parametrize("hostname", [
    "::ffff:93.184.216.34",
    "::ffff:169.254.169.254",
])
def test_public_host_rejects_ipv4_mapped_ipv6_literals(hostname):
    import sycophancy_search.secure_egress as egress

    with pytest.raises(SecureEgressError, match="IPv4-mapped IPv6"):
        egress.validate_public_host(hostname, 443)


def test_public_host_rejects_ipv4_mapped_ipv6_dns_answers(monkeypatch):
    import sycophancy_search.secure_egress as egress

    mapped = (
        socket.AF_INET6, socket.SOCK_STREAM, 6, "",
        ("::ffff:93.184.216.34", 443, 0, 0),
    )
    monkeypatch.setattr(egress.socket, "getaddrinfo", lambda *args, **kwargs: [mapped])

    with pytest.raises(SecureEgressError, match="IPv4-mapped IPv6"):
        egress.validate_public_host("mapped.example.org", 443)


@pytest.mark.parametrize("endpoint", [
    "https://api..openalex.org/v1",
    "https://api.openalex.org./v1",
    "https://0177.0.0.1/v1",
    "https://[::ffff:93.184.216.34]/v1",
])
def test_model_endpoint_rejects_ambiguous_dns_and_mapped_ipv6_before_resolution(endpoint):
    with pytest.raises(SecureEgressError):
        validate_model_endpoint(endpoint, resolve_public_dns=False)


def test_managed_get_rejects_noncanonical_hostname_before_proxy_or_dns(monkeypatch):
    import sycophancy_search.secure_egress as egress

    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example.org:8080")
    dns_calls = []
    monkeypatch.setattr(egress, "validate_public_host", lambda *args: dns_calls.append(args))

    with pytest.raises(SecureEgressError):
        managed_get("https://api.openalex.org../works", allowed_hosts={"api.openalex.org"})

    assert dns_calls == []



def test_managed_get_sends_the_same_ascii_hostname_used_for_dns_validation(monkeypatch):
    import sycophancy_search.secure_egress as egress

    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example.org:8080")
    public = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
    resolved = []
    def fake_getaddrinfo(host, port, **kwargs):
        resolved.append(host)
        return [public]
    monkeypatch.setattr(egress.socket, "getaddrinfo", fake_getaddrinfo)

    class Response:
        status_code = 200
        headers = {"Content-Length": "2"}
        def iter_content(self, size):
            yield b"{}"
        def close(self):
            pass

    class Session:
        def __init__(self):
            self.trust_env = True
            self.requested_url = None
        def get(self, url, **kwargs):
            self.requested_url = url
            return Response()
        def close(self):
            pass

    session = Session()
    monkeypatch.setattr(egress.requests, "Session", lambda: session)
    egress.managed_get(
        "https://exämple.org/works",
        allowed_hosts={"exämple.org"},
        max_response_bytes=16,
    )

    assert resolved == ["xn--exmple-cua.org"]
    assert session.requested_url == "https://xn--exmple-cua.org/works"
    assert session.trust_env is False


def test_model_post_uses_canonical_ascii_hostname_after_dns_validation(monkeypatch):
    import sycophancy_search.secure_egress as egress

    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example.org:8080")
    public = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
    resolved = []
    def fake_getaddrinfo(host, port, **kwargs):
        resolved.append(host)
        return [public]
    monkeypatch.setattr(egress.socket, "getaddrinfo", fake_getaddrinfo)

    class Response:
        status_code = 200
        headers = {"Content-Length": "2"}
        def iter_content(self, size):
            yield b"{}"
        def close(self):
            pass

    class Session:
        def __init__(self):
            self.trust_env = True
            self.requested_url = None
        def post(self, url, **kwargs):
            self.requested_url = url
            return Response()
        def close(self):
            pass

    session = Session()
    monkeypatch.setattr(egress.requests, "Session", lambda: session)
    egress.model_post(
        "https://exämple.org/v1/chat/completions",
        headers={},
        json={},
        timeout=1,
    )

    assert resolved == ["xn--exmple-cua.org"]
    assert session.requested_url == "https://xn--exmple-cua.org/v1/chat/completions"
    assert session.trust_env is False
