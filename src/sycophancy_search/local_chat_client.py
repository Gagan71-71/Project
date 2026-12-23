"""Free, local chat model for the Manuscript assistant: Ollama on this machine only.

Loopback only, no proxy, no redirects, no API key, so manuscript text and saved
papers do not leave the computer. ``SYCO_LOCAL_LLM_URL`` and
``SYCO_LOCAL_LLM_MODEL`` override the defaults.
"""
from __future__ import annotations

import json
import os
from typing import Any, Mapping

from .claim_verification import VerifierOutputError, VerifierUnavailable
from .local_claim_verifier import LocalOllamaVerifier

DEFAULT_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5:7b-instruct"


class LocalChatClient:
    def __init__(self, url: str = DEFAULT_URL, model: str = DEFAULT_MODEL, *, timeout: float = 180.0):
        # The repository's approved loopback transport: it refuses other hosts, proxies and redirects.
        self._local = LocalOllamaVerifier(url, model, timeout=timeout)
        self.model, self.timeout = model, timeout

    def available(self) -> bool:
        """True when Ollama answers and has the model."""
        try:
            tags = self._local._request("/api/tags", None, 2.0)
            names = {m.get("name") for m in tags.get("models", [])}
        except (VerifierUnavailable, VerifierOutputError, AttributeError):
            return False
        return bool(names & {self.model, self.model + ":latest"})

    def complete_json(self, system: str, payload: dict[str, Any]) -> dict[str, Any]:
        # num_ctx: Ollama's small default would silently cut the evidence off the prompt.
        reply = self._local._request("/api/chat", {
            "model": self.model, "stream": False, "format": "json",
            "options": {"temperature": 0, "num_ctx": 8192},
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": json.dumps(payload, ensure_ascii=False, default=str)}],
        }, self.timeout)
        result = json.loads(reply["message"]["content"])
        if not isinstance(result, dict):
            raise ValueError("Expected a JSON object from the local model.")
        return result

    def chat(self, messages: list[dict[str, str]]) -> str:
        """Plain conversational reply (no JSON format)."""
        reply = self._local._request("/api/chat", {
            "model": self.model, "stream": False,
            "options": {"temperature": 0.2, "num_ctx": 8192},
            "messages": messages,
        }, self.timeout)
        text = str(reply["message"]["content"]).strip()
        if not text:
            raise ValueError("The local model returned an empty reply.")
        return text


def from_env(environ: Mapping[str, str] | None = None) -> LocalChatClient:
    env = os.environ if environ is None else environ
    return LocalChatClient((env.get("SYCO_LOCAL_LLM_URL") or "").strip() or DEFAULT_URL,
                           (env.get("SYCO_LOCAL_LLM_MODEL") or "").strip() or DEFAULT_MODEL)
