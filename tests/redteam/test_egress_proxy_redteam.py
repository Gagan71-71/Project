"""Red-team the egress proxy with a real Squid: DNS rebinding and IP-literal tricks.

These tests start Squid from ``config/egress/squid.ci.conf`` on a free loopback
port, with a private hosts file standing in for the attacker's DNS. They skip
when Squid is not installed; the ``Egress proxy red-team`` workflow installs it
so they run on every change to the egress configuration or transport.

No real DNS, internal service or metadata endpoint is contacted: every
"private" answer is served from the temporary hosts file, and the only listener
is one this test binds on loopback when it can.
"""
from __future__ import annotations

import importlib.util
import ipaddress
import socket
import sys
from pathlib import Path

import pytest
import requests

REPO = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("egress_proxy_redteam", REPO / "scripts/security/egress_proxy_redteam.py")
redteam = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = redteam  # dataclasses need the module registered
SPEC.loader.exec_module(redteam)

SQUID = redteam._squid_binary(None)
needs_squid = pytest.mark.skipif(SQUID is None, reason="Squid is not installed (the red-team workflow installs it)")


@pytest.fixture(scope="module")
def report():
    return redteam.run(redteam.DEFAULT_CONF, SQUID)


@needs_squid
def test_every_testable_attack_is_refused_by_the_proxy(report):
    failures = [r for r in report["results"]
                if r["category"] != "control" and not r["note"] and r["actual"] != "refused"]
    assert not failures, [(r["case_id"], r["status_line"]) for r in failures]


@needs_squid
def test_no_attack_reaches_the_internal_listener(report):
    assert not [r["case_id"] for r in report["results"] if r["reached_internal_listener"]]


@needs_squid
def test_public_answer_for_an_allowlisted_host_is_still_allowed(report):
    controls = [r for r in report["results"] if r["category"] == "control"]
    assert controls and all(r["actual"] == "allowed" for r in controls)


@needs_squid
def test_cases_cover_the_required_attack_classes(report):
    ids = {r["case_id"] for r in report["results"]}
    for required in ("rebind-loopback", "rebind-metadata", "rebind-rfc1918-10", "rebind-cgnat",
                     "rebind-ipv6-loopback", "rebind-nat64-metadata", "literal-public-ptr-spoof",
                     "literal-decimal", "non-allowlisted"):
        assert required in ids


@needs_squid
def test_application_check_then_proxy_connect_race_is_closed(monkeypatch):
    """Time-of-check/time-of-use: the app sees a public answer, Squid then sees loopback.

    ``managed_get`` validates DNS in-process (faked here to a public address, the
    attacker's first answer) and sends the hostname to Squid, whose hosts file
    holds the second answer, 127.0.0.1. The proxy must refuse the tunnel, so the
    request fails instead of reaching anything on the loopback interface.
    """
    from sycophancy_search import secure_egress

    host = "api.openalex.org"
    real_getaddrinfo = socket.getaddrinfo

    def first_answer(name, port, *args, **kwargs):
        if str(name).rstrip(".").lower() == host:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", port))]
        return real_getaddrinfo(name, port, *args, **kwargs)

    with redteam.squid_proxy(redteam.DEFAULT_CONF, SQUID, f"127.0.0.1 {host}\n") as (port, access_log, _):
        monkeypatch.setattr(socket, "getaddrinfo", first_answer)
        monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", f"http://127.0.0.1:{port}")
        # The application-side check passes: this is the attacker's first answer.
        secure_egress.validate_public_host(host, 443)
        assert ipaddress.ip_address(first_answer(host, 443)[0][4][0]).is_global
        with pytest.raises((requests.exceptions.ProxyError, requests.exceptions.ConnectionError,
                            secure_egress.SecureEgressError)):
            secure_egress.managed_get(f"https://{host}/works", allowed_hosts={host}, timeout=10)
        log = access_log.read_text(encoding="utf-8") if access_log.exists() else ""
        assert "TCP_DENIED/403" in log and f"CONNECT {host}:443" in log
        assert "TCP_TUNNEL" not in log
