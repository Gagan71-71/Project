"""Workspace isolation for projects (investigations), chats, documents and datasets.

Ownership is recorded in the access store's ``resources`` map
(``"<kind>:<id>" -> workspace_id``), so the workspace JSON format is
unchanged and local single-user mode keeps working on the same files.

:class:`ScopedWorkspaceStore` wraps a :class:`WorkspaceStore` for one
workspace. It exposes an explicit allowlist of methods; every method that
takes a project or chat id checks ownership first and raises
:class:`NotInWorkspace` (HTTP 404) for an id that belongs to another
workspace or to nobody. A method that is not on the allowlist is not
reachable through the wrapper (deny by default). Whole-store operations
(backup, restore, legacy migration) are not exposed; project monitor
snapshots are reachable only for owned projects.
"""
from __future__ import annotations

from typing import Any, Iterable

from .accounts import AccessStore
from .errors import NotInWorkspace

RESOURCE_KINDS = ("project", "chat", "dataset", "document", "investigation", "export")


def resource_key(kind: str, resource_id: str) -> str:
    if kind not in RESOURCE_KINDS:
        raise ValueError(f"Unknown resource kind {kind!r}")
    resource_id = str(resource_id or "").strip()
    if not resource_id or ":" in resource_id or len(resource_id) > 200:
        raise ValueError("Invalid resource id")
    return f"{kind}:{resource_id}"


class ResourceRegistry:
    """Who owns what. Backed by :class:`AccessStore`."""

    def __init__(self, access: AccessStore):
        self.access = access

    def assign(self, kind: str, resource_id: str, workspace_id: str, *, replace: bool = False) -> None:
        key = resource_key(kind, resource_id)
        with self.access.transaction() as data:
            if workspace_id not in data["workspaces"]:
                raise ValueError("Unknown workspace")
            current = data["resources"].get(key)
            if current and current != workspace_id and not replace:
                raise NotInWorkspace(f"{key} already belongs to another workspace")
            data["resources"][key] = workspace_id

    def owner(self, kind: str, resource_id: str) -> str | None:
        return self.access.read()["resources"].get(resource_key(kind, resource_id))

    def require(self, kind: str, resource_id: str, workspace_id: str | None) -> str:
        """Return the id if owned by ``workspace_id``; otherwise NotInWorkspace."""
        try:
            key = resource_key(kind, resource_id)
        except ValueError:
            raise NotInWorkspace("malformed id") from None
        if not workspace_id or self.access.read()["resources"].get(key) != workspace_id:
            raise NotInWorkspace(f"{key} is not in workspace {workspace_id}")
        return str(resource_id)

    def ids(self, kind: str, workspace_id: str) -> set[str]:
        prefix = kind + ":"
        return {key[len(prefix):] for key, owner in self.access.read()["resources"].items()
                if key.startswith(prefix) and owner == workspace_id}

    def release(self, kind: str, resource_id: str) -> None:
        with self.access.transaction() as data:
            data["resources"].pop(resource_key(kind, resource_id), None)

    def unassigned(self, kind: str, candidate_ids: Iterable[str]) -> list[str]:
        owned = self.access.read()["resources"]
        return [rid for rid in candidate_ids if f"{kind}:{rid}" not in owned]


class ScopedWorkspaceStore:
    """A :class:`WorkspaceStore` view restricted to one workspace."""

    def __init__(self, store: Any, registry: ResourceRegistry, workspace_id: str):
        if not workspace_id:
            raise ValueError("A scoped store needs a workspace id")
        self._store = store
        self._registry = registry
        self.workspace_id = workspace_id
        # Research maps live under root/research_maps/<project_id>; callers
        # must obtain project ids from this wrapper, which checks ownership.
        self.root = store.root

    # ------------------------------------------------------------- helpers
    def _project(self, pid: Any) -> str:
        return self._registry.require("project", str(pid), self.workspace_id)

    def _chat(self, cid: Any) -> str:
        return self._registry.require("chat", str(cid), self.workspace_id)

    # ------------------------------------------------------------ projects
    def list_projects(self) -> list[dict[str, Any]]:
        owned = self._registry.ids("project", self.workspace_id)
        return [p for p in self._store.list_projects() if p.get("id") in owned]

    def get_project(self, pid: Any) -> dict[str, Any]:
        return self._store.get_project(self._project(pid))

    def create_project(self, name: str, description: str = "") -> dict[str, Any]:
        # Name uniqueness in WorkspaceStore is store-wide; a clash with another
        # workspace's project must not reveal that project's existence.
        try:
            project = self._store.create_project(name, description)
        except ValueError as exc:
            if "already exists" in str(exc):
                raise ValueError("A project with this name cannot be created. Choose a different name.") from None
            raise
        self._registry.assign("project", project["id"], self.workspace_id)
        return project

    def update_project(self, project: dict[str, Any]) -> dict[str, Any]:
        self._project(project.get("id"))
        return self._store.update_project(project)

    def list_projects(self, *, include_deleted: bool = False) -> list[dict[str, Any]]:
        owned = self._registry.ids("project", self.workspace_id)
        return [p for p in self._store.list_projects(include_deleted=include_deleted) if p.get("id") in owned]

    def rename_project(self, pid, name):
        return self._store.rename_project(self._project(pid), name)

    def trash_project(self, pid):
        return self._store.trash_project(self._project(pid))

    def restore_project(self, pid):
        return self._store.restore_project(self._project(pid))

    def duplicate_project(self, pid, name=None):
        clone = self._store.duplicate_project(self._project(pid), name)
        self._registry.assign("project", clone["id"], self.workspace_id)
        return clone

    def list_trash(self):
        owned_projects = self._registry.ids("project", self.workspace_id)
        owned_chats = self._registry.ids("chat", self.workspace_id)
        return [item for item in self._store.list_trash()
                if (item.get("kind") == "project" and item.get("id") in owned_projects)
                or (item.get("kind") == "chat" and item.get("id") in owned_chats)]

    def purge_project(self, pid):
        project_id = self._project(pid)
        chat_ids = [chat["id"] for chat in self._store.list_chats(project_id=project_id, include_deleted=True)]
        result = self._store.purge_project(project_id)
        for chat_id in chat_ids:
            self._registry.release("chat", chat_id)
        self._registry.release("project", project_id)
        return result

    def add_project_note(self, pid, title, content):
        return self._store.add_project_note(self._project(pid), title, content)

    def assign_item_deliverable(self, pid, item_id, deliverable):
        return self._store.assign_item_deliverable(self._project(pid), item_id, deliverable)

    def remove_item_from_deliverable(self, pid, item_id, deliverable):
        return self._store.remove_item_from_deliverable(self._project(pid), item_id, deliverable)

    def add_artifact(self, pid, *args, **kwargs):
        return self._store.add_artifact(self._project(pid), *args, **kwargs)

    def save_document(self, pid, *args, **kwargs):
        row = self._store.save_document(self._project(pid), *args, **kwargs)
        sha = (row.get("payload") or {}).get("sha256")
        if sha:
            self._registry.assign("document", f"{self.workspace_id}.{sha}", self.workspace_id, replace=True)
        return row

    def read_document_bytes(self, pid, artifact_id):
        return self._store.read_document_bytes(self._project(pid), artifact_id)

    def update_artifact(self, pid, *args, **kwargs):
        return self._store.update_artifact(self._project(pid), *args, **kwargs)

    def add_review_correction(self, pid, *args, **kwargs):
        return self._store.add_review_correction(self._project(pid), *args, **kwargs)

    def add_search(self, pid, *args, **kwargs):
        return self._store.add_search(self._project(pid), *args, **kwargs)

    def save_item(self, pid, *args, **kwargs):
        return self._store.save_item(self._project(pid), *args, **kwargs)

    def unsave_item(self, pid, item):
        return self._store.unsave_item(self._project(pid), item)

    # ------------------------------------------------------------ monitors
    def _monitor(self, monitor_id: Any) -> str:
        monitor_id = str(monitor_id or "")
        if not monitor_id.startswith("project_"):
            raise NotInWorkspace("only project monitors are available in a workspace")
        self._project(monitor_id[len("project_"):])
        return monitor_id

    def get_monitor_snapshot(self, monitor_id: Any):
        return self._store.get_monitor_snapshot(self._monitor(monitor_id))

    def save_monitor_snapshot(self, monitor_id: Any, records):
        return self._store.save_monitor_snapshot(self._monitor(monitor_id), records)

    # --------------------------------------------------------------- chats
    def list_chats(self, project_id=None, *, include_deleted: bool = False) -> list[dict[str, Any]]:
        owned = self._registry.ids("chat", self.workspace_id)
        scoped_project = self._project(project_id) if project_id is not None else None
        return [c for c in self._store.list_chats(scoped_project, include_deleted=include_deleted)
                if c.get("id") in owned]

    def get_chat(self, cid: Any) -> dict[str, Any]:
        return self._store.get_chat(self._chat(cid))

    def create_chat(self, title: str = "New chat", project_id: Any = None) -> dict[str, Any]:
        if project_id is not None:
            project_id = self._project(project_id)
        chat = self._store.create_chat(title, project_id)
        self._registry.assign("chat", chat["id"], self.workspace_id)
        return chat

    def add_message(self, cid, role, content):
        return self._store.add_message(self._chat(cid), role, content)

    def rename_chat(self, cid, title):
        return self._store.rename_chat(self._chat(cid), title)

    def trash_chat(self, cid):
        return self._store.trash_chat(self._chat(cid))

    def restore_chat(self, cid):
        return self._store.restore_chat(self._chat(cid))

    def move_chat(self, cid, project_id=None):
        scoped_project = self._project(project_id) if project_id is not None else None
        return self._store.move_chat(self._chat(cid), scoped_project)

    def duplicate_chat(self, cid, title=None):
        clone = self._store.duplicate_chat(self._chat(cid), title)
        self._registry.assign("chat", clone["id"], self.workspace_id)
        return clone

    def purge_chat(self, cid):
        chat_id = self._chat(cid)
        result = self._store.purge_chat(chat_id)
        self._registry.release("chat", chat_id)
        return result

    def add_chat_note(self, cid, title, content):
        return self._store.add_chat_note(self._chat(cid), title, content)

    # ----------------------------------------------- whole-store operations
    def migrate_legacy_research_maps(self) -> int:
        """No-op in scoped mode; an administrator runs migration unscoped."""
        return 0

    def __getattr__(self, name: str):
        raise AttributeError(f"{name!r} is not available in a workspace-scoped store")
