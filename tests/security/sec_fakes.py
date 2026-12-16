"""Fakes and constants shared by the security negative suite (imported by tests)."""
from __future__ import annotations

import json
import socket

import requests

PROXY = "http://egress-proxy.internal.example:3128"
API_KEY = "sk-proj-SECRETSECRETSECRETSECRET1234"
S2_KEY = "s2keySECRETvalue0123456789abcdef"


class FakeDNS:
    def __init__(self):
        self.answers: dict[str, list[str]] = {}
        self.lookups: list[str] = []

    def __setitem__(self, host, ips):
        self.answers[host] = list(ips)

    def getaddrinfo(self, host, port, *args, **kwargs):
        self.lookups.append(host)
        if host not in self.answers:
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        out = []
        for ip in self.answers[host]:
            if ":" in ip:
                out.append((socket.AF_INET6, socket.SOCK_STREAM, 6, "", (ip, port, 0, 0)))
            else:
                out.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)))
        return out


class FakeResponse:
    def __init__(self, status=200, body=b"{}", headers=None, chunk=64 * 1024):
        self.status_code = status
        self._body = body
        self.headers = requests.structures.CaseInsensitiveDict(headers or {})
        self.closed = False
        self.chunks_served = 0
        self._chunk = chunk
        self.url = ""

    @property
    def is_redirect(self):
        return self.status_code in (301, 302, 303, 307, 308) and "Location" in self.headers

    def iter_content(self, size=1):
        step = max(1, min(size, self._chunk))
        if callable(self._body):
            for piece in self._body():
                self.chunks_served += 1
                yield piece
            return
        for start in range(0, len(self._body), step):
            self.chunks_served += 1
            yield self._body[start:start + step]

    def close(self):
        self.closed = True

    def raise_for_status(self):
        if self.status_code >= 400:
            err = requests.HTTPError(f"{self.status_code} Client Error for url: {self.url}")
            err.response = self
            raise err

    def json(self):
        return json.loads(self._content if hasattr(self, "_content") else self._body)

    @property
    def text(self):
        return (self._content if hasattr(self, "_content") else self._body).decode()


class FakeSession:
    """Records calls; ``responses`` is a list of FakeResponse or exceptions, served in order."""

    instances: list["FakeSession"] = []

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[tuple[str, str, dict]] = []
        self.trust_env = True
        self.headers = {}
        self.closed = False

    def _serve(self, method, url, kwargs):
        self.calls.append((method, url, kwargs))
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, BaseException):
            raise item
        item.url = url
        return item

    def get(self, url, **kwargs):
        return self._serve("GET", url, kwargs)

    def post(self, url, **kwargs):
        return self._serve("POST", url, kwargs)

    def head(self, url, **kwargs):
        return self._serve("HEAD", url, kwargs)

    def close(self):
        self.closed = True


