import socket

import pytest

import sycophancy_search.link_validation as link_validation
import sycophancy_search.secure_egress as secure_egress


@pytest.mark.parametrize("url", [
    "https://@publisher.example/article",
    "https://publisher.example%2e.attacker.test/article",
    "https://publisher.example\\attacker.test/article",
    "https://publisher.example\n.attacker.test/article",
    "https://publisher.example\t.attacker.test/article",
])
def test_public_link_parser_rejects_ambiguous_authorities_before_dns(monkeypatch, url):
    dns_calls = []
    monkeypatch.setattr(
        secure_egress,
        "validate_public_host",
        lambda host, port: dns_calls.append((host, port)),
    )

    assert link_validation._public_https_url(url) is None
    assert dns_calls == []


def test_public_link_parser_uses_shared_idna_dns_normalization(monkeypatch):
    resolved = []

    def fake_getaddrinfo(host, port, **kwargs):
        resolved.append((host, port))
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
        ]

    monkeypatch.setattr(secure_egress.socket, "getaddrinfo", fake_getaddrinfo)

    assert link_validation._public_https_url("https://exämple.org/paper") is not None
    assert resolved == [("xn--exmple-cua.org", 443)]


def test_public_link_parser_rejects_mixed_public_and_private_dns(monkeypatch):
    public = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
    private = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))
    monkeypatch.setattr(
        secure_egress.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [public, private],
    )

    assert link_validation._public_https_url("https://publisher.example/paper") is None


def test_request_status_stops_before_requesting_ambiguous_redirect(monkeypatch):
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://proxy.example:8080")
    monkeypatch.setattr(secure_egress, "validate_public_host", lambda host, port: None)

    class RedirectResponse:
        status_code = 302
        is_redirect = True
        headers = {"Location": "https://@attacker.example/collect"}

        def close(self):
            pass

    class Session:
        def __init__(self):
            self.requested = []

        def head(self, url, **kwargs):
            self.requested.append(url)
            return RedirectResponse()

        def get(self, url, **kwargs):
            raise AssertionError("fallback GET must not run for this redirect")

    session = Session()
    monkeypatch.setattr(link_validation, "EGRESS_SESSION", session)

    result = link_validation.request_status(
        "https://publisher.example/paper", timeout=1, retries=0
    )

    assert result["status"] == "blocked_unsafe_redirect"
    assert session.requested == ["https://publisher.example/paper"]
