"""Structured, secret-free diagnostics for optional ranking models.

The semantic (bi-encoder) and reranking (cross-encoder) signals are optional:
a search must still return results when a model cannot be loaded or run. Before
this module existed the engine swallowed every exception and returned all-zero
scores, so a missing package, failed download, corrupt cache or OOM silently
removed the signal from the ranking. Callers now receive a diagnostic record
that distinguishes three states:

* ``disabled``  - switched off on purpose (flag or environment variable);
* ``failed``    - requested but unavailable (load or inference error);
* ``loaded``    - the model produced finite scores for every requested item.

``not_run`` marks a call that had nothing to score (empty candidate list).

Diagnostic messages are sanitised: file-system paths, the user's home
directory, URL credentials and token-like strings never leave this module.
"""
from __future__ import annotations

import logging
import os
import re
import threading
from typing import Any, Iterable

LOGGER = logging.getLogger("sycophancy_search.models")

SEMANTIC = "semantic_embedding"
RERANKER = "cross_encoder_reranker"

LOADED, DISABLED, FAILED, NOT_RUN, NOT_REQUESTED = (
    "loaded", "disabled", "failed", "not_run", "not_requested")

_TRUTHY = {"1", "true", "yes", "on"}
_MAX_MESSAGE = 160

_warned: set[tuple[str, str]] = set()
_warned_lock = threading.Lock()

# Order matters: credentials and URLs before generic paths.
_REDACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    # scheme://user:password@host -> scheme://<redacted>@host
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^\s/@]+@"), r"\1<redacted>@"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer <redacted>"),
    (re.compile(r"\bhf_[A-Za-z0-9]{6,}"), "<redacted-token>"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{6,}"), "<redacted-token>"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{6,}"), "<redacted-token>"),
    (re.compile(r"\bAKIA[0-9A-Z]{12,}"), "<redacted-token>"),
    (re.compile(r"(?i)\b(token|api[_-]?key|secret|password|passwd|authorization|access[_-]?key)"
                r"(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;&]+)"), r"\1\2<redacted>"),
    # Windows absolute paths and UNC shares.
    (re.compile(r"(?i)\b[a-z]:[\\/][^\s'\"<>|]*"), "<path>"),
    (re.compile(r"\\\\[^\s'\"<>|]+"), "<path>"),
    # POSIX absolute or home-relative paths (keep URLs: require no ':' before '/').
    (re.compile(r"(?<![\w:/.])~[\w.-]*(?:/[^\s'\"<>|,;)]*)?"), "<path>"),
    (re.compile(r"(?<![\w:/.\]])/(?:[^\s'\"<>|,;():/]+/)*[^\s'\"<>|,;():/]*"), "<path>"),
)


def env_flag(name: str) -> bool:
    """True when an environment variable is set to a truthy value (case/space tolerant)."""
    return str(os.getenv(name, "")).strip().lower() in _TRUTHY


def _home_strings() -> list[str]:
    homes = []
    for value in (os.path.expanduser("~"), os.getenv("HOME"), os.getenv("USERPROFILE")):
        if value and len(value) > 1 and value not in homes:
            homes.append(value)
    return sorted(homes, key=len, reverse=True)


def _safe_str(value: Any) -> str:
    """str() that cannot raise: a broken __str__ must not crash a user search."""
    try:
        return str(value if value is not None else "")
    except Exception:
        try:
            return f"<unprintable {type(value).__name__}>"
        except Exception:
            return "<unprintable>"


def sanitize_text(text: Any, max_len: int = _MAX_MESSAGE) -> str:
    """Remove secrets, home directories and file paths; collapse and bound length."""
    value = _safe_str(text)
    for home in _home_strings():
        value = value.replace(home, "<home>")
    for pattern, replacement in _REDACTIONS:
        value = pattern.sub(replacement, value)
    value = re.sub(r"<home>[^\s'\"<>|,;)]*", "<path>", value)
    value = re.sub(r"\s+", " ", value).strip()
    if len(value) > max_len:
        value = value[: max_len - 3].rstrip() + "..."
    return value


def sanitize_model_name(model_name: Any) -> str:
    """Keep hub identifiers (``org/name``) but hide local filesystem locations."""
    name = _safe_str(model_name).strip()
    if not name:
        return "<unset>"
    looks_local = (
        name.startswith(("/", "~", ".", "\\"))
        or bool(re.match(r"(?i)^[a-z]:[\\/]", name))
        or name.count("/") > 1
        or "\\" in name
        or any(home in name for home in _home_strings())
    )
    if looks_local:
        base = re.split(r"[\\/]", name.rstrip("/\\"))[-1] or "model"
        return "<local-path>/" + sanitize_text(base, 80)
    return sanitize_text(name, 120)


def failure_diagnostic(component: str, model_name: Any, exc: BaseException | None = None,
                       stage: str = "load", error_type: str | None = None,
                       message: str | None = None) -> dict[str, Any]:
    raw = message if message is not None else (_safe_str(exc) if exc is not None else "")
    return {
        "component": component,
        "model": sanitize_model_name(model_name),
        "status": FAILED,
        "stage": stage,
        "error_type": error_type or (type(exc).__name__ if exc is not None else "UnknownError"),
        "message": sanitize_text(raw),
        "signal_available": False,
    }


def status_diagnostic(component: str, model_name: Any, status: str, reason: str = "") -> dict[str, Any]:
    out = {"component": component, "model": sanitize_model_name(model_name),
           "status": status, "signal_available": status == LOADED}
    if reason:
        out["reason"] = sanitize_text(reason)
    return out


def warn_once(diagnostic: dict[str, Any]) -> bool:
    """Log a failed-model warning once per (component, model) per process."""
    key = (str(diagnostic.get("component")), str(diagnostic.get("model")))
    with _warned_lock:
        if key in _warned:
            return False
        _warned.add(key)
    LOGGER.warning(
        "%s model %s unavailable (%s during %s: %s); results are ranked without this signal.",
        diagnostic.get("component"), diagnostic.get("model"), diagnostic.get("error_type"),
        diagnostic.get("stage"), diagnostic.get("message") or "no message",
    )
    return True


def reset_warning_registry() -> None:
    """Test hook: forget which (component, model) pairs have already warned."""
    with _warned_lock:
        _warned.clear()


def summarize_component(component: str, diagnostics: Iterable[dict[str, Any]],
                        requested: bool) -> dict[str, Any]:
    """Collapse per-call diagnostics into one status for a search run.

    Any failed call makes the component ``failed`` for the run: some or all
    candidates were ranked without the signal, so the run cannot claim it.
    """
    rows = [d for d in diagnostics if d.get("component") == component]
    statuses = [d.get("status") for d in rows]
    if not requested or (DISABLED in statuses and FAILED not in statuses and LOADED not in statuses):
        status = DISABLED
    elif FAILED in statuses:
        status = FAILED
    elif LOADED in statuses:
        status = LOADED
    else:
        status = NOT_RUN
    failures, seen = [], set()
    for d in rows:
        if d.get("status") != FAILED:
            continue
        key = (d.get("model"), d.get("stage"), d.get("error_type"), d.get("message"))
        if key not in seen:
            seen.add(key)
            failures.append({k: d.get(k) for k in ("model", "stage", "error_type", "message")})
    models = list(dict.fromkeys(d.get("model") for d in rows if d.get("model")))
    reasons = list(dict.fromkeys(d.get("reason") for d in rows if d.get("reason")))
    summary = {"component": component, "status": status, "requested": bool(requested),
               "signal_available": status == LOADED, "calls": len(rows),
               "failed_calls": statuses.count(FAILED), "models": models, "failures": failures}
    if status == DISABLED:
        summary["reason"] = reasons[0] if reasons else "disabled by configuration"
    return summary
