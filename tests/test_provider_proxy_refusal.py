"""A tunnel the egress proxy refuses (403/407) is not retried."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import requests
import urllib3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search import providers  # noqa: E402


def _proxy_error(status_line: str) -> requests.exceptions.ProxyError:
    inner = urllib3.exceptions.ProxyError("Unable to connect to proxy", OSError(f"Tunnel connection failed: {status_line}"))
    return requests.exceptions.ProxyError(inner)


@pytest.fixture
def session(monkeypatch):
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example:3128")
    monkeypatch.setattr(providers, "validate_public_host", lambda *a, **k: None)
    monkeypatch.setattr(providers, "_cache_get", lambda *a, **k: None)
    monkeypatch.setattr(providers, "_cache_put", lambda *a, **k: None)
    sleeps: list[float] = []
    monkeypatch.setattr(providers.time, "sleep", sleeps.append)
    with patch("sycophancy_search.providers.requests.Session") as factory:
        yield factory.return_value, sleeps


@pytest.mark.parametrize("status", ["403 Forbidden", "407 Proxy Authentication Required"])
def test_refused_tunnel_fails_once_without_backoff(session, status):
    sess, sleeps = session
    sess.get.side_effect = _proxy_error(status)
    providers._REQUEST_EVENTS.clear()
    with pytest.raises(providers.ProviderRequestError):
        providers._request("https://export.arxiv.org/api/query", params={"search_query": "x"}, cache=False, expect="text")
    assert sess.get.call_count == 1
    assert sleeps == []
    assert providers._REQUEST_EVENTS[-1]["error"] == "ProxyTunnelRefused"
    assert providers._REQUEST_EVENTS[-1]["attempts"] == 1


def test_proxy_unreachable_is_still_retried(session):
    sess, sleeps = session
    sess.get.side_effect = requests.exceptions.ProxyError(
        urllib3.exceptions.ProxyError("Unable to connect to proxy", ConnectionRefusedError(61, "Connection refused")))
    with pytest.raises(providers.ProviderRequestError):
        providers._request("https://api.openalex.org/works", cache=False)
    assert sess.get.call_count == 4
    assert len(sleeps) == 3


def test_timeouts_are_still_retried(session):
    sess, _ = session
    sess.get.side_effect = requests.Timeout("read timed out")
    with pytest.raises(providers.ProviderRequestError):
        providers._request("https://api.openalex.org/works", cache=False)
    assert sess.get.call_count == 4


def test_refusal_detection_only_matches_proxy_errors():
    assert providers._proxy_refused_tunnel(_proxy_error("403 Forbidden"))
    assert not providers._proxy_refused_tunnel(_proxy_error("502 Bad Gateway"))
    assert not providers._proxy_refused_tunnel(requests.ConnectionError("Tunnel connection failed: 403 Forbidden"))
