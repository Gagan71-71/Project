"""Engineering task intake contract (``project.engineering-task/v1``).

Every engineering task in the durable queue carries a normalised spec with the
directive's intake fields: id, objective, scope, requirements, acceptance
criteria, priority, dependencies, allowed paths, required checks, resource
budget and state. A spec either arrives explicitly (``validate_spec``) or is
derived conservatively from a ChatGPT submission (``spec_from_submission``), so
the existing intake path keeps working unchanged.

Nothing in a spec selects code to run: required checks are names from a fixed
allowlist and allowed paths can only narrow, never widen, the protected-path
policy in ``judge_policy``.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Iterable

from .judge_policy import REQUIRED_GATES, is_protected

SPEC_SCHEMA = "project.engineering-task/v1"
PRIORITIES = ("critical", "high", "medium", "low")
PRIORITY_RANK = {name: rank for rank, name in enumerate(PRIORITIES)}
DEFAULT_PRIORITY = "medium"
SPEC_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{7,63}$")
TASK_ID_RE = re.compile(r"^ENG-[0-9a-f]{12}$")
CHECKS = ("patch_guard", "static_checks", "diff_check", "focused_tests", "regression_tests",
          "security_audit", "package_build", "required_ci")
MANDATORY_CHECKS = tuple(REQUIRED_GATES)
DEFAULT_ALLOWED_PATHS = ("src/", "tests/", "docs/", "app.py", "api_server.py", "mcp_server.py")
BUDGET_LIMITS = {
    "max_attempts": (1, 3),
    "max_runtime_seconds": (60, 6 * 3600),
    "max_changed_files": (1, 40),
    "max_patch_bytes": (1, 400_000),
    "max_model_requests": (0, 20),
}
DEFAULT_BUDGET = {"max_attempts": 2, "max_runtime_seconds": 2 * 3600, "max_changed_files": 40,
                  "max_patch_bytes": 400_000, "max_model_requests": 6}
INTAKE_STATE = "queued"
MAX_TEXT = 2_000
MAX_ITEMS = 25
SPEC_KEYS = {"schema", "id", "objective", "scope", "requirements", "acceptance_criteria",
             "priority", "dependencies", "allowed_paths", "required_checks", "resource_budget",
             "state"}


class SpecRejected(ValueError):
    """The task spec does not satisfy the intake contract."""


def _text(value: Any, field: str, limit: int = MAX_TEXT) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SpecRejected(f"{field} must be a non-empty string")
    value = " ".join(value.split()) if "\n" not in value else value.strip()
    if len(value) > limit:
        raise SpecRejected(f"{field} exceeds {limit} characters")
    return value


def _texts(value: Any, field: str, *, required: bool) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_ITEMS:
        raise SpecRejected(f"{field} must be a list of at most {MAX_ITEMS} strings")
    if required and not value:
        raise SpecRejected(f"{field} must not be empty")
    return [_text(item, field, 400) for item in value]


def _paths(value: Any) -> list[str]:
    if not isinstance(value, list) or not value or len(value) > MAX_ITEMS:
        raise SpecRejected("allowed_paths must be a non-empty list")
    paths = []
    for item in value:
        if not isinstance(item, str) or not item or item.startswith(("/", "-")) or "\\" in item \
                or ".." in item.split("/") or item in {".", "./"}:
            raise SpecRejected(f"allowed path is invalid: {item!r}")
        probe = item if not item.endswith("/") else item + "probe.txt"
        if is_protected(item) or is_protected(probe):
            raise SpecRejected(f"allowed path is protected and cannot be granted: {item}")
        paths.append(item)
    return sorted(dict.fromkeys(paths))


def _budget(value: Any) -> dict[str, int]:
    value = {} if value is None else value
    if not isinstance(value, dict) or set(value) - set(BUDGET_LIMITS):
        raise SpecRejected("resource_budget has unknown fields")
    budget = dict(DEFAULT_BUDGET)
    for name, raw in value.items():
        low, high = BUDGET_LIMITS[name]
        if not isinstance(raw, int) or isinstance(raw, bool) or not low <= raw <= high:
            raise SpecRejected(f"resource_budget.{name} must be an integer in [{low}, {high}]")
        budget[name] = raw
    return budget


def validate_spec(raw: Any) -> dict[str, Any]:
    """Validate an explicit spec and return a detached, normalised copy."""
    if not isinstance(raw, dict):
        raise SpecRejected("spec must be a JSON object")
    missing = {"schema", "id", "objective", "acceptance_criteria"} - set(raw)
    extra = set(raw) - SPEC_KEYS
    if missing or extra:
        raise SpecRejected(f"spec keys mismatch; missing={sorted(missing)}, extra={sorted(extra)}")
    if raw["schema"] != SPEC_SCHEMA:
        raise SpecRejected(f"schema must be {SPEC_SCHEMA}")
    if not isinstance(raw["id"], str) or not SPEC_ID_RE.fullmatch(raw["id"]):
        raise SpecRejected("id must be 8-64 chars of [A-Za-z0-9_-]")
    scope = raw.get("scope", {"in_scope": [], "out_of_scope": []})
    if not isinstance(scope, dict) or set(scope) - {"in_scope", "out_of_scope"}:
        raise SpecRejected("scope must contain only in_scope and out_of_scope")
    priority = raw.get("priority", DEFAULT_PRIORITY)
    if priority not in PRIORITIES:
        raise SpecRejected(f"priority must be one of {PRIORITIES}")
    deps = raw.get("dependencies", [])
    if not isinstance(deps, list) or len(deps) > 10 or any(
            not isinstance(d, str) or not (SPEC_ID_RE.fullmatch(d) or TASK_ID_RE.fullmatch(d)) for d in deps):
        raise SpecRejected("dependencies must be at most 10 spec or task ids")
    if raw["id"] in deps:
        raise SpecRejected("a task cannot depend on itself")
    checks = raw.get("required_checks", list(MANDATORY_CHECKS))
    if not isinstance(checks, list) or any(c not in CHECKS for c in checks):
        raise SpecRejected(f"required_checks must be names from {CHECKS}")
    dropped = [c for c in MANDATORY_CHECKS if c not in checks]
    if dropped:
        raise SpecRejected("required_checks cannot drop mandatory gates: " + ", ".join(dropped))
    state = raw.get("state", INTAKE_STATE)
    if state != INTAKE_STATE:
        raise SpecRejected("a new task enters the queue in state 'queued'")
    return {
        "schema": SPEC_SCHEMA,
        "id": raw["id"],
        "objective": _text(raw["objective"], "objective", 400),
        "scope": {"in_scope": _texts(scope.get("in_scope", []), "scope.in_scope", required=False),
                  "out_of_scope": _texts(scope.get("out_of_scope", []), "scope.out_of_scope", required=False)},
        "requirements": _texts(raw.get("requirements", []), "requirements", required=False),
        "acceptance_criteria": _texts(raw["acceptance_criteria"], "acceptance_criteria", required=True),
        "priority": priority,
        "dependencies": list(dict.fromkeys(deps)),
        "allowed_paths": _paths(raw.get("allowed_paths", list(DEFAULT_ALLOWED_PATHS))),
        "required_checks": [c for c in CHECKS if c in checks],
        "resource_budget": _budget(raw.get("resource_budget")),
        "state": state,
    }


def spec_sha256(spec: dict[str, Any]) -> str:
    """Hash of what the task asks for (state excluded, so transitions keep the hash)."""
    material = {k: v for k, v in spec.items() if k != "state"}
    return hashlib.sha256(json.dumps(material, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def task_id_for(repository: str, spec_id: str) -> str:
    """The queue id is derived from the same idempotency key the intake already uses."""
    return "ENG-" + hashlib.sha256(f"{repository}\n{spec_id}".encode("utf-8")).hexdigest()[:12]


def _requirements_from_prompt(prompt: str) -> list[str]:
    bullets = [re.sub(r"^\s*(?:[-*]|\d+[.)])\s+", "", line).strip()
               for line in prompt.splitlines() if re.match(r"^\s*(?:[-*]|\d+[.)])\s+\S", line)]
    items = [b[:400] for b in bullets if b][:MAX_ITEMS]
    return items or [" ".join(prompt.split())[:400]]


def spec_from_submission(submission: dict[str, Any], *, acceptance_criteria: list[str] | None = None,
                         classification: dict[str, str] | None = None) -> dict[str, Any]:
    """Derive a conservative spec from a validated ChatGPT submission.

    The submission contract has no priority, dependency, path or budget fields, so
    defaults apply: medium priority (so ChatGPT submissions keep their first-in,
    first-out order), no dependencies, the default allowed paths and the
    mandatory gates. ``classification`` is accepted for symmetry and unused.
    """
    del classification
    criteria = list(acceptance_criteria or submission.get("acceptance_criteria") or [])
    if not criteria:
        criteria = ["The requested behaviour described in the prompt is implemented as stated."]
    return validate_spec({
        "schema": SPEC_SCHEMA,
        "id": submission["submission_id"],
        "objective": submission["title"],
        "scope": {"in_scope": [submission["title"][:400]],
                  "out_of_scope": ["Protected paths: .github/, autonomous_control/, agent "
                                   "instructions, dependency metadata"]},
        "requirements": _requirements_from_prompt(submission["prompt"]),
        "acceptance_criteria": criteria[:MAX_ITEMS],
        "priority": DEFAULT_PRIORITY,
        "dependencies": [],
        "allowed_paths": list(DEFAULT_ALLOWED_PATHS),
        "required_checks": list(MANDATORY_CHECKS),
        "resource_budget": dict(DEFAULT_BUDGET),
        "state": INTAKE_STATE,
    })


def submission_from_spec(spec: dict[str, Any], *, repository: str, submitted_by: str,
                         submitted_at: str, issue_number: int | None = None) -> dict[str, Any]:
    """Shape an explicit spec as a queue submission (source ``spec``)."""
    prompt = spec["objective"] + "\n\n" + "".join(f"- {r}\n" for r in spec["requirements"])
    return {
        "submission_id": spec["id"], "source": "spec", "submitted_at": submitted_at,
        "mode": "engineering", "title": spec["objective"][:120], "prompt": prompt.strip(),
        "context": [], "acceptance_criteria": list(spec["acceptance_criteria"]), "base_branch": "main",
        "content_sha256": spec_sha256(spec),
        "idempotency_key": hashlib.sha256(f"{repository}\n{spec['id']}".encode("utf-8")).hexdigest(),
        "intake": {"issue_number": issue_number, "issue_url": None, "submitted_by": submitted_by,
                   "repository": repository},
    }


def path_allowed(allowed_paths: Iterable[str], path: str) -> bool:
    if is_protected(path):
        return False
    return any(path == entry or (entry.endswith("/") and path.startswith(entry)) for entry in allowed_paths)


def check_changed_files(task_or_spec: dict[str, Any], changed: Iterable[str], *,
                        patch_bytes: int | None = None) -> list[str]:
    """Violations of the task's own path and size budget (empty list = within scope)."""
    allowed = task_or_spec.get("allowed_paths") or DEFAULT_ALLOWED_PATHS
    budget = task_or_spec.get("resource_budget") or DEFAULT_BUDGET
    changed = list(changed)
    problems = [f"path outside the task's allowed paths: {p}" for p in changed if not path_allowed(allowed, p)]
    if not changed:
        problems.append("the patch changes no files")
    if len(changed) > budget.get("max_changed_files", 40):
        problems.append(f"the patch changes {len(changed)} files (task budget {budget['max_changed_files']})")
    if patch_bytes is not None and patch_bytes > budget.get("max_patch_bytes", 400_000):
        problems.append(f"the patch is {patch_bytes} bytes (task budget {budget['max_patch_bytes']})")
    return problems
