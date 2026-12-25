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
    "facet_query", "facet_choice", "facet_per_provider",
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


_PROJECT_SLOT = re.compile(r"(search|manuscript|assistant|session:research_[0-9a-f]{12})\Z")
_CHAT_SLOT = re.compile(r"chat:(chat_[0-9a-f]{12})\Z")
MAX_DRAFT_CHARS = 200_000


def _draft_path(store, scope_id: str, project_id: str | None, slot: str):
    """Return (path, project) for a draft slot after checking the caller may use it."""
    chat = _CHAT_SLOT.match(slot)
    if chat:
        # A chat can move between projects, so its draft follows the chat, not the project.
        store.get_chat(chat.group(1))  # enforces existence and workspace ownership
        root, _ = _paths(store, scope_id, None)
        return root / f"draft-{chat.group(1)}.json", None
    if not _PROJECT_SLOT.match(slot):
        raise ValueError("Invalid draft slot")
    root, project = _paths(store, scope_id, project_id)
    suffix = "" if slot == "search" else "--" + slot.rsplit(":", 1)[-1]
    return root / f"draft-{project}{suffix}.json", project


def save_draft(store, scope_id: str, project_id: str | None, values: dict[str, Any],
               *, slot: str = "search", known: dict[str, Any] | None = None) -> str | None:
    """Atomically persist draft fields and verify them by reading the file back.

    ``known`` is what this writer last saw for each field. If the stored text differs
    from both that and the new text, someone else wrote it: it is kept in ``conflicts``
    instead of being lost. Returns the save timestamp, or None if nothing was written.
    """
    path, project = _draft_path(store, scope_id, project_id, slot)
    safe_values = {}
    for key, value in values.items():
        if slot == "search" and key not in DRAFT_KEYS:
            continue
        if isinstance(value, str) and len(value) > MAX_DRAFT_CHARS:
            raise ValueError("Draft is too large to save")
        try:
            json.dumps(value)
        except (TypeError, ValueError):
            continue
        safe_values[key] = value
    text_keys = [k for k, v in safe_values.items() if isinstance(v, str) and v.strip()]
    if not path.exists() and not text_keys:
        return None  # Nothing typed yet: opening the page must not create a file.
    with _lock(store):
        stored = _read(path, {})
        previous = stored.get("values") or {}
        conflicts = list(stored.get("conflicts") or [])
        if known is not None:
            for key, value in safe_values.items():
                old = previous.get(key)
                if (isinstance(old, str) and old.strip() and old != value and old != known.get(key)
                        and not (isinstance(value, str) and value.startswith(old))):
                    conflicts.append({"field": key, "value": old, "saved_at": stored.get("updated_at")})
        saved_at = _now()
        payload = {**{k: stored[k] for k in ("title", "notes") if k in stored},  # set from the sidebar menu
                   "schema_version": 1, "project_id": project, "slot": slot, "updated_at": saved_at,
                   "values": {**previous, **safe_values}, "conflicts": conflicts[-20:]}
        _write(path, payload)
        written = _read(path, {}).get("values") or {}
    if any(written.get(key) != value for key, value in safe_values.items()):
        raise OSError("Draft verification failed")
    return saved_at


def read_draft(store, scope_id: str, project_id: str | None, slot: str = "search") -> dict[str, Any]:
    """Return the stored draft record, or {} when there is none."""
    path, project = _draft_path(store, scope_id, project_id, slot)
    with _lock(store):
        payload = _read(path, {})
    if payload.get("schema_version") != 1 or payload.get("project_id") != project:
        return {}
    return payload if isinstance(payload.get("values"), dict) else {}


def load_draft(store, scope_id: str, project_id: str | None, slot: str = "search") -> dict[str, Any]:
    return read_draft(store, scope_id, project_id, slot).get("values") or {}


def list_drafts(store, scope_id: str, limit: int = 20) -> list[dict[str, Any]]:
    """Unfinished drafts the caller can still open, newest first."""
    root = Path(store.root).resolve() / ".research_sessions" / _safe_scope(scope_id)
    if not root.is_dir():
        return []
    sessions = list_sessions(store, scope_id, limit=None, deleted=None)
    submitted = {(r.get("project_id"), r.get("query")) for r in sessions}
    trashed = {"session:" + str(r.get("id")) for r in sessions if r.get("deleted_at")}
    records = []
    with _lock(store):
        for path in root.glob("draft-*.json"):
            try:
                records.append((path.name, _read(path, {})))
            except (OSError, ValueError):
                continue
    rows = []
    for name, record in records:
        values = record.get("values") or {}
        chat = re.match(r"draft-(chat_[0-9a-f]{12})\.json\Z", name)
        slot = "chat:" + chat.group(1) if chat else record.get("slot") or "search"
        project = record.get("project_id")
        if slot in trashed:
            continue
        fields = [k for k, v in values.items() if isinstance(v, str) and v.strip()
                  and (slot != "search" or k in ("research_question", "facet_query"))]
        if slot == "search" or slot.startswith("session:"):
            fields = [k for k in fields if (project, " ".join(values[k].split())) not in submitted]
        conflicts = record.get("conflicts") or []
        if not fields and not conflicts:
            continue
        try:
            if chat:
                project = store.get_chat(chat.group(1)).get("project_id")
            elif project != "unassigned":
                store.get_project(project)
        except Exception:
            continue
        field = fields[0] if fields else None
        rows.append({"slot": slot, "project_id": project, "field": field, "file": name, "title": record.get("title"),
                     "text": values.get(field, "") if field else "", "conflicts": conflicts,
                     "updated_at": record.get("updated_at", "")})
    return sorted(rows, key=lambda r: r["updated_at"], reverse=True)[:limit]


# ------------------------------------------------------------- draft row actions
# A draft is named by its file. Deleting renames the file, so autosave cannot write into it.
_DRAFT_FILE = re.compile(r"(?:trash-[0-9a-f]{8}-)?(draft-[A-Za-z0-9_-]{1,100}\.json)\Z")
DRAFT_EXPORT_FORMATS = {"md": "text/markdown", "txt": "text/plain", "json": "application/json"}


def _draft_record(store, scope_id: str, name: str) -> tuple[Path, dict[str, Any], str]:
    """(path, record, original file name) of a draft the caller may change."""
    match = _DRAFT_FILE.match(str(name))
    if not match:
        raise ValueError("Invalid draft")
    path = Path(store.root).resolve() / ".research_sessions" / _safe_scope(scope_id) / name
    with _lock(store):
        record = _read(path, None)
    if not record:
        raise FileNotFoundError("Draft not found")
    chat = re.match(r"draft-(chat_[0-9a-f]{12})\.json\Z", match.group(1))
    if chat:
        store.get_chat(chat.group(1))
    elif record.get("project_id") != "unassigned":
        store.get_project(record.get("project_id"))
    return path, record, match.group(1)


def _change_draft(store, scope_id: str, name: str, change) -> None:
    path, _, _ = _draft_record(store, scope_id, name)
    with _lock(store):
        record = _read(path, None)
        if not record:
            raise FileNotFoundError("Draft not found")
        change(record)
        _write(path, record)


def rename_draft(store, scope_id: str, name: str, title: str) -> None:
    title = " ".join(str(title or "").split())[:120]
    if not title:
        raise ValueError("A name is required")
    _change_draft(store, scope_id, name, lambda r: r.update(title=title))


def add_draft_note(store, scope_id: str, name: str, title: str, content: str) -> None:
    title, content = str(title or "").strip(), str(content or "").strip()
    if not title or not content:
        raise ValueError("Note title and content are required.")
    note = {"title": title, "content": content, "created_at": _now()}
    _change_draft(store, scope_id, name, lambda r: r.update(notes=[*(r.get("notes") or []), note]))


def trash_draft(store, scope_id: str, name: str) -> dict[str, Any]:
    path, _, original = _draft_record(store, scope_id, name)
    with _lock(store):
        record = _read(path, {})
        record["deleted_at"] = _now()
        _write(path, record)
        os.replace(path, path.with_name(f"trash-{uuid.uuid4().hex[:8]}-{original}"))
    return record


def restore_draft(store, scope_id: str, name: str) -> None:
    path, record, original = _draft_record(store, scope_id, name)
    target = path.with_name(original)
    with _lock(store):
        newer = _read(target, {})
        if newer.get("conflicts") or any(str(v).strip() for v in (newer.get("values") or {}).values()):
            raise ValueError("A newer draft is in its place. Delete that draft first.")
        record.pop("deleted_at", None)
        _write(path, record)
        os.replace(path, target)


def purge_draft(store, scope_id: str, name: str) -> None:
    if not str(name).startswith("trash-"):
        raise ValueError("Move the draft to Trash before deleting it permanently")
    path, _, _ = _draft_record(store, scope_id, name)
    with _lock(store):
        path.unlink()


def list_trashed_drafts(store, scope_id: str) -> list[dict[str, Any]]:
    root = Path(store.root).resolve() / ".research_sessions" / _safe_scope(scope_id)
    rows = []
    for path in root.glob("trash-*-draft-*.json") if root.is_dir() else ():
        try:
            _, record, _ = _draft_record(store, scope_id, path.name)
        except Exception:
            continue
        text = next((v for v in (record.get("values") or {}).values() if isinstance(v, str) and v.strip()), "")
        rows.append({"id": path.name, "deleted_at": record.get("deleted_at", ""),
                     "title": record.get("title") or " ".join(text.split())[:72] or "Untitled draft"})
    return sorted(rows, key=lambda r: r["deleted_at"], reverse=True)


def draft_export_bytes(store, scope_id: str, name: str, fmt: str) -> tuple[bytes, str, str]:
    if fmt not in DRAFT_EXPORT_FORMATS:
        raise ValueError("Unsupported export format")
    _, record, original = _draft_record(store, scope_id, name)
    if fmt == "json":
        text = json.dumps(record, ensure_ascii=False, indent=2, default=str)
    else:
        mark = "#" if fmt == "md" else ""
        lines = [f"{mark} {record.get('title') or 'Unfinished draft'}".strip(), ""]
        for key, value in (record.get("values") or {}).items():
            if isinstance(value, str) and value.strip():
                lines += [f"{mark}{mark} {key.replace('_', ' ')}".strip(), value, ""]
        for note in record.get("notes") or []:
            lines += [f"{mark}{mark} {note['title']}".strip(), note["content"], ""]
        text = "\n".join(lines)
    return text.encode("utf-8"), DRAFT_EXPORT_FORMATS[fmt], f"{original.removesuffix('.json')}.{fmt}"


def save_location(store, scope_id: str, location: dict[str, Any]) -> None:
    """Remember which page, project and chat were open, so a reload returns to the same draft."""
    root, _ = _paths(store, scope_id, None)
    with _lock(store):
        _write(root / "location.json", {"schema_version": 1, **location})


def load_location(store, scope_id: str) -> dict[str, Any]:
    root, _ = _paths(store, scope_id, None)
    with _lock(store):
        value = _read(root / "location.json", {})
    return value if isinstance(value, dict) and value.get("schema_version") == 1 else {}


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
    """One session, or None when it is missing or in Trash."""
    root, project = _paths(store, scope_id, project_id)
    if not re.fullmatch(r"research_[0-9a-f]{12}", str(session_id)):
        return None
    with _lock(store):
        record = _read(root / f"{session_id}.json", None)
    if not record or record.get("project_id") != project or record.get("deleted_at"):
        return None
    return record


def find_session(store, scope_id: str, session_id: str):
    """A session from any project the caller can open, or None (also when in Trash)."""
    try:
        path = _session_path(store, scope_id, session_id)  # takes the lock itself
        with _lock(store):
            record = _read(path, None)
    except Exception:  # missing, invalid, or a project the caller may not open
        return None
    if not record or record.get("schema_version") != 1 or record.get("deleted_at"):
        return None
    return record


def save_open_session(store, scope_id: str, session_id: str, *, project_id: str | None, draft: str) -> None:
    """Remember the search on screen, and the new-question text at that moment."""
    root, _ = _paths(store, scope_id, None)
    with _lock(store):
        _write(root / "open_research.json",
               {"schema_version": 1, "id": session_id, "project_id": project_id, "draft": draft})


def load_open_session(store, scope_id: str, research_scope: str) -> dict[str, Any]:
    """The remembered search, unless a different new question has been typed since."""
    root, _ = _paths(store, scope_id, None)
    with _lock(store):
        value = _read(root / "open_research.json", {})
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        return {}
    if not find_session(store, research_scope, value.get("id")):
        return {}
    typed = str(load_draft(store, scope_id, value.get("project_id")).get("research_question") or "")
    if typed.strip() and typed != value.get("draft"):
        return {}
    return value


def list_sessions(store, scope_id: str, project_id: str | None = None, limit: int | None = 20,
                  *, deleted: bool | None = False):
    """Newest first. ``deleted``: False hides Trash, True lists only Trash, None lists both."""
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
                if deleted is not None and bool(row.get("deleted_at")) != deleted:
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
    ordered = sorted(visible, key=lambda row: row.get("updated_at", ""), reverse=True)
    return ordered if limit is None else ordered[:max(1, min(int(limit), 100))]


# ------------------------------------------------------------------ row actions
def _session_path(store, scope_id: str, session_id: str) -> Path:
    """The file of a session the caller may change (its project must be theirs)."""
    if not re.fullmatch(r"research_[0-9a-f]{12}", str(session_id)):
        raise ValueError("Invalid research session identifier")
    path = Path(store.root).resolve() / ".research_sessions" / _safe_scope(scope_id) / f"{session_id}.json"
    with _lock(store):
        record = _read(path, None)
    if not record:
        raise FileNotFoundError("Research session not found")
    if record.get("project_id") != "unassigned":
        store.get_project(record.get("project_id"))
    return path


def _change(store, scope_id: str, session_id: str, change) -> dict[str, Any]:
    path = _session_path(store, scope_id, session_id)
    with _lock(store):
        record = _read(path, None)
        if not record:
            raise FileNotFoundError("Research session not found")
        change(record)
        _write(path, record)
    return record


def rename_session(store, scope_id: str, session_id: str, title: str) -> dict[str, Any]:
    title = " ".join(str(title or "").split())
    if not title:
        raise ValueError("Research title is required")
    return _change(store, scope_id, session_id, lambda r: r.update(title=title, updated_at=_now()))


def add_session_note(store, scope_id: str, session_id: str, title: str, content: str) -> dict[str, Any]:
    title, content = str(title or "").strip(), str(content or "").strip()
    if not title or not content:
        raise ValueError("Note title and content are required.")
    note = {"title": title, "content": content, "created_at": _now()}
    return _change(store, scope_id, session_id,
                   lambda r: r.update(notes=[*(r.get("notes") or []), note], updated_at=note["created_at"]))


def duplicate_session(store, scope_id: str, session_id: str) -> dict[str, Any]:
    source = _session_path(store, scope_id, session_id)
    clone_id = "research_" + uuid.uuid4().hex[:12]
    with _lock(store):
        record = _read(source, None)
        if not record:
            raise FileNotFoundError("Research session not found")
        record.pop("deleted_at", None)
        record.update(id=clone_id, title=f"{record.get('title') or 'Research'} copy",
                      created_at=_now(), updated_at=_now())
        _write(source.with_name(f"{clone_id}.json"), record)
    return record


def trash_session(store, scope_id: str, session_id: str) -> dict[str, Any]:
    return _change(store, scope_id, session_id, lambda r: r.update(deleted_at=_now()))


def restore_session(store, scope_id: str, session_id: str) -> dict[str, Any]:
    return _change(store, scope_id, session_id, lambda r: r.pop("deleted_at", None))


def purge_session(store, scope_id: str, session_id: str) -> None:
    """Permanently delete a session that is already in Trash, with its saved draft."""
    path = _session_path(store, scope_id, session_id)
    with _lock(store):
        record = _read(path, None)
        if not record or not record.get("deleted_at"):
            raise ValueError("Move the research to Trash before deleting it permanently")
        path.unlink()
        for pattern in (f"draft-*--{session_id}.json", f"trash-*-draft-*--{session_id}.json"):
            for draft in path.parent.glob(pattern):
                draft.unlink()


def session_export_bytes(record: dict[str, Any], fmt: str) -> tuple[bytes, str, str]:
    name = str(record.get("id") or "research")
    if fmt == "json":
        text = json.dumps(record, ensure_ascii=False, indent=2, default=str)
        return text.encode("utf-8"), "application/json", f"{name}.json"
    if fmt != "md":
        raise ValueError("Unsupported export format")
    lines = [f"# {record.get('title') or 'Research'}", "", f"Question: {record.get('query') or ''}",
             f"Status: {record.get('status') or 'unknown'}", ""]
    papers = (record.get("result") or {}).get("papers") or []
    if papers:
        lines += ["## Papers", ""]
        for paper in papers:
            lines.append(f"- {paper.get('title') or 'Untitled'}"
                         + (f" (DOI {paper['doi']})" if paper.get("doi") else ""))
        lines.append("")
    for note in record.get("notes") or []:
        lines += [f"## {note['title']}", "", note["content"], ""]
    return "\n".join(lines).encode("utf-8"), "text/markdown", f"{name}.md"
