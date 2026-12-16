"""Local runtime configuration loading and value-free egress diagnostics.

The Streamlit app and the daily monitor have always read the repository's
git-ignored ``.env`` file. The installed command-line entry points did not, so
``SYCO_PUBLIC_EGRESS_PROXY`` written to ``.env`` never reached those processes
and every provider request failed closed. Entry points now call
:func:`load_local_env` before doing any work.

Rules kept here:

* Values already present in the process environment win over ``.env``
  (``override=False``), matching the app's existing behaviour.
* Nothing in this module prints, logs or returns a configuration value. The
  diagnostics report only names, presence, emptiness and validity.
* Loading ``.env`` does not weaken secure egress: the proxy is still validated by
  :func:`secure_egress.validate_public_egress_proxy_value` and requests still
  fail closed when it is missing or malformed.
"""
from __future__ import annotations

import difflib
import os
from pathlib import Path
from typing import Any, Mapping

from .secure_egress import (
    PUBLIC_EGRESS_PROXY_ENV,
    SecureEgressError,
    validate_public_egress_proxy_value,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = REPO_ROOT / ".env"

# Names close enough to the real one that a typo is the likely explanation.
_NEAR_MISS_RATIO = 0.85


def load_local_env(env_file: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Load the repository ``.env`` into ``os.environ`` without overriding.

    Returns a small, value-free summary of what happened.
    """
    path = Path(env_file) if env_file is not None else DEFAULT_ENV_FILE
    summary: dict[str, Any] = {"env_file": str(path), "env_file_found": path.is_file(), "loaded": False,
                               "reason": ""}
    if not summary["env_file_found"]:
        summary["reason"] = "env file not found"
        return summary
    try:
        from dotenv import load_dotenv
    except ImportError:
        summary["reason"] = "python-dotenv is not installed in this Python environment"
        return summary
    load_dotenv(path, override=False)
    summary["loaded"] = True
    return summary


def _near_miss_names(names: Any) -> list[str]:
    target = PUBLIC_EGRESS_PROXY_ENV
    found = set()
    for name in names:
        name = str(name)
        if name == target:
            continue
        upper = name.upper()
        if (upper == target or upper.endswith("PUBLIC_EGRESS_PROXY")
                or difflib.SequenceMatcher(None, upper, target).ratio() >= _NEAR_MISS_RATIO):
            found.add(name)
    return sorted(found)


def _value_state(raw: str | None) -> dict[str, Any]:
    if raw is None:
        return {"present": False, "empty": None, "valid": False,
                "error": f"{PUBLIC_EGRESS_PROXY_ENV} is not set."}
    state: dict[str, Any] = {"present": True, "empty": not raw.strip(), "valid": False, "error": ""}
    try:
        validate_public_egress_proxy_value(raw)
    except SecureEgressError as exc:
        state["error"] = str(exc)
    else:
        state["valid"] = True
    return state


def _env_file_state(path: Path) -> dict[str, Any]:
    state: dict[str, Any] = {"path": str(path), "found": path.is_file()}
    if not state["found"]:
        return state
    try:
        from dotenv import dotenv_values
    except ImportError:
        state["readable"] = False
        state["error"] = "python-dotenv is not installed in this Python environment"
        return state
    values = dotenv_values(path)
    state["readable"] = True
    raw = values.get(PUBLIC_EGRESS_PROXY_ENV)
    state["defines_variable"] = PUBLIC_EGRESS_PROXY_ENV in values
    if not state["defines_variable"]:
        state["variable"] = _value_state(None)
    else:
        # dotenv returns None for a bare "NAME" line with no "="; treat it as empty.
        state["variable"] = _value_state(raw or "")
    state["near_miss_names"] = _near_miss_names(values.keys())
    state["_raw"] = raw  # internal only; removed before returning to callers
    return state


def proxy_configuration_status(environ: Mapping[str, str] | None = None,
                               env_file: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Describe how the egress proxy is configured without exposing its value."""
    env = os.environ if environ is None else environ
    path = Path(env_file) if env_file is not None else DEFAULT_ENV_FILE
    process = _value_state(env.get(PUBLIC_EGRESS_PROXY_ENV))
    process["near_miss_names"] = _near_miss_names(env.keys())
    file_state = _env_file_state(path)
    file_raw = file_state.pop("_raw", None)
    hints = []
    if not process["present"]:
        if file_state.get("found") and file_state.get("variable", {}).get("present"):
            hints.append(".env defines the variable but this process did not load it; run through "
                         "an entry point that loads .env, or export it in the shell.")
        elif not file_state.get("found"):
            hints.append("No .env file at the repository root; copy .env.example to .env and set the variable.")
        else:
            hints.append(".env does not define the variable.")
    elif process["empty"] and file_state.get("variable", {}).get("present") and not file_state["variable"].get("empty"):
        hints.append("The process environment holds an empty value, which takes precedence over .env; "
                     "unset it in the shell (unset SYCO_PUBLIC_EGRESS_PROXY).")
    if process["near_miss_names"] or file_state.get("near_miss_names"):
        hints.append("A similarly named variable is set and ignored; only the exact name "
                     f"{PUBLIC_EGRESS_PROXY_ENV} is read.")
    process_raw = env.get(PUBLIC_EGRESS_PROXY_ENV)
    same = None
    if process_raw is not None and file_raw is not None:
        same = process_raw == file_raw
        if not same:
            hints.append("The process value differs from the .env value; the process value wins.")
    return {"variable": PUBLIC_EGRESS_PROXY_ENV, "process": process, "env_file": file_state,
            "process_matches_env_file": same, "valid": process["valid"], "hints": hints}
