"""Route tasks to the cloud or the Mac by what they need, and hold them honestly.

Workers advertise capabilities:

* ``cloud`` - a GitHub-hosted runner (always available to the cloud supervisor);
* ``mac_gateway`` - the Mac's authenticated Ollama gateway is reachable;
* ``local_model`` - a local Ollama model can actually be called.

A task lists what it ``requires`` (default: ``cloud`` only). ``route`` returns
``run`` when the worker has everything, ``fallback`` when the task explicitly
allows a deterministic cloud fallback for a missing Mac capability, and ``hold``
otherwise. A held task stays queued (it is not failed, not charged an attempt
and not reported as done). A fallback result must say that no local model was
used; ``assert_no_pretended_local_work`` checks exactly that.
"""
from __future__ import annotations

from typing import Any, Iterable

CAPABILITIES = ("cloud", "mac_gateway", "local_model")
MAC_CAPABILITIES = frozenset({"mac_gateway", "local_model"})
CLOUD_ONLY = frozenset({"cloud"})
FALLBACKS = ("none", "deterministic")


class RoutingError(ValueError):
    """A task names an unknown capability or fallback."""


def requirements(task: dict[str, Any]) -> frozenset[str]:
    raw = task.get("requires") or ["cloud"]
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        raise RoutingError("requires must be a list of capability names")
    unknown = set(raw) - set(CAPABILITIES)
    if unknown:
        raise RoutingError(f"unknown capabilities: {sorted(unknown)}")
    return frozenset(raw)


def fallback(task: dict[str, Any]) -> str:
    value = task.get("fallback", "none")
    if value not in FALLBACKS:
        raise RoutingError(f"fallback must be one of {FALLBACKS}")
    return value


def route(task: dict[str, Any], available: Iterable[str]) -> dict[str, Any]:
    have = frozenset(available)
    need = requirements(task)
    missing = sorted(need - have)
    if not missing:
        worker = "mac" if need & MAC_CAPABILITIES else "cloud"
        return {"decision": "run", "worker": worker, "missing": [], "local_model_allowed": "local_model" in need}
    if "cloud" in have and set(missing) <= MAC_CAPABILITIES and fallback(task) == "deterministic":
        return {"decision": "fallback", "worker": "cloud", "missing": missing, "local_model_allowed": False,
                "reason": f"Mac capability unavailable ({', '.join(missing)}); deterministic cloud fallback"}
    return {"decision": "hold", "worker": None, "missing": missing, "local_model_allowed": False,
            "reason": f"waiting for {', '.join(missing)}; the task stays queued and nothing is reported as done"}


def assert_no_pretended_local_work(decision: dict[str, Any], result: dict[str, Any]) -> None:
    """A result produced without a local model must not claim local-model work."""
    if decision.get("local_model_allowed"):
        return
    if result.get("local_model_used") not in (False, None) or result.get("reviewer") == "ollama" \
            or result.get("model") or (result.get("models") or {}):
        raise RoutingError("result claims local-model work that this route could not have done")
