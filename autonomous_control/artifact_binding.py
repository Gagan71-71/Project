"""Bind task artifacts to the task id, the exact base SHA and the exact commit SHA.

A patch, a check log or a review is evidence only for the commit it was produced
for. ``bind`` records, for one task, the base commit the work started from, the
commit that carries the result (the draft PR head) and the SHA-256 of every
artifact; ``binding_sha256`` covers all of it. ``verify`` refuses the binding
when any of those differ, so evidence from another task, an older base, a
moved PR head or a modified artifact can never be presented as evidence for
this commit. Refs (``main``, ``HEAD``, short SHAs) are never accepted.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Mapping

SCHEMA = "project.artifact-binding/v1"
SHA40 = re.compile(r"^[0-9a-f]{40}$")
SHA64 = re.compile(r"^[0-9a-f]{64}$")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
MAX_ARTIFACTS = 50


class BindingError(ValueError):
    """The binding cannot be created as requested."""


def _digest(value: bytes | str) -> str:
    """SHA-256 of bytes; a 64-hex string is taken as an already computed digest."""
    if isinstance(value, bytes):
        return hashlib.sha256(value).hexdigest()
    if isinstance(value, str) and SHA64.fullmatch(value):
        return value
    raise BindingError("artifact must be bytes or a SHA-256 hex digest")


def _body_sha(body: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def bind(task_id: str, base_sha: str, commit_sha: str, artifacts: Mapping[str, bytes | str]) -> dict[str, Any]:
    if not isinstance(task_id, str) or not task_id.strip():
        raise BindingError("task_id is required")
    for label, sha in (("base_sha", base_sha), ("commit_sha", commit_sha)):
        if not isinstance(sha, str) or not SHA40.fullmatch(sha):
            raise BindingError(f"{label} must be a full 40-character commit SHA, not a ref")
    if not artifacts or len(artifacts) > MAX_ARTIFACTS:
        raise BindingError(f"bind 1 to {MAX_ARTIFACTS} artifacts")
    digests = {}
    for name, value in artifacts.items():
        if not NAME.fullmatch(str(name)):
            raise BindingError(f"invalid artifact name {name!r}")
        digests[name] = _digest(value)
    body = {"schema": SCHEMA, "task_id": task_id, "base_sha": base_sha, "commit_sha": commit_sha,
            "artifacts": dict(sorted(digests.items()))}
    return body | {"binding_sha256": _body_sha(body)}


def verify(binding: Any, *, task_id: str, base_sha: str, commit_sha: str,
           artifacts: Mapping[str, bytes | str] | None = None) -> list[str]:
    """Problems with ``binding`` for this task and commit (empty list = valid)."""
    if not isinstance(binding, dict) or binding.get("schema") != SCHEMA:
        return ["no artifact binding of the expected schema"]
    body = {k: v for k, v in binding.items() if k != "binding_sha256"}
    problems = []
    if binding.get("binding_sha256") != _body_sha(body):
        problems.append("binding hash does not match its content (tampered)")
    if binding.get("task_id") != task_id:
        problems.append(f"bound to task {binding.get('task_id')!r}, not {task_id!r}")
    if binding.get("base_sha") != base_sha:
        problems.append("bound to a different base commit")
    if not isinstance(commit_sha, str) or not SHA40.fullmatch(commit_sha):
        problems.append("the commit to check is not a full 40-character SHA")
    elif binding.get("commit_sha") != commit_sha:
        problems.append(f"bound to commit {str(binding.get('commit_sha'))[:12]}, not {commit_sha[:12]} (stale)")
    for name, value in (artifacts or {}).items():
        expected = (binding.get("artifacts") or {}).get(name)
        try:
            actual = _digest(value)
        except BindingError as exc:
            problems.append(f"{name}: {exc}")
            continue
        if expected is None:
            problems.append(f"{name} is not part of the binding")
        elif expected != actual:
            problems.append(f"{name} differs from the bound artifact")
    return problems
