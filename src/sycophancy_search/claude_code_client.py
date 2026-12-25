"""Claude Code (subscription) adapter for the causal extraction ``complete_json`` interface.

Why this exists: a Claude subscription token (``CLAUDE_CODE_OAUTH_TOKEN``) works through the
Claude Code program, not as an API key for ``OpenAICompatibleClient``. This adapter runs
``claude -p`` (headless, one turn, no tools) and returns its JSON answer.

Safety properties:
- Claude Code's own network traffic is forced through the managed egress proxy
  (``PUBLIC_EGRESS_PROXY``) via HTTPS_PROXY/HTTP_PROXY with NO_PROXY cleared, so it adds no
  path around Squid. Squid must allow ``api.anthropic.com``.
- The child gets a minimal environment: no ``ANTHROPIC_API_KEY`` (so usage stays on the
  subscription), telemetry, error reporting and auto-update off, run from an empty temporary
  directory so no project instructions or files are loaded, every tool disallowed, one turn.
- Credentials: ``CLAUDE_CODE_OAUTH_TOKEN`` when set (passed only through the child's environment,
  never logged or returned); otherwise the Claude Code login already saved on this computer
  (``claude auth status`` must report a subscription login, not an API key).
- Usage is counted per call. A call budget stops spending before it is exceeded, and once
  Claude Code reports a usage or rate limit, no further call is made in this process
  (:class:`UsageLimitReached`). An optional on-disk response cache lets the next run resume
  where this one stopped without paying for the same request twice.
"""
from __future__ import annotations

import base64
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
                       r"hit your (?:\w+ )?limit|limit\W+resets?|session limit|weekly limit|"
                       r"\b429\b|overloaded", re.IGNORECASE)
_AUTH_RX = re.compile(r"invalid api key|authentication|unauthori[sz]ed|oauth token|please run /login|"
                      r"not logged in|\b401\b", re.IGNORECASE)
# The proxy refused the request, so the credentials were never judged. Checked before _AUTH_RX,
# which would otherwise match "407 Proxy Authentication Required".
_PROXY_RX = re.compile(r"\b407\b|proxy[ -]authentication|CONNECT tunnel failed|"
                       r"tunnel(?:ing)? (?:socket|connection)", re.IGNORECASE)


class ClaudeCodeError(RuntimeError):
    """Claude Code failed or returned something that is not a JSON object."""


class UsageLimitReached(ClaudeCodeError):
    """The subscription reported a usage/rate limit, or the run's call budget is spent."""


class ClaudeCodeAuthError(ClaudeCodeError):
    """Claude Code refused the credentials."""


class ClaudeCodeProxyError(ClaudeCodeError):
    """The egress proxy refused the request before the credentials were checked."""


_PASS_THROUGH = ("USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "TMPDIR", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS")
_NAME_HINT_RX = re.compile(r"^(?=.*(?:CLAUDE|ANTHROPIC))(?=.*(?:TOKEN|KEY|OAUTH|AUTH)).*", re.IGNORECASE)


def _base_env(env: dict) -> dict[str, str]:
    base = {"PATH": env.get("PATH", "/usr/bin:/bin"), "HOME": env.get("HOME", ""),
            "DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1", "DISABLE_AUTOUPDATER": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
    for key in _PASS_THROUGH:
        if env.get(key):
            base[key] = env[key]
    return base


def saved_login(binary: str, environ: dict | None = None, timeout: int = 20) -> dict[str, Any]:
    """Ask ``claude auth status`` whether this computer has a saved login.

    Keeps only ``loggedIn`` and ``authMethod``; account names and e-mail are dropped. Makes no model
    call. Older Claude Code versions without ``auth status`` report ``supported: False``.
    """
    env = dict(os.environ if environ is None else environ)
    try:
        proc = subprocess.run([binary, "auth", "status", "--json"], capture_output=True, text=True,
                              timeout=timeout, env=_base_env(env), check=False, stdin=subprocess.DEVNULL)
        data = json.loads(proc.stdout or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"supported": False, "logged_in": False, "auth_method": None, "subscription": False}
    if not isinstance(data, dict) or "loggedIn" not in data:
        return {"supported": False, "logged_in": False, "auth_method": None, "subscription": False}
    method = str(data.get("authMethod") or "none")
    logged_in = bool(data.get("loggedIn"))
    api_key = bool(re.search(r"api[_ ]?key|apikey|console", method, re.IGNORECASE))
    return {"supported": True, "logged_in": logged_in, "auth_method": method,
            "subscription": logged_in and not api_key}


def claude_code_status(environ: dict | None = None, *, check_login: bool = True) -> dict[str, Any]:
    """Presence-only status: never returns the token or account details.

    ``similar_variable_names`` lists the NAMES (never values) of environment variables that mention
    Claude or Anthropic and a token or key, so a token saved under another name can be spotted.
    """
    env = os.environ if environ is None else environ
    binary = shutil.which("claude", path=env.get("PATH"))
    token = bool(str(env.get(TOKEN_ENV, "")).strip())
    login = saved_login(binary, env) if binary and not token and check_login else None
    source = "token" if token else ("claude-login" if login and login["subscription"] else None)
    return {"backend": "claude-code", "binary_found": bool(binary), "token_present": token,
            "saved_login": login, "credential_source": source,
            "similar_variable_names": sorted(k for k in env if _NAME_HINT_RX.search(k) and k != TOKEN_ENV),
            "usable": bool(binary) and source is not None}


def describe_status(cc: dict[str, Any]) -> str:
    """One plain line for people; names only, no values."""
    if cc["usable"]:
        if cc["credential_source"] == "token":
            return "ready (CLAUDE_CODE_OAUTH_TOKEN)"
        return f"ready (saved Claude Code login, method={(cc.get('saved_login') or {}).get('auth_method')})"
    if not cc["binary_found"]:
        return "'claude' is not installed or not on PATH"
    parts = ["CLAUDE_CODE_OAUTH_TOKEN not set"]
    login = cc.get("saved_login")
    if login is None or not login.get("supported"):
        parts.append("could not read a saved Claude Code login (older Claude Code?)")
    elif not login["logged_in"]:
        parts.append("Claude Code is not logged in on this computer")
    else:
        parts.append(f"Claude Code is logged in with method={login['auth_method']}, which is not a subscription login")
    if cc.get("similar_variable_names"):
        parts.append("similar variable names found: " + ", ".join(cc["similar_variable_names"]))
    return "; ".join(parts)


_SECRET_RXES = (
    re.compile(r"sk-ant-[A-Za-z0-9_\-]+"),
    re.compile(r"(?i)bearer\s+\S+"),
    re.compile(r"(?i)(https?://)[^/\s@]+@"),
    re.compile(r"[A-Za-z0-9_\-]{32,}"),
)


def redact(text: str, limit: int = 400) -> str:
    """Short, secret-free excerpt of an error message for the report."""
    value = " ".join(str(text or "").split())
    for rx in _SECRET_RXES:
        value = rx.sub(lambda m: (m.group(1) if m.groups() else "") + "[redacted]", value)
    return value[-limit:]


def _events(text: str) -> list:
    rows = []
    for line in text.splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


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
            login = saved_login(self.binary, env)
            if not login["subscription"]:
                raise ClaudeCodeError(f"{TOKEN_ENV} is not set and no saved Claude Code subscription login "
                                      "was found.")
        self.credential_source = "token" if token else "claude-login"
        self.auth_error: str | None = None
        self.last_error_detail: str | None = None
        proxy = configured_public_egress_proxy() if environ is None else _proxy_from(env)
        self.model = (model or env.get("RESEARCH_CLAUDE_MODEL") or "sonnet").strip() or "sonnet"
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
            **_base_env(env),
            "HTTPS_PROXY": proxy, "HTTP_PROXY": proxy, "https_proxy": proxy, "http_proxy": proxy,
            "NO_PROXY": "", "no_proxy": "",
        }
        if token:
            self._env[TOKEN_ENV] = token

    def usage_summary(self) -> dict[str, Any]:
        return {"backend": "claude-code", "model_calls": self.calls, "cache_hits": self.cache_hits,
                "call_budget": self.max_calls, "budget_used_pct": round(100 * self.calls / self.max_calls, 1)
                if self.max_calls else None, **self.usage, "limit_reached": self.limit_reached,
                "credential_source": self.credential_source, "auth_error": self.auth_error,
                "last_error_detail": self.last_error_detail}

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

    def _command(self, system_flag: str, system: str, streamed: bool = False) -> list[str]:
        formats = (["--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
                   if streamed else ["--output-format", "json"])
        cmd = [self.binary, "-p", *formats, "--max-turns", "1",
               "--disallowedTools", DISALLOWED_TOOLS, system_flag, system]
        if self.model:
            cmd += ["--model", self.model]
        return cmd

    def complete_json_with_images(self, system: str, payload: dict[str, Any],
                                  images: list[bytes]) -> dict[str, Any]:
        """Like :meth:`complete_json`, with PNG pictures in the same message. Still no tools."""
        return self.complete_json(system, payload, images=images)

    def complete_json(self, system: str, payload: dict[str, Any],
                      images: list[bytes] | None = None) -> dict[str, Any]:
        key = self._key(system, {**payload, "_images": [hashlib.sha256(i).hexdigest() for i in images]}
                        if images else payload)
        if key in self._cache:
            self.cache_hits += 1
            return dict(self._cache[key])
        if self.limit_reached:
            raise UsageLimitReached(self.limit_reached)
        if self.auth_error:
            raise ClaudeCodeAuthError(self.auth_error)
        if self.calls >= self.max_calls:
            self.limit_reached = f"call budget of {self.max_calls} reached"
            raise UsageLimitReached(self.limit_reached)
        prompt = ("Return only one JSON object, with no prose and no code fence.\n\nINPUT JSON:\n"
                  + json.dumps(payload, ensure_ascii=False))
        system_text = system + "\n\nAnswer with a single JSON object only."
        if images:  # pictures can only be sent as a structured message on stdin
            content = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                     "data": base64.b64encode(i).decode("ascii")}} for i in images]
            content.append({"type": "text", "text": prompt})
            prompt = json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"
        with tempfile.TemporaryDirectory(prefix="claude-extract-") as workdir:
            proc = None
            for flag in ("--system-prompt", "--append-system-prompt"):
                self.calls += 1
                try:
                    env = dict(self._env)
                    if self.credential_source == "token":
                        # A fresh config dir means no saved login or settings on this computer can
                        # take precedence over the token (Claude Code keeps its login per config dir).
                        env["CLAUDE_CONFIG_DIR"] = os.path.join(workdir, "claude-config")
                    proc = subprocess.run(self._command(flag, system_text, bool(images)), input=prompt, capture_output=True,
                                          text=True, timeout=self.timeout, cwd=workdir, env=env, check=False)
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
            envelope = _events(out)  # stream-json: one event per line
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
        if failed:
            self.last_error_detail = redact(diagnostic)
        if _LIMIT_RX.search(diagnostic) and failed:
            self.limit_reached = "Claude reported a usage or rate limit"
            raise UsageLimitReached(self.limit_reached)
        if _PROXY_RX.search(diagnostic) and failed:
            raise ClaudeCodeProxyError("The egress proxy refused Claude Code's request; check that Squid "
                                       "allows api.anthropic.com")
        if _AUTH_RX.search(diagnostic) and failed:
            self.auth_error = ("Claude Code rejected the credentials" if self.credential_source == "token" else
                               "Claude Code's saved login did not work here (it may need a refresh that "
                               "Squid blocks); use a CLAUDE_CODE_OAUTH_TOKEN from `claude setup-token`")
            raise ClaudeCodeAuthError(self.auth_error)
        if failed:
            raise ClaudeCodeError(f"Claude Code failed (exit {proc.returncode})")
        result = _json_object(text)
        self._remember(key, result)
        return dict(result)


def _proxy_from(env: dict) -> str:
    from .secure_egress import validate_public_egress_proxy_value
    return validate_public_egress_proxy_value(env.get("PUBLIC_EGRESS_PROXY", ""))
