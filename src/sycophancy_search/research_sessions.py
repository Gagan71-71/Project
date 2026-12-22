"""Durable, project-scoped research drafts and searchable session history."""
from __future__ import annotations

import json
import os
import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from filelock import FileLock


# Input widgets only. Buttons cannot be assigned through st.session_state, and
# results or other page state must never be replaced by a draft.
DRAFT_KEYS = (
    "research_question", "search_discovery_depth", "search_records_per_source",
    "search_results_to_display", "search_embeddings", "search_reranker",
    "search_exact_baseline", "facet_query", "facet_choice", "facet_per_provider",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_scope(value: str | None) -> str:
    value = str(value or "local")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise ValueError("Invalid workspace scope")
    return value


def _safe_project(store, project_id: str | None) -> str:
    if not project_id:
        return "unassigned"
    project_id = str(project_id)
    # The scoped store's get_project enforces workspace ownership in invitation mode.
    store.get_project(project_id)
    if not re.fullmatch(r"project_[0-9a-f]{12}", project_id):
        raise ValueError("Invalid project identifier")
    return project_id


def _paths(store, scope_id: str, project_id: str | None):
    scope = _safe_scope(scope_id)
    project = _safe_project(store, project_id)
    root = Path(store.root).resolve() / ".research_sessions" / scope
    root.mkdir(parents=True, exist_ok=True)
    return root, project


def _read(path: Path, default):
    try:
        with path.open("r", encoding="utf-8") as handle:
            value = json.load(handle)
        return value
    except FileNotFoundError:
        return default


def _write(path: Path, value: dict[str, Any]) -> None:
    fd, temporary = tempfile.mkstemp(prefix=".research-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, default=str)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _lock(store):
    return FileLock(str(Path(store.root).resolve() / ".workspace.lock"), timeout=30)


def save_draft(store, scope_id: str, project_id: str | None, values: dict[str, Any]) -> None:
    """Atomically persist serializable search form values without storing secrets."""
    root, project = _paths(store, scope_id, project_id)
    safe_values = {}
    for key in DRAFT_KEYS:
        if key not in values:
            continue
        try:
            json.dumps(values[key])
        except (TypeError, ValueError):
            continue
        safe_values[key] = values[key]
    path = root / f"draft-{project}.json"
    if not path.exists() and not any(str(safe_values.get(key) or "").strip()
                                    for key in ("research_question", "facet_query")):
        return  # Nothing typed yet: opening the page must not create a file.
    with _lock(store):
        # Keep the inputs of the other research page, which are not in session state now.
        previous = _read(path, {}).get("values") or {}
        _write(path, {"schema_version": 1, "project_id": project, "updated_at": _now(),
                      "values": {**previous, **safe_values}})


def load_draft(store, scope_id: str, project_id: str | None) -> dict[str, Any]:
    root, project = _paths(store, scope_id, project_id)
    with _lock(store):
        payload = _read(root / f"draft-{project}.json", {})
    if payload.get("schema_version") != 1 or payload.get("project_id") != project:
        return {}
    values = payload.get("values")
    return values if isinstance(values, dict) else {}


def create_session(store, scope_id: str, project_id: str | None, query: str,
                   config: dict[str, Any]) -> dict[str, Any]:
    root, project = _paths(store, scope_id, project_id)
    clean_query = " ".join(str(query).split())
    if not clean_query:
        raise ValueError("A research query is required")
    session_id = "research_" + uuid.uuid4().hex[:12]
    title = clean_query[:72] + ("…" if len(clean_query) > 72 else "")
    record = {
        "schema_version": 1, "id": session_id, "project_id": project,
        "title": title, "query": clean_query, "config": config,
        "status": "searching", "created_at": _now(), "updated_at": _now(),
        "result": None, "recommendations": None, "error": None,
    }
    with _lock(store):
        _write(root / f"{session_id}.json", record)
    return record


def update_session(store, scope_id: str, project_id: str | None, session_id: str,
                   *, status: str, result=None, recommendations=None, error=None) -> dict[str, Any]:
    root, project = _paths(store, scope_id, project_id)
    if not re.fullmatch(r"research_[0-9a-f]{12}", str(session_id)):
        raise ValueError("Invalid research session identifier")
    if status not in {"searching", "completed", "failed", "interrupted"}:
        raise ValueError("Invalid research session status")
    path = root / f"{session_id}.json"
    with _lock(store):
        record = _read(path, None)
        if not record or record.get("project_id") != project:
            raise FileNotFoundError("Research session not found in this project")
        record.update({"status": status, "updated_at": _now()})
        if result is not None:
            record["result"] = result
        if recommendations is not None:
            record["recommendations"] = recommendations
        if error is not None:
            record["error"] = str(error)[:2000]
        _write(path, record)
    return record


def get_session(store, scope_id: str, project_id: str | None, session_id: str):
    root, project = _paths(store, scope_id, project_id)
    if not re.fullmatch(r"research_[0-9a-f]{12}", str(session_id)):
        return None
    with _lock(store):
        record = _read(root / f"{session_id}.json", None)
    return record if record and record.get("project_id") == project else None


def list_sessions(store, scope_id: str, project_id: str | None = None, limit: int = 20):
    root = Path(store.root).resolve() / ".research_sessions" / _safe_scope(scope_id)
    if not root.is_dir():
        return []
    allowed_project = _safe_project(store, project_id) if project_id else None
    rows = []
    # Read the session files under the shared lock, then validate project access
    # after releasing it. WorkspaceStore.get_project acquires the same lock; doing
    # that from inside this block deadlocks on a second FileLock instance and
    # silently filtered every project-scoped session from Recent.
    with _lock(store):
        for path in root.glob("research_*.json"):
            try:
                row = _read(path, {})
                if row.get("schema_version") != 1:
                    continue
                if allowed_project and row.get("project_id") != allowed_project:
                    continue
                rows.append(row)
            except (OSError, ValueError, TypeError):
                continue
    visible = []
    for row in rows:
        pid = row.get("project_id")
        if pid == "unassigned":
            visible.append(row)
            continue
        try:
            store.get_project(pid)
        except Exception:
            continue
        visible.append(row)
    return sorted(visible, key=lambda row: row.get("updated_at", ""), reverse=True)[:max(1, min(int(limit), 100))]
