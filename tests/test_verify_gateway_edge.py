"""Tests for scripts/ci/verify_gateway_edge.py (local TLS servers only; no network)."""
from __future__ import annotations

import datetime
import http.server
import importlib.util
import json
import ssl
import sys
import threading
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "ci" / "verify_gateway_edge.py"
_spec = importlib.util.spec_from_file_location("verify_gateway_edge", _PATH)
ge = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = ge
_spec.loader.exec_module(ge)

HOST = "gateway-mac.tail0000.ts.net"
URL = f"https://{HOST}/v1/triage"


# ------------------------------------------------------------------ URL parsing
@pytest.mark.parametrize("url", [
    "",
    "http://gateway-mac.tail0000.ts.net/v1/triage",
    "https://gateway-mac.example.com/v1/triage",
    "https://ts.net/v1/triage",
    "https://user:pw@gateway-mac.tail0000.ts.net/v1/triage",
    "https://gateway-mac.tail0000.ts.net:8443/v1/triage",
    "https://gateway-mac.tail0000.ts.net/prefix/v1/triage",
    "https://gateway-mac.tail0000.ts.net/v1/triage?x=1",
    "https://gateway-mac.tail0000.ts.net/",
])
def test_rejects_urls_that_are_not_the_gateway_triage_endpoint(url):
    with pytest.raises(ge.GatewayUrlError):
        ge.parse_gateway_url(url)


def test_accepts_the_gateway_triage_endpoint():
    assert ge.parse_gateway_url(URL) == (HOST, "/v1/triage")
    assert ge.parse_gateway_url(f"https://{HOST}:443/v1/triage") == (HOST, "/v1/triage")


# ------------------------------------------------------------------ decision logic
def fake_probe(table):
    def probe(method, path, body):
        outcome = table[(method, path)]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome
    return probe


GOOD = {
    ("GET", "/health"): (200, json.dumps({"status": "ok", "service": "ollama-gateway", "version": "1.3.3"}).encode()),
    ("POST", "/v1/triage"): (401, b'{"error":"unauthorized"}'),
    ("GET", ge.UNKNOWN_PATH): (404, b'{"error":"not_found"}'),
}


def test_authenticated_gateway_edge_passes():
    result = ge.verify(fake_probe(GOOD), "/v1/triage")
    assert result["status"] == "PASS"
    assert set(result["checks"]) == {"tls_identity", "health", "auth_required", "no_catch_all"}


@pytest.mark.parametrize("key,outcome,failing", [
    # Gateway answers a triage request without a token: the edge is not authenticated.
    (("POST", "/v1/triage"), (200, b"{}"), "auth_required"),
    (("POST", "/v1/triage"), (415, b"{}"), "auth_required"),
    # Some other web service on 443.
    (("GET", "/health"), (200, b'{"status":"ok"}'), "health"),
    (("GET", "/health"), (200, b"<html>hello</html>"), "health"),
    (("GET", "/health"), (404, b""), "health"),
    # A catch-all reverse proxy that serves arbitrary paths.
    (("GET", ge.UNKNOWN_PATH), (200, b"anything"), "no_catch_all"),
])
def test_anything_other_than_the_authenticated_gateway_fails(key, outcome, failing):
    table = dict(GOOD)
    table[key] = outcome
    result = ge.verify(fake_probe(table), "/v1/triage")
    assert result["status"] == "FAIL"
    assert result["checks"][failing].startswith("FAIL")


def test_tls_identity_failure_fails_and_skips_http_checks():
    table = {k: ssl.SSLCertVerificationError("hostname mismatch") for k in GOOD}
    result = ge.verify(fake_probe(table), "/v1/triage")
    assert result["status"] == "FAIL"
    assert result["checks"]["tls_identity"].startswith("FAIL tls")
    assert result["checks"]["health"] == "NOT_RUN"


def test_transport_failure_fails():
    table = dict(GOOD)
    table[("POST", "/v1/triage")] = ConnectionResetError()
    result = ge.verify(fake_probe(table), "/v1/triage")
    assert result["status"] == "FAIL" and "transport" in result["checks"]["auth_required"]


def test_missing_gateway_url_fails_closed_and_never_probes(capsys):
    called = []
    rc = ge.main(["100.64.0.1"], env={}, probe_factory=lambda *a: called.append(a))
    out = json.loads(capsys.readouterr().out)
    assert rc == 1 and out["status"] == "FAIL" and called == []


def test_output_never_contains_the_gateway_hostname(capsys):
    rc = ge.main(["100.64.0.1"], env={"GATEWAY_URL": URL},
                 probe_factory=lambda ip, port, host: fake_probe(GOOD))
    out = capsys.readouterr().out
    assert rc == 0 and HOST not in out and "tail0000" not in out


# ------------------------------------------------------------------ real TLS
def _make_ca_and_leaf(tmp_path, dns_name):
    x509 = pytest.importorskip("cryptography.x509")
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    now = datetime.datetime.now(datetime.timezone.utc)

    def name(cn):
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])

    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca = (x509.CertificateBuilder().subject_name(name("test-ca")).issuer_name(name("test-ca"))
          .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now - datetime.timedelta(minutes=5))
          .not_valid_after(now + datetime.timedelta(hours=1))
          .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
                                       key_encipherment=False, data_encipherment=False,
                                       key_agreement=False, key_cert_sign=True, crl_sign=True,
                                       encipher_only=False, decipher_only=False), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    leaf = (x509.CertificateBuilder().subject_name(name(dns_name)).issuer_name(ca.subject)
            .public_key(leaf_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(dns_name)]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    ca_pem = tmp_path / "ca.pem"
    ca_pem.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    cert_pem = tmp_path / "leaf.pem"
    cert_pem.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    key_pem = tmp_path / "leaf.key"
    key_pem.write_bytes(leaf_key.private_bytes(serialization.Encoding.PEM,
                                               serialization.PrivateFormat.PKCS8,
                                               serialization.NoEncryption()))
    return ca_pem, cert_pem, key_pem


class _Gateway(http.server.BaseHTTPRequestHandler):
    require_auth = True

    def log_message(self, *a):
        pass

    def _send(self, code, payload):
        raw = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"status": "ok", "service": "ollama-gateway", "version": "1.3.3"})
        return self._send(404, {"error": "not_found"})

    def do_POST(self):
        if self.path != "/v1/triage":
            return self._send(404, {"error": "not_found"})
        if self.require_auth and self.headers.get("Authorization") != "Bearer test-token":
            return self._send(401, {"error": "unauthorized"})
        return self._send(200, {"ok": True})


@pytest.fixture
def tls_gateway(tmp_path):
    servers = []

    def start(cert_name, require_auth=True):
        ca_pem, cert_pem, key_pem = _make_ca_and_leaf(tmp_path, cert_name)
        handler = type("H", (_Gateway,), {"require_auth": require_auth})
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        sctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        sctx.load_cert_chain(cert_pem, key_pem)
        srv.socket = sctx.wrap_socket(srv.socket, server_side=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        cctx = ssl.create_default_context(cafile=str(ca_pem))
        return srv.server_address[1], cctx

    yield start
    for srv in servers:
        srv.shutdown()


def test_real_tls_gateway_with_matching_certificate_passes(tls_gateway):
    port, ctx = tls_gateway(HOST)
    result = ge.verify(ge.live_probe("127.0.0.1", port, HOST, ctx), "/v1/triage")
    assert result["status"] == "PASS", result


def test_real_tls_certificate_for_another_name_fails(tls_gateway):
    port, ctx = tls_gateway("someone-else.tail0000.ts.net")
    result = ge.verify(ge.live_probe("127.0.0.1", port, HOST, ctx), "/v1/triage")
    assert result["status"] == "FAIL"
    assert result["checks"]["tls_identity"].startswith("FAIL tls")


def test_real_tls_untrusted_certificate_fails(tls_gateway):
    port, _ = tls_gateway(HOST)
    result = ge.verify(ge.live_probe("127.0.0.1", port, HOST, ssl.create_default_context()), "/v1/triage")
    assert result["status"] == "FAIL" and result["checks"]["tls_identity"].startswith("FAIL tls")


def test_real_tls_unauthenticated_gateway_fails(tls_gateway):
    port, ctx = tls_gateway(HOST, require_auth=False)
    result = ge.verify(ge.live_probe("127.0.0.1", port, HOST, ctx), "/v1/triage")
    assert result["status"] == "FAIL" and result["checks"]["auth_required"].startswith("FAIL")


def test_probe_ignores_proxy_environment(tls_gateway, monkeypatch):
    # The edge must be tested directly over the tailnet, never through Squid.
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:9")
    port, ctx = tls_gateway(HOST)
    result = ge.verify(ge.live_probe("127.0.0.1", port, HOST, ctx), "/v1/triage")
    assert result["status"] == "PASS"

