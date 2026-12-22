"""Free, local chat model for the Manuscript assistant: Ollama on this machine only.

Loopback only, no proxy, no redirects, no API key, so manuscript text and saved
papers do not leave the computer. ``SYCO_LOCAL_LLM_URL`` and
``SYCO_LOCAL_LLM_MODEL`` override the defaults.
"""
from __future__ import annotations

import json
import os
from typing import Any, Mapping
from urllib.request import ProxyHandler, Request, build_opener

from .local_claim_verifier import _NoRedirect, validate_loopback_url

DEFAULT_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5:7b-instruct"
MAX_RESPONSE_BYTES = 2_000_000


class LocalChatClient:
    def __init__(self, url: str = DEFAULT_URL, model: str = DEFAULT_MODEL, *, timeout: float = 180.0):
        self.base_url, self.model, self.timeout = validate_loopback_url(url), model, timeout
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())

    def _request(self, path: str, body: dict[str, Any] | None, timeout: float) -> Any:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = Request(self.base_url + path, data=data, headers={"Content-Type": "application/json"})
        with self._opener.open(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("Local model response is too large.")
        return json.loads(raw.decode("utf-8"))

    def available(self) -> bool:
        """True when Ollama answers and has the model."""
        try:
            tags = self._request("/api/tags", None, 2.0)
            names = {m.get("name") for m in tags.get("models", [])}
        except (OSError, ValueError, AttributeError):
            return False
        return bool(names & {self.model, self.model + ":latest"})

    def complete_json(self, system: str, payload: dict[str, Any]) -> dict[str, Any]:
        # num_ctx: Ollama's small default would silently cut the evidence off the prompt.
        reply = self._request("/api/chat", {
            "model": self.model, "stream": False, "format": "json",
            "options": {"temperature": 0, "num_ctx": 8192},
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": json.dumps(payload, ensure_ascii=False, default=str)}],
        }, self.timeout)
        result = json.loads(reply["message"]["content"])
        if not isinstance(result, dict):
            raise ValueError("Expected a JSON object from the local model.")
        return result


def from_env(environ: Mapping[str, str] | None = None) -> LocalChatClient:
    env = os.environ if environ is None else environ
    return LocalChatClient((env.get("SYCO_LOCAL_LLM_URL") or "").strip() or DEFAULT_URL,
                           (env.get("SYCO_LOCAL_LLM_MODEL") or "").strip() or DEFAULT_MODEL)
