"""Shared fakes for the security negative suite: no test here touches the network.

``no_network`` (autouse) makes any real socket connect fail loudly, so a code
path that slipped past the fakes cannot reach a live host. ``fake_dns`` replaces
``socket.getaddrinfo`` with a table, so the real public-address validation in
``secure_egress`` runs against attacker-chosen answers. ``FakeSession`` stands in
for ``requests.Session`` and records exactly what the transport would send.
"""
from __future__ import annotations

import socket

import pytest

from sec_fakes import PROXY, FakeDNS, FakeSession


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise OSError("network access is disabled in the security test suite")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def proxy_env(monkeypatch):
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", PROXY)
    for ambient in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY"):
        monkeypatch.setenv(ambient, "http://ambient-attacker.example:8888")
    return PROXY


@pytest.fixture
def fake_dns(monkeypatch):
    """``fake_dns[host] = [ips]``; unknown names raise gaierror like a failed lookup."""
    dns = FakeDNS()
    monkeypatch.setattr(socket, "getaddrinfo", dns.getaddrinfo)
    return dns


@pytest.fixture
def install_session(monkeypatch):
    """install_session(module, responses) -> FakeSession patched as module.requests.Session."""
    def install(module, responses):
        session = FakeSession(responses)
        monkeypatch.setattr(module.requests, "Session", lambda: session)
        return session
    return install
