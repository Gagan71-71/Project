"""Fixtures for provider reliability tests: a scripted transport, never the network."""
from __future__ import annotations

import socket

import pytest

from sycophancy_search import providers

from provider_fakes import ScriptedSession


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("A provider test tried to open a real socket")
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)


@pytest.fixture
def transport(monkeypatch, no_network):
    """Scripted transport: ``transport.script`` is a list of responses/exceptions in order."""
    state = type("Transport", (), {})()
    state.script, state.calls, state.sleeps, state.cache_puts = [], [], [], []
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example:3128")
    monkeypatch.delenv("SEMANTIC_SCHOLAR_API_KEY", raising=False)
    monkeypatch.setattr(providers, "validate_public_host", lambda *a, **k: None)
    monkeypatch.setattr(providers, "_cache_get", lambda *a, **k: None)
    monkeypatch.setattr(providers, "_cache_put", lambda key, payload, **k: state.cache_puts.append(payload))
    monkeypatch.setattr(providers.time, "sleep", state.sleeps.append)
    monkeypatch.setattr(providers.requests, "Session", lambda: ScriptedSession(state.script, state.calls))
    providers._REQUEST_EVENTS.clear()
    return state
