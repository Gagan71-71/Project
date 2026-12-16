"""Scripted provider transport fakes (no network) shared by tests/providers."""
from __future__ import annotations

import json

import requests


class ScriptedResponse:
    """Requests-like streamed response."""

    def __init__(self, body=None, status=200, headers=None, raw=None):
        self.status_code = status
        self.headers = headers or {}
        self._bytes = raw if raw is not None else (body if isinstance(body, str) else json.dumps(body)).encode()
        self._content = b""
        self.closed = False

    def iter_content(self, chunk_size):
        yield self._bytes

    @property
    def text(self):
        return (self._content or self._bytes).decode()

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} at https://api.openalex.org/works?api_key=leaky")

    def close(self):
        self.closed = True


class ScriptedSession:
    """Each Session() pops the next scripted outcome (a response or an exception)."""

    def __init__(self, script, calls):
        self.script, self.calls, self.trust_env = script, calls, True

    def get(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        if not self.script:
            raise AssertionError("Unexpected extra provider request")
        outcome = self.script.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    def close(self):
        pass
