"""Keep secrets and engineering detail out of browser and API responses.

Two layers, applied to every response body an entry point sends:

1. :func:`scrub_payload` (every role, local mode too): replaces every
   *configured secret value* (environment variables whose name is
   credential-like, plus proxy, gateway and verifier URLs) wherever it appears,
   then applies the shared pattern redactor (:mod:`secret_redaction`).
2. :func:`present_for_role`: for roles without ``view.diagnostics`` /
   ``view.model_details`` / ``view.prompts``, drops engineering keys
   (diagnostics, model names, prompts, gateway URLs, raw provider errors) and
   additionally scrubs configured model names.

:func:`find_secret_leaks` is the check used by tests and by the API's
last-line assertion: it reports which configured secret values (by variable
*name*, never value) occur in a raw response body.
"""
from __future__ import annotations

import os
import re
from typing import Any, Iterable, Mapping

from ..secret_redaction import REDACTED, is_secret_key, redact_secrets
from .roles import has_permission

MIN_SECRET_CHARS = 8

# Names whose values are sensitive even though the name is not credential-shaped.
_SENSITIVE_NAME = re.compile(r"(PROXY|GATEWAY|ENDPOINT|BASE_URL|VERIFIER_URL|_DSN$|WEBHOOK)", re.I)
# Model identifiers: shown to researcher and above, hidden from testers.
_MODEL_NAME = re.compile(r"(^|_)MODEL($|_)", re.I)
_IGNORED_ENV = frozenset({"PATH", "HOME", "PWD", "OLDPWD", "SHELL", "USER", "LOGNAME", "LANG", "TERM",
                          "HOSTNAME", "TMPDIR", "PYTHONPATH", "VIRTUAL_ENV", "_"})


def configured_secret_values(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """``{variable_name: value}`` for every configured secret-bearing variable."""
    env = os.environ if env is None else env
    out: dict[str, str] = {}
    for name, value in env.items():
        if name in _IGNORED_ENV or not isinstance(value, str):
            continue
        value = value.strip()
        if len(value) < MIN_SECRET_CHARS:
            continue
        if is_secret_key(name) or _SENSITIVE_NAME.search(name):
            out[name] = value
    return out


def configured_model_names(env: Mapping[str, str] | None = None) -> dict[str, str]:
    env = os.environ if env is None else env
    return {name: value.strip() for name, value in env.items()
            if isinstance(value, str) and _MODEL_NAME.search(name) and len(value.strip()) >= 3}


def _replace_values(text: str, values: Iterable[str]) -> str:
    for value in sorted(set(values), key=len, reverse=True):
        if value and value in text:
            text = text.replace(value, REDACTED)
    return text


def _walk(value: Any, values: list[str]) -> Any:
    if isinstance(value, dict):
        return {_replace_values(str(k), values): _walk(v, values) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_walk(v, values) for v in value]
    if isinstance(value, str):
        return _replace_values(value, values)
    return value


def scrub_payload(payload: Any, *, env: Mapping[str, str] | None = None,
                  extra_values: Iterable[str] = (), patterns: bool = True) -> Any:
    """Remove configured secret values and secret-shaped strings from a JSON-like value.

    ``patterns=False`` keeps only the exact configured-value scrub; it is used
    for the one response that must carry a credential to its owner (the
    session token returned by sign-in).
    """
    values = list(configured_secret_values(env).values()) + [v for v in extra_values if v]
    cleaned = _walk(payload, values)
    if not patterns:
        return cleaned
    try:
        return redact_secrets(cleaned, drop_secret_keys=True)
    except ValueError:  # non-finite floats: keep the exact-value scrub only
        return cleaned


# Keys removed from responses for roles without engineering visibility.
ENGINEERING_KEYS = frozenset({
    "model", "model_name", "model_id", "models", "extraction_model", "verifier_model", "llm_model",
    "provider_model", "model_diagnostics", "diagnostics", "provider_diagnostics", "capability_status",
    "prompt", "prompts", "system_prompt", "prompt_template", "raw_response", "raw_output",
    "gateway", "gateway_url", "base_url", "verifier_url", "proxy_url",
    "telemetry", "traceback", "debug", "request_log", "provider_errors",
})
# Deliberately not stripped: "endpoint" (facet provenance names the provider
# there, and clinical records use it for outcomes) and "proxy" (also a research
# term). Configured endpoint and proxy *values* are removed by the exact-value
# scrub for every role.


def _strip_keys(value: Any, keys: frozenset[str]) -> Any:
    if isinstance(value, dict):
        return {k: _strip_keys(v, keys) for k, v in value.items() if str(k).casefold() not in keys}
    if isinstance(value, list):
        return [_strip_keys(v, keys) for v in value]
    return value


def present_for_role(payload: Any, role: str | None, *, env: Mapping[str, str] | None = None) -> Any:
    """Role-aware view of a response. Always scrubs secrets; hides engineering detail
    from roles that lack the matching ``view.*`` permission."""
    extra: list[str] = []
    out = payload
    if not has_permission(role, "view.diagnostics"):
        keys = set(ENGINEERING_KEYS)
        if has_permission(role, "view.model_details"):
            keys -= {"model", "model_name", "model_id", "models", "extraction_model", "verifier_model", "llm_model"}
        out = _strip_keys(out, frozenset(keys))
        if isinstance(out, dict) and "errors" in out and isinstance(out["errors"], list):
            # Provider error strings can name hosts and gateways; testers get a count.
            out = {**out, "errors": [f"{len(out['errors'])} source(s) did not respond."] if out["errors"] else []}
        if not has_permission(role, "view.model_details"):
            extra.extend(configured_model_names(env).values())
    return scrub_payload(out, env=env, extra_values=extra)


def find_secret_leaks(raw: str | bytes, *, env: Mapping[str, str] | None = None) -> list[str]:
    """Names of configured secret variables whose value occurs in ``raw``."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    return sorted(name for name, value in configured_secret_values(env).items() if value in text)
