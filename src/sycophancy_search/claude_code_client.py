"""Claude Code (subscription) adapter for the causal extraction ``complete_json`` interface.

Why this exists: a Claude subscription token (``CLAUDE_CODE_OAUTH_TOKEN``) works through the
Claude Code program, not as an API key for ``OpenAICompatibleClient``. This adapter runs
``claude -p`` (headless, one turn, no tools) and returns its JSON answer.

Safety properties:
- Claude Code's own network traffic is forced through the managed egress proxy
  (``SYCO_PUBLIC_EGRESS_PROXY``) via HTTPS_PROXY/HTTP_PROXY with NO_PROXY cleared, so it adds no
  path around Squid. Squid must allow ``api.anthropic.com``.
- The child gets a minimal environment: no ``ANTHROPIC_API_KEY`` (so usage stays on the
  subscription), telemetry, error reporting and auto-update off, run from an empty temporary
  directory so no project instructions or files are loaded, every tool disallowed, one turn.
- The token is passed only through the child's environment and never logged or returned.
- Usage is counted per call. A call budget stops spending before it is exceeded, and once
  Claude Code reports a usage or rate limit, no further call is made in this process
  (:class:`UsageLimitReached`). An optional on-disk response cache lets the next run resume
  where this one stopped without paying for the same request twice.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .secure_egress import configured_public_egress_proxy

TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"
DISALLOWED_TOOLS = ("Bash,Edit,MultiEdit,Write,Read,Glob,Grep,LS,WebFetch,WebSearch,NotebookEdit,"
                    "NotebookRead,Task,TodoWrite")
_LIMIT_RX = re.compile(r"usage limit|rate limit|limit reached|limit will reset|out of (?:extra )?usage|"
                       r"\b429\b|overloaded", re.IGNORECASE)
_AUTH_RX = re.compile(r"invalid api key|authentication|unauthori[sz]ed|oauth token|please run /login|"
                      r"not logged in|\b401\b", re.IGNORECASE)


class ClaudeCodeError(RuntimeError):
    """Claude Code failed or returned something that is not a JSON object."""


class UsageLimitReached(ClaudeCodeError):
    """The subscription reported a usage/rate limit, or the run's call budget is spent."""


class ClaudeCodeAuthError(ClaudeCodeError):
    """Claude Code refused the credentials."""


def claude_code_status(environ: dict | None = None) -> dict[str, Any]:
    """Presence-only status: never returns the token."""
    env = os.environ if environ is None else environ
    binary = shutil.which("claude", path=env.get("PATH"))
    return {"backend": "claude-code", "binary_found": bool(binary),
            "token_present": bool(str(env.get(TOKEN_ENV, "")).strip()),
            "usable": bool(binary) and bool(str(env.get(TOKEN_ENV, "")).strip())}


def _json_object(text: str) -> dict[str, Any]:
    value = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", value, re.DOTALL)
    if fence:
        value = fence.group(1)
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        start, end = value.find("{"), value.rfind("}")
        if start < 0 or end <= start:
            raise ClaudeCodeError("Claude Code answer was not a JSON object") from None
        try:
            parsed = json.loads(value[start:end + 1])
        except json.JSONDecodeError:
            raise ClaudeCodeError("Claude Code answer was not a JSON object") from None
    if not isinstance(parsed, dict):
        raise ClaudeCodeError("Claude Code answer was not a JSON object")
    return parsed


class ClaudeCodeClient:
    def __init__(self, *, model: str | None = None, timeout: int = 180, max_calls: int = 60,
                 cache_path: str | Path | None = None, binary: str | None = None,
                 environ: dict | None = None):
        env = dict(os.environ if environ is None else environ)
        self.binary = binary or shutil.which("claude", path=env.get("PATH"))
        if not self.binary:
            raise ClaudeCodeError("Claude Code ('claude') is not installed or not on PATH.")
        token = str(env.get(TOKEN_ENV, "")).strip()
        if not token:
            raise ClaudeCodeError(f"{TOKEN_ENV} is not set.")
        proxy = configured_public_egress_proxy() if environ is None else _proxy_from(env)
        self.model = (model or env.get("RESEARCH_CLAUDE_MODEL") or "").strip() or None
        self.timeout = int(timeout)
        self.max_calls = max(0, int(max_calls))
        self.calls = 0
        self.cache_hits = 0
        self.usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
                      "cache_creation_input_tokens": 0}
        self.limit_reached: str | None = None
        self.cache_path = Path(cache_path) if cache_path else None
        self._cache: dict[str, dict] = {}
        if self.cache_path and self.cache_path.is_file():
            for line in self.cache_path.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                    self._cache[row["key"]] = row["response"]
                except (ValueError, KeyError, TypeError):
                    continue
        self._env = {
            "PATH": env.get("PATH", "/usr/bin:/bin"), "HOME": env.get("HOME", ""),
            TOKEN_ENV: token,
            "HTTPS_PROXY": proxy, "HTTP_PROXY": proxy, "https_proxy": proxy, "http_proxy": proxy,
            "NO_PROXY": "", "no_proxy": "",
            "DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1", "DISABLE_AUTOUPDATER": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        }
        for key in ("LANG", "LC_ALL", "TMPDIR", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS"):
            if env.get(key):
                self._env[key] = env[key]

    def usage_summary(self) -> dict[str, Any]:
        return {"backend": "claude-code", "model_calls": self.calls, "cache_hits": self.cache_hits,
                "call_budget": self.max_calls, "budget_used_pct": round(100 * self.calls / self.max_calls, 1)
                if self.max_calls else None, **self.usage, "limit_reached": self.limit_reached}

    def _key(self, system: str, payload: dict) -> str:
        blob = json.dumps({"model": self.model, "system": system, "payload": payload}, sort_keys=True,
                          ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def _remember(self, key: str, response: dict) -> None:
        self._cache[key] = response
        if self.cache_path:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            with self.cache_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"key": key, "response": response}, ensure_ascii=False) + "\n")

    def _command(self, system_flag: str, system: str) -> list[str]:
        cmd = [self.binary, "-p", "--output-format", "json", "--max-turns", "1",
               "--disallowedTools", DISALLOWED_TOOLS, system_flag, system]
        if self.model:
            cmd += ["--model", self.model]
        return cmd

    def complete_json(self, system: str, payload: dict[str, Any]) -> dict[str, Any]:
        key = self._key(system, payload)
        if key in self._cache:
            self.cache_hits += 1
            return dict(self._cache[key])
        if self.limit_reached:
            raise UsageLimitReached(self.limit_reached)
        if self.calls >= self.max_calls:
            self.limit_reached = f"call budget of {self.max_calls} reached"
            raise UsageLimitReached(self.limit_reached)
        prompt = ("Return only one JSON object, with no prose and no code fence.\n\nINPUT JSON:\n"
                  + json.dumps(payload, ensure_ascii=False))
        system_text = system + "\n\nAnswer with a single JSON object only."
        with tempfile.TemporaryDirectory(prefix="claude-extract-") as workdir:
            proc = None
            for flag in ("--system-prompt", "--append-system-prompt"):
                self.calls += 1
                try:
                    proc = subprocess.run(self._command(flag, system_text), input=prompt, capture_output=True,
                                          text=True, timeout=self.timeout, cwd=workdir, env=self._env, check=False)
                except subprocess.TimeoutExpired:
                    raise ClaudeCodeError(f"Claude Code timed out after {self.timeout}s") from None
                err = (proc.stderr or "")[-2000:]
                if proc.returncode != 0 and re.search(r"unknown option|unexpected argument", err, re.IGNORECASE) \
                        and flag == "--system-prompt":
                    continue
                break
        out, err = proc.stdout or "", (proc.stderr or "")[-2000:]
        try:
            envelope = json.loads(out) if out.strip() else {}
        except json.JSONDecodeError:
            envelope = {}
        if isinstance(envelope, list):  # some versions stream a list of events
            envelope = next((e for e in reversed(envelope) if isinstance(e, dict) and e.get("type") == "result"), {})
        text = str(envelope.get("result") or "") if isinstance(envelope, dict) else ""
        usage = envelope.get("usage") if isinstance(envelope, dict) else None
        if isinstance(usage, dict):
            for k in self.usage:
                if isinstance(usage.get(k), int):
                    self.usage[k] += usage[k]
        failed = proc.returncode != 0 or (isinstance(envelope, dict) and envelope.get("is_error"))
        diagnostic = (text if failed else "") + " " + err
        if _LIMIT_RX.search(diagnostic) and failed:
            self.limit_reached = "Claude reported a usage or rate limit"
            raise UsageLimitReached(self.limit_reached)
        if _AUTH_RX.search(diagnostic) and failed:
            raise ClaudeCodeAuthError("Claude Code rejected the subscription token")
        if failed:
            raise ClaudeCodeError(f"Claude Code failed (exit {proc.returncode})")
        result = _json_object(text)
        self._remember(key, result)
        return dict(result)


def _proxy_from(env: dict) -> str:
    from .secure_egress import validate_public_egress_proxy_value
    return validate_public_egress_proxy_value(env.get("SYCO_PUBLIC_EGRESS_PROXY", ""))
