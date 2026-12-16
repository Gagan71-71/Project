"""Per-workspace export, deletion and retention.

* :func:`export_workspace` builds a ZIP of everything a workspace owns
  (projects with their searches, results and artefacts, chats, stored
  documents and research maps) plus a manifest with SHA-256 for each member.
  It is returned to the caller; nothing is kept server-side, so exports need
  no retention rule of their own.
* :func:`delete_workspace_data` permanently removes those files, releases the
  ownership records, revokes the workspace's sessions and marks the workspace
  deleted. It refuses to run unless the caller passes the workspace's exact
  name as confirmation.
* :func:`apply_retention` drops expired or revoked sessions and invites past
  their grace period and audit entries older than the audit retention period.

Backups made earlier with the whole-store backup still contain deleted data;
see docs/TESTER_ACCESS_AND_SECURITY.md.
"""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .accounts import AccessStore
from .audit import AuditLog
from .response_guard import scrub_payload
from .workspace_scope import ResourceRegistry

EXPORT_SCHEMA = "formidable-workspace-export-v1"


@dataclass(frozen=True)
class RetentionPolicy:
    session_record_days: int = 30     # keep ended session records this long, then drop
    invite_record_days: int = 30      # keep used/expired/revoked invites this long
    audit_days: int = 365             # keep audit entries this long


def _files_for(store: Any, registry: ResourceRegistry, workspace_id: str) -> list[tuple[str, Path]]:
    root = Path(store.root)
    out: list[tuple[str, Path]] = []
    for pid in sorted(registry.ids("project", workspace_id)):
        path = root / "projects" / f"{pid}.json"
        if path.is_file():
            out.append((f"projects/{pid}.json", path))
        monitor = root / "monitors" / f"project_{pid}.json"
        if monitor.is_file():
            out.append((f"monitors/project_{pid}.json", monitor))
        for folder in ("documents", "research_maps"):
            base = root / folder / pid
            if base.is_dir() and not base.is_symlink():
                for item in sorted(base.rglob("*")):
                    if item.is_file() and not item.is_symlink():
                        out.append((f"{folder}/{pid}/{item.relative_to(base).as_posix()}", item))
    for cid in sorted(registry.ids("chat", workspace_id)):
        path = root / "chats" / f"{cid}.json"
        if path.is_file():
            out.append((f"chats/{cid}.json", path))
    return out


def export_workspace(store: Any, registry: ResourceRegistry, workspace_id: str, *,
                     now: datetime | None = None, scrub: bool = True) -> bytes:
    """ZIP bytes of one workspace's data with a checksummed manifest.

    With ``scrub`` (default) every JSON member passes through the response
    secret scrubber, so a configured credential pasted into a project never
    leaves in an export. Uploaded documents are exported byte for byte.
    """
    workspace = registry.access.get_workspace(workspace_id)
    members = []
    buffer = io.BytesIO()
    with store._lock, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for arcname, path in _files_for(store, registry, workspace_id):
            data = path.read_bytes()
            if scrub and arcname.endswith(".json"):
                data = json.dumps(scrub_payload(json.loads(data)), ensure_ascii=False, indent=2).encode("utf-8")
            archive.writestr(arcname, data)
            members.append({"path": arcname, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        manifest = {"schema": EXPORT_SCHEMA, "workspace": {"id": workspace["id"], "name": workspace["name"]},
                    "exported_at": (now or datetime.now(timezone.utc)).isoformat(), "members": members,
                    "note": "Contains research data only. No accounts, sessions, invites, audit log or credentials."}
        archive.writestr("manifest.json", json.dumps(manifest, indent=2, sort_keys=True))
    return buffer.getvalue()


def delete_workspace_data(store: Any, registry: ResourceRegistry, workspace_id: str, *,
                          confirm_name: str) -> dict[str, Any]:
    access: AccessStore = registry.access
    workspace = access.get_workspace(workspace_id)
    if confirm_name != workspace["name"]:
        raise ValueError("Confirmation does not match the workspace name; nothing was deleted.")
    root = Path(store.root)
    removed = {"projects": 0, "chats": 0, "document_folders": 0, "map_folders": 0, "monitors": 0}
    with store._lock:
        for pid in registry.ids("project", workspace_id):
            path = root / "projects" / f"{pid}.json"
            if path.is_file():
                path.unlink()
                removed["projects"] += 1
            monitor = root / "monitors" / f"project_{pid}.json"
            if monitor.is_file():
                monitor.unlink()
                removed["monitors"] += 1
            for folder, counter in (("documents", "document_folders"), ("research_maps", "map_folders")):
                target = root / folder / pid
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
                    removed[counter] += 1
        for cid in registry.ids("chat", workspace_id):
            path = root / "chats" / f"{cid}.json"
            if path.is_file():
                path.unlink()
                removed["chats"] += 1
    now = access.clock()
    with access.transaction() as data:
        data["resources"] = {k: v for k, v in data["resources"].items() if v != workspace_id}
        for session in data["sessions"].values():
            if session["workspace_id"] == workspace_id and not session["revoked_at"]:
                session["revoked_at"] = now.isoformat()
                session["revoked_reason"] = "workspace_deleted"
        for invite in data["invites"].values():
            if invite["workspace_id"] == workspace_id and not (invite["used_at"] or invite["revoked_at"]):
                invite["revoked_at"] = now.isoformat()
        for user in data["users"].values():
            if workspace_id in user["workspaces"]:
                user["workspaces"].remove(workspace_id)
        data["workspaces"][workspace_id]["status"] = "deleted"
        data["workspaces"][workspace_id]["deleted_at"] = now.isoformat()
    return removed


def apply_retention(access: AccessStore, audit: AuditLog | None, *, policy: RetentionPolicy | None = None,
                    now: datetime | None = None) -> dict[str, int]:
    policy = policy or RetentionPolicy()
    now = now or access.clock()
    session_cutoff = now - timedelta(days=policy.session_record_days)
    invite_cutoff = now - timedelta(days=policy.invite_record_days)

    def ended(session: dict[str, Any]) -> datetime | None:
        if session.get("revoked_at"):
            return datetime.fromisoformat(session["revoked_at"])
        expires = datetime.fromisoformat(session["expires_at"])
        return expires if expires <= now else None

    with access.transaction() as data:
        before_s, before_i = len(data["sessions"]), len(data["invites"])
        data["sessions"] = {k: s for k, s in data["sessions"].items()
                            if not ((ended(s) or now) < session_cutoff)}
        data["invites"] = {k: i for k, i in data["invites"].items()
                           if not (datetime.fromisoformat(i["used_at"] or i["revoked_at"] or i["expires_at"]) < invite_cutoff)}
        result = {"sessions_removed": before_s - len(data["sessions"]),
                  "invites_removed": before_i - len(data["invites"])}
    result["audit_entries_removed"] = audit.purge_before(now - timedelta(days=policy.audit_days)) if audit else 0
    return result
