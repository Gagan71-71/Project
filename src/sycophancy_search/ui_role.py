"""Who is looking at the UI: the workspace ``owner`` (default) or a ``tester``.

The role is deployment configuration (``FORMIDABLE_UI_ROLE=tester``), not a switch in the page,
so a tester cannot turn diagnostics back on from the browser. In the tester role the UI hides
engineering detail: raw provider errors and HTTP codes, model names, model or gateway
addresses (configured endpoints, loopback, private-network and ``host:port`` addresses),
configuration variable names and run timings. Public research links (DOIs, publisher pages)
are content and stay visible. Testers still see every user-facing status, so a blocked
provider is never hidden or shown as a success.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping
import functools
import ipaddress
import os
import re
import threading
from urllib.parse import urlsplit

ROLE_ENV = "FORMIDABLE_UI_ROLE"
OWNER = "owner"
TESTER = "tester"
ROLES = (OWNER, TESTER)
HIDDEN_ADDRESS = "[address hidden]"
HIDDEN_SETTING = "[setting hidden]"
HIDDEN_MODEL = "[model hidden]"
# Settings whose values are model or gateway addresses or model names.
ENDPOINT_SETTINGS = ("RESEARCH_LLM_ENDPOINT", "SYCO_LOCAL_VERIFIER_URL", "SYCO_PUBLIC_EGRESS_PROXY", "OLLAMA_HOST",
                     "SYCO_GATEWAY_URL", "SYCO_OLLAMA_GATEWAY_URL", "HTTPS_PROXY", "HTTP_PROXY")
MODEL_SETTINGS = ("RESEARCH_LLM_MODEL", "SYCO_LOCAL_VERIFIER_MODEL", "SYCO_CLAUDE_MODEL", "SYCO_OLLAMA_MODEL")
_URL = re.compile(r"\b(?:https?|wss?)://[^\s)>\]'\"]+", re.I)
_HOST_PORT = re.compile(r"\b(?:localhost|(?:\d{1,3}\.){3}\d{1,3}|[a-z0-9-]+(?:\.[a-z0-9-]+)+):\d{2,5}\b", re.I)
_BARE_IP = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_SETTING_NAME = re.compile(r"\b(?:SYCO|RESEARCH_LLM|FORMIDABLE|OPENAI|ANTHROPIC|OLLAMA|USPTO|PATENTSVIEW)_[A-Z0-9_]+\b")
_PRIVATE_SUFFIXES = (".local", ".internal", ".lan", ".home", ".ts.net", ".localhost")


_SESSION = threading.local()


def set_session_role(role: str | None) -> None:
    """Set the role for the current script run (invitation mode), or clear it with ``None``.

    Streamlit runs each session's script in its own thread, so the value never leaks between
    signed-in users. A tester principal can only make the view stricter: the deployment-wide
    ``FORMIDABLE_UI_ROLE=tester`` setting still applies to everyone.
    """
    _SESSION.role = TESTER if role == TESTER else (OWNER if role is not None else None)


def current_role(env: Mapping[str, str] | None = None) -> str:
    """``tester`` only when configured exactly; anything else (or unset) is ``owner``."""
    if env is None and getattr(_SESSION, "role", None) == TESTER:
        return TESTER
    value = str((os.environ if env is None else env).get(ROLE_ENV, "")).strip().lower()
    return TESTER if value == TESTER else OWNER


def is_tester(env: Mapping[str, str] | None = None) -> bool:
    return current_role(env) == TESTER


def _private_host(host: str) -> bool:
    host = host.strip("[]").lower()
    if host == "localhost" or host.endswith(_PRIVATE_SUFFIXES) or "." not in host and ":" not in host:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip in ipaddress.ip_network("100.64.0.0/10")


def _hide_url(match: re.Match) -> str:
    url = match.group(0)
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return HIDDEN_ADDRESS
    if port is not None or parts.username or _private_host(parts.hostname or ""):
        return HIDDEN_ADDRESS
    return url


def _hide_ip(match: re.Match) -> str:
    try:
        ipaddress.ip_address(match.group(0))
    except ValueError:
        return match.group(0)
    return HIDDEN_ADDRESS


def configured_values(env: Mapping[str, str] | None = None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """``(endpoint values, model names)`` configured for this deployment."""
    env = os.environ if env is None else env
    endpoints = tuple(env[k].strip() for k in ENDPOINT_SETTINGS if len(str(env.get(k, "")).strip()) >= 4)
    models = tuple(env[k].strip() for k in MODEL_SETTINGS if len(str(env.get(k, "")).strip()) >= 3)
    return endpoints, models


def scrub_for_tester(text: Any, *, env: Mapping[str, str] | None = None,
                     model_names: tuple[str, ...] = ()) -> str:
    """Hide gateway addresses, setting names and model names; keep public research links."""
    endpoints, models = configured_values(env)
    out = str(text if text is not None else "")
    for value in sorted(endpoints, key=len, reverse=True):
        out = out.replace(value, HIDDEN_ADDRESS)
    out = _URL.sub(_hide_url, out)
    out = _HOST_PORT.sub(HIDDEN_ADDRESS, out)
    out = _BARE_IP.sub(_hide_ip, out)
    out = _SETTING_NAME.sub(HIDDEN_SETTING, out)
    for name in sorted(set(models) | {m for m in model_names if m and len(m) >= 3}, key=len, reverse=True):
        out = re.sub(re.escape(name), HIDDEN_MODEL, out, flags=re.I)
    return out


def model_status_text(configured: bool, *, role: str) -> str:
    """One line about the AI model connection that is safe for the role."""
    if role == TESTER:
        return "AI model features: available." if configured else "AI model features: not available in this build."
    return "Model status: Configured" if configured else "Model status: Not configured"


_FILTERED = ("error", "warning", "info", "caption", "success", "toast")


def install_tester_filters(st_module: Any) -> None:
    """Wrap the message functions of ``st_module`` so that, while the role is tester, their text is scrubbed.

    The check runs at call time, so the wrappers do nothing for an owner and can safely stay
    installed. ``st.exception`` shows a generic message instead of a traceback for testers.
    """
    for name in _FILTERED:
        original = getattr(st_module, name, None)
        if original is None or getattr(original, "_tester_filtered", False):
            continue
        setattr(st_module, name, _wrap(original))
    original_exception = getattr(st_module, "exception", None)
    if original_exception is not None and not getattr(original_exception, "_tester_filtered", False):
        @functools.wraps(original_exception)
        def exception(exc, *args, **kwargs):
            if is_tester():
                return st_module.error("Something went wrong in this step. The details are available to the "
                                       "workspace owner.")
            return original_exception(exc, *args, **kwargs)
        exception._tester_filtered = True  # type: ignore[attr-defined]
        st_module.exception = exception


def _wrap(original: Callable) -> Callable:
    @functools.wraps(original)
    def wrapped(body: Any = "", *args, **kwargs):
        if is_tester() and isinstance(body, str):
            body = scrub_for_tester(body)
        return original(body, *args, **kwargs)
    wrapped._tester_filtered = True  # type: ignore[attr-defined]
    return wrapped
