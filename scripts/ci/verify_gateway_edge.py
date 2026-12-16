#!/usr/bin/env python3
"""Attribute an open TCP 443 on the Mac to the authenticated Ollama gateway edge.

Why this exists
---------------
The least-privilege check in ``verify_tailscale_egress.sh`` expects the tag:ci
runner to reach only Squid (3128) on the Mac. Since 2026-12-15 the Mac also
publishes the Ollama gateway on the tailnet through Tailscale Serve
(``tailscale serve --https=443 http://127.0.0.1:8766``, configured by
``project-mac-runner-bootstrap.yml``), and ``ollama-gateway-live-acceptance.yml``
needs tag:ci to reach it. So TCP 443 is open to tag:ci by design.

An open 443 is accepted only when the service behind it proves to be exactly
that gateway edge. Anything else on 443 (a different service, a plain HTTP
listener, a gateway that answers without authentication, a catch-all proxy)
fails the gate. This is a narrow, verified exception, not an allowance for the
port.

Checks, each on a fresh TLS connection made directly to ``<mac-ip>:443``
(never through any proxy) with SNI set to the gateway's MagicDNS name:

1. ``tls_identity``  the certificate chains to a public CA and is valid for the
   configured ``*.ts.net`` gateway host (Tailscale Serve issues these).
2. ``health``        ``GET /health`` returns 200 with ``service: ollama-gateway``.
3. ``auth_required`` ``POST <triage path>`` without a bearer token returns 401.
4. ``no_catch_all``  ``GET`` of an unknown path returns 404.

Usage:  verify_gateway_edge.py <mac-ip> [port]
Env:    GATEWAY_URL   repository variable OLLAMA_GATEWAY_URL
                      (https://<host>.ts.net/v1/triage)

Prints one JSON object. Never prints the gateway hostname, because this
repository's Actions logs are public. Exit 0 only when every check passes.
"""
from __future__ import annotations

import http.client
import json
import os
import socket
import ssl
import sys
import urllib.parse
from typing import Callable, Dict, Optional, Tuple

EXPECTED_SERVICE = "ollama-gateway"
UNKNOWN_PATH = "/__least_privilege_probe_unknown_path"
TIMEOUT_S = 10.0

# probe(method, path, body) -> (status, body_bytes); raises ssl.SSLError on a
# TLS identity failure and OSError on a transport failure.
Probe = Callable[[str, str, Optional[bytes]], Tuple[int, bytes]]


class GatewayUrlError(ValueError):
    pass


def parse_gateway_url(url: str) -> Tuple[str, str]:
    """Return (host, triage_path) or raise GatewayUrlError. Never echoes the URL."""
    if not url:
        raise GatewayUrlError("GATEWAY_URL is not configured")
    parts = urllib.parse.urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if parts.scheme != "https":
        raise GatewayUrlError("gateway URL is not https")
    if parts.username or parts.password:
        raise GatewayUrlError("gateway URL carries userinfo")
    if parts.port not in (None, 443):
        raise GatewayUrlError("gateway URL is not on port 443")
    if not host.endswith(".ts.net") or host.count(".") < 2:
        raise GatewayUrlError("gateway host is not a Tailscale MagicDNS name")
    path = parts.path or ""
    if path != "/v1/triage" or parts.query or parts.fragment:
        raise GatewayUrlError("gateway URL is not exactly the /v1/triage endpoint")
    return host, path


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS to a fixed IP while presenting and verifying a given hostname."""

    def __init__(self, ip: str, port: int, host: str, context: ssl.SSLContext):
        super().__init__(host, port, timeout=TIMEOUT_S, context=context)
        self._ip = ip

    def connect(self):  # noqa: D401 - http.client hook
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def live_probe(ip: str, port: int, host: str,
               context: Optional[ssl.SSLContext] = None) -> Probe:
    ctx = context or ssl.create_default_context()
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED

    def probe(method: str, path: str, body: Optional[bytes]) -> Tuple[int, bytes]:
        conn = _PinnedHTTPSConnection(ip, port, host, ctx)
        try:
            headers: Dict[str, str] = {"User-Agent": "formidable-egress-verifier"}
            if body is not None:
                headers["Content-Type"] = "application/json"
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            return resp.status, resp.read(65536)
        finally:
            conn.close()

    return probe


def verify(probe: Probe, triage_path: str) -> Dict[str, object]:
    checks: Dict[str, str] = {}

    def run(name: str, method: str, path: str, body: Optional[bytes]):
        try:
            return probe(method, path, body)
        except ssl.SSLError as exc:
            checks[name] = f"FAIL tls: {type(exc).__name__}"
        except (OSError, http.client.HTTPException) as exc:
            checks[name] = f"FAIL transport: {type(exc).__name__}"
        return None

    got = run("tls_identity", "GET", "/health", None)
    if got is not None:
        checks["tls_identity"] = "PASS"
        status, body = got
        service = None
        try:
            service = json.loads(body.decode("utf-8")).get("service")
        except (ValueError, UnicodeDecodeError, AttributeError):
            service = None
        if status == 200 and service == EXPECTED_SERVICE:
            checks["health"] = "PASS"
        else:
            checks["health"] = f"FAIL http={status} service_match={service == EXPECTED_SERVICE}"

        got = run("auth_required", "POST", triage_path, b"{}")
        if got is not None:
            checks["auth_required"] = "PASS" if got[0] == 401 else f"FAIL http={got[0]} (expected 401)"

        got = run("no_catch_all", "GET", UNKNOWN_PATH, None)
        if got is not None:
            checks["no_catch_all"] = "PASS" if got[0] == 404 else f"FAIL http={got[0]} (expected 404)"
    for name in ("health", "auth_required", "no_catch_all"):
        checks.setdefault(name, "NOT_RUN")

    ok = all(v == "PASS" for v in checks.values())
    detail = "; ".join(f"{k}={v}" for k, v in checks.items())
    return {"status": "PASS" if ok else "FAIL", "checks": checks, "detail": detail}


def main(argv=None, env=None, probe_factory=live_probe) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    env = os.environ if env is None else env
    if not argv:
        print("usage: verify_gateway_edge.py <mac-ip> [port]", file=sys.stderr)
        return 2
    ip = argv[0]
    port = int(argv[1]) if len(argv) > 1 else 443
    try:
        host, triage_path = parse_gateway_url(env.get("GATEWAY_URL", ""))
    except GatewayUrlError as exc:
        result = {"status": "FAIL", "checks": {"gateway_url": f"FAIL {exc}"},
                  "detail": f"gateway_url=FAIL {exc}: open 443 cannot be attributed"}
    else:
        result = verify(probe_factory(ip, port, host), triage_path)
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
