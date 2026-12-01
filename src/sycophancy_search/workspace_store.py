"""Persistent local workspace store for projects, chats, searches and saved research."""
from __future__ import annotations
import json, os, tempfile, uuid, hashlib, re, shutil, zipfile, io
from functools import wraps
from filelock import FileLock
from pathlib import Path
from pathlib import PurePosixPath
from datetime import datetime, timezone
from typing import Any
import unicodedata, stat


def _now(): return datetime.now(timezone.utc).isoformat()
def _id(prefix): return f"{prefix}_{uuid.uuid4().hex[:12]}"

def _workspace_locked(fn):
    """Serialize read-modify-write operations across threads and local processes."""
    @wraps(fn)
    def wrapped(self, *args, **kwargs):
        with self._lock:
            return fn(self, *args, **kwargs)
    return wrapped


_BACKUP_MAX_ENTRIES = 5000
_BACKUP_MAX_BYTES = 500_000_000
_BACKUP_RESERVED_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


def _backup_stat_signature(info):
    """Metadata used to detect replacement or mutation during descriptor reads."""
    return (
        info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
        info.st_mtime_ns, info.st_ctime_ns,
        getattr(info, "st_uid", None), getattr(info, "st_gid", None),
    )


def _require_descriptor_backup_support():
    """Require the POSIX primitives needed for race-resistant workspace traversal."""
    if (
        os.name != "posix"
        or os.open not in getattr(os, "supports_dir_fd", set())
        or os.stat not in getattr(os, "supports_dir_fd", set())
        or os.stat not in getattr(os, "supports_follow_symlinks", set())
        or os.listdir not in getattr(os, "supports_fd", set())
        or not getattr(os, "O_NOFOLLOW", 0)
        or not getattr(os, "O_DIRECTORY", 0)
    ):
        raise RuntimeError(
            "Race-resistant workspace backup requires POSIX dir_fd, O_NOFOLLOW, "
            "O_DIRECTORY and descriptor-based listdir support"
        )


def _open_directory_chain_nofollow(path):
    """Open every component of an absolute directory path without following links."""
    _require_descriptor_backup_support()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    absolute = os.path.abspath(os.fspath(path))
    parts = Path(absolute).parts[1:]
    current_fd = os.open(os.sep, flags)
    try:
        for component in parts:
            before = os.stat(component, dir_fd=current_fd, follow_symlinks=False)
            if not stat.S_ISDIR(before.st_mode):
                raise ValueError("Workspace backup root contains a symlink or non-directory component")
            child_fd = os.open(component, flags, dir_fd=current_fd)
            try:
                opened = os.fstat(child_fd)
                if _backup_stat_signature(before) != _backup_stat_signature(opened):
                    raise ValueError("Workspace backup root changed while it was opened")
            except Exception:
                os.close(child_fd)
                raise
            os.close(current_fd)
            current_fd = child_fd
        return current_fd
    except Exception:
        os.close(current_fd)
        raise


def _validate_backup_component(component):
    if (
        not component
        or component in {".", ".."}
        or "\\" in component
        or any(ord(char) < 32 or char in '<>:"|?*' for char in component)
        or component.endswith((".", " "))
    ):
        raise ValueError("Workspace contains a non-portable backup path component")
    try:
        component.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise ValueError("Workspace contains a non-UTF-8 backup path component") from exc
    stem = component.split(".", 1)[0].rstrip(" .").casefold()
    if stem in _BACKUP_RESERVED_NAMES:
        raise ValueError("Workspace contains a reserved backup path component")


class WorkspaceStore:
    def __init__(self, directory="data/workspace"):
        self.root=Path(directory).absolute(); self.root.mkdir(parents=True,exist_ok=True)
        # Recursive OS-backed lock protects JSON read-modify-write cycles across app/API processes.
        self._lock=FileLock(str(self.root/".workspace.lock"), timeout=30)
        self.projects=self.root/"projects"; self.chats=self.root/"chats"; self.documents=self.root/"documents"; self.monitors=self.root/"monitors"
        self.projects.mkdir(exist_ok=True); self.chats.mkdir(exist_ok=True); self.documents.mkdir(exist_ok=True); self.monitors.mkdir(exist_ok=True)
    def _write(self,path:Path,data:dict):
        fd,tmp=tempfile.mkstemp(prefix=".workspace-",suffix=".tmp",dir=path.parent)
        try:
            with os.fdopen(fd,"w",encoding="utf-8") as f:
                json.dump(data,f,ensure_ascii=False,indent=2); f.flush(); os.fsync(f.fileno())
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
    def _read(self,path):
        with Path(path).open(encoding="utf-8") as f:return json.load(f)
    @staticmethod
    def _validate_id(value: str, prefix: str) -> str:
        """Accept only IDs generated by this store; never treat caller input as a path."""
        value = str(value or "")
        if not re.fullmatch(rf"{re.escape(prefix)}_[0-9a-f]{{12}}", value):
            raise ValueError(f"Invalid {prefix} identifier")
        return value
    @_workspace_locked
    def create_project(self,name,description=""):
        if not name.strip(): raise ValueError("Project name is required")
        p={"id":_id("project"),"name":name.strip(),"description":description.strip(),"created_at":_now(),"updated_at":_now(),"searches":[],"saved_items":[],"iasr_runs":[],"pri_runs":[],"artifacts":[],"events":[]}
        self._write(self.projects/f"{p['id']}.json",p); return p
    @_workspace_locked
    def list_projects(self):
        rows=[]
        for f in self.projects.glob("*.json"):
            try: rows.append(self._read(f))
            except (OSError,ValueError): continue
        return sorted(rows,key=lambda x:x.get("updated_at", ""),reverse=True)
    @_workspace_locked
    def get_project(self,pid):
        pid = self._validate_id(pid, "project")
        return self._read(self.projects/f"{pid}.json")
    @_workspace_locked
    def update_project(self,p):
        pid = self._validate_id(p.get("id"), "project")
        p["updated_at"]=_now(); self._write(self.projects/f"{pid}.json",p); return p
    @_workspace_locked
    def add_artifact(self,pid,artifact_type,title,payload,source_refs=None):
        p=self.get_project(pid); p.setdefault("artifacts",[])
        row={"id":_id("artifact"),"type":str(artifact_type),"title":str(title),"payload":payload,
             "source_refs":source_refs or [],"created_at":_now()}
        p["artifacts"].append(row)
        p.setdefault("events",[]).append({"type":"artifact_saved","artifact_id":row["id"],"at":_now()})
        self.update_project(p); return row
    @_workspace_locked
    def save_document(self, pid: str, filename: str, content: bytes, extraction: dict[str, Any], evidence_chunks: list[dict[str, Any]] | None = None):
        """Persist an uploaded PDF and its page-aware extraction under a project."""
        if not isinstance(content, bytes) or not content:
            raise ValueError("Document content must be non-empty bytes")
        pid = self._validate_id(pid, "project")
        self.get_project(pid)  # Verify the project before writing document bytes.
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename).name).strip("._") or "uploaded.pdf"
        digest = hashlib.sha256(content).hexdigest()
        folder = self.documents / pid
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{digest[:16]}_{safe_name}"
        if not target.exists():
            fd, tmp = tempfile.mkstemp(prefix=".document-", dir=folder)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(content); handle.flush(); os.fsync(handle.fileno())
                os.replace(tmp, target)
            finally:
                if os.path.exists(tmp): os.unlink(tmp)
        payload = {"file_name": safe_name, "sha256": digest, "stored_path": str(target.relative_to(self.root)),
                   "page_count": extraction.get("page_count", 0), "characters_extracted": extraction.get("characters_extracted", 0),
                   "pages": extraction.get("pages", []), "full_text": extraction.get("full_text", ""),
                   "ocr_pages": extraction.get("ocr_pages", []), "ocr_errors": extraction.get("ocr_errors", []),
                   "evidence_chunks": evidence_chunks or [], "review_status": "not_reviewed", "review_corrections": []}
        return self.add_artifact(pid, "source_document", safe_name, payload, source_refs=[digest])

    @_workspace_locked
    def update_artifact(self, pid: str, artifact_id: str, payload: dict[str, Any], *, event_type: str = "artifact_updated"):
        """Update an artefact while preserving an immutable prior-payload revision."""
        project = self.get_project(pid)
        for artifact in project.get("artifacts", []):
            if artifact.get("id") == artifact_id:
                artifact.setdefault("revisions", []).append({"saved_at": _now(), "payload": artifact.get("payload", {})})
                artifact["payload"] = payload
                artifact["updated_at"] = _now()
                project.setdefault("events", []).append({"type": event_type, "artifact_id": artifact_id, "at": _now()})
                self.update_project(project)
                return artifact
        raise KeyError(f"Artifact not found: {artifact_id}")

    @_workspace_locked
    def add_review_correction(self, pid: str, artifact_id: str, correction: dict[str, Any]):
        project = self.get_project(pid)
        artifact = next((x for x in project.get("artifacts", []) if x.get("id") == artifact_id), None)
        if artifact is None: raise KeyError(f"Artifact not found: {artifact_id}")
        payload = artifact.get("payload", {})
        payload.setdefault("review_corrections", []).append({**correction, "recorded_at": _now()})
        payload["review_status"] = "reviewed_with_corrections"
        return self.update_artifact(pid, artifact_id, payload, event_type="review_correction_added")

    @_workspace_locked
    def add_search(self,pid,query,result,pri=None,iasr=None):
        p=self.get_project(pid); row={"id":_id("search"),"query":query,"created_at":_now(),"result":result,"pri":pri,"iasr":iasr}
        p["searches"].append(row)
        if pri is not None:p["pri_runs"].append({"search_id":row["id"],"created_at":row["created_at"],"result":pri})
        if iasr is not None:p["iasr_runs"].append({"search_id":row["id"],"created_at":row["created_at"],"result":iasr})
        p["events"].append({"type":"search_saved","search_id":row["id"],"at":_now()}); self.update_project(p); return row
    @_workspace_locked
    def save_item(self,pid,item):
        p=self.get_project(pid); key=item.get("doi") or item.get("url") or item.get("title")
        if not any((x.get("doi") or x.get("url") or x.get("title"))==key for x in p["saved_items"]):
            item={**item,"id":_id("saved"),"saved_at":_now()}; p["saved_items"].append(item)
            p["events"].append({"type":"item_saved","item_id":item["id"],"at":_now()})
        self.update_project(p); return p
    @_workspace_locked
    def create_backup(self) -> bytes:
        """Create a portable ZIP using descriptor-anchored, no-follow traversal."""
        root_fd = _open_directory_chain_nofollow(self.root)
        root_before = _backup_stat_signature(os.fstat(root_fd))
        root_device = os.fstat(root_fd).st_dev
        buffer = io.BytesIO()
        seen_paths = set()
        file_count = 0
        total_bytes = 0
        directory_flags = (
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
        )
        file_flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)

        def add_directory(directory_fd: int, prefix: tuple[str, ...]) -> None:
            nonlocal file_count, total_bytes
            names = sorted(os.listdir(directory_fd))
            for name in names:
                _validate_backup_component(name)
                before = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
                relative_parts = prefix + (name,)
                relative_name = PurePosixPath(*relative_parts).as_posix()
                normalized_name = unicodedata.normalize("NFC", relative_name).casefold()
                if normalized_name in seen_paths:
                    raise ValueError("Workspace contains filesystem-colliding backup paths")
                seen_paths.add(normalized_name)

                if stat.S_ISLNK(before.st_mode):
                    raise ValueError(f"Workspace backup does not include symlinks: {relative_name}")
                if before.st_dev != root_device:
                    raise ValueError("Workspace backup does not cross filesystem boundaries")

                if stat.S_ISDIR(before.st_mode):
                    child_fd = os.open(name, directory_flags, dir_fd=directory_fd)
                    try:
                        opened = os.fstat(child_fd)
                        if _backup_stat_signature(before) != _backup_stat_signature(opened):
                            raise ValueError(f"Workspace directory changed while opening: {relative_name}")
                        add_directory(child_fd, relative_parts)
                        after_fd = os.fstat(child_fd)
                        after_name = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
                        if (
                            _backup_stat_signature(opened) != _backup_stat_signature(after_fd)
                            or _backup_stat_signature(opened) != _backup_stat_signature(after_name)
                        ):
                            raise ValueError(f"Workspace directory changed during backup: {relative_name}")
                    finally:
                        os.close(child_fd)
                    continue

                if not stat.S_ISREG(before.st_mode):
                    raise ValueError(f"Workspace backup rejects special filesystem entries: {relative_name}")
                if name == ".workspace.lock" or name.startswith(".workspace-"):
                    continue
                if before.st_nlink != 1:
                    raise ValueError(f"Workspace backup rejects hard-linked files: {relative_name}")
                if file_count >= _BACKUP_MAX_ENTRIES:
                    raise ValueError("Workspace backup contains too many files")
                if before.st_size > _BACKUP_MAX_BYTES - total_bytes:
                    raise ValueError("Workspace backup expands beyond the 500 MB limit")

                file_fd = os.open(name, file_flags, dir_fd=directory_fd)
                try:
                    opened = os.fstat(file_fd)
                    if (
                        not stat.S_ISREG(opened.st_mode)
                        or opened.st_nlink != 1
                        or _backup_stat_signature(before) != _backup_stat_signature(opened)
                    ):
                        raise ValueError(f"Workspace file changed while opening: {relative_name}")

                    bytes_read = 0
                    with archive.open(relative_name, "w") as archived_file:
                        while True:
                            chunk = os.read(file_fd, 1024 * 1024)
                            if not chunk:
                                break
                            bytes_read += len(chunk)
                            if bytes_read > opened.st_size or bytes_read > _BACKUP_MAX_BYTES - total_bytes:
                                raise ValueError(f"Workspace file grew during backup: {relative_name}")
                            archived_file.write(chunk)

                    after_fd = os.fstat(file_fd)
                    after_name = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
                    if (
                        bytes_read != opened.st_size
                        or _backup_stat_signature(opened) != _backup_stat_signature(after_fd)
                        or _backup_stat_signature(opened) != _backup_stat_signature(after_name)
                    ):
                        raise ValueError(f"Workspace file changed during backup: {relative_name}")
                    file_count += 1
                    total_bytes += bytes_read
                finally:
                    os.close(file_fd)

        try:
            with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                add_directory(root_fd, ())
                if _backup_stat_signature(os.fstat(root_fd)) != root_before:
                    raise ValueError("Workspace root changed during backup")
        finally:
            os.close(root_fd)
        return buffer.getvalue()

    @_workspace_locked
    def restore_backup(self, content: bytes, *, overwrite: bool = False) -> dict[str, Any]:
        """Safely restore a workspace ZIP, rejecting traversal, symlinks and oversized archives."""
        if not isinstance(content, bytes) or not content: raise ValueError("Backup must be non-empty bytes")
        written=[]; total=0
        allowed_roots={"projects", "chats", "documents", "monitors"}
        with zipfile.ZipFile(io.BytesIO(content), "r") as archive:
            members=archive.infolist()
            if len(members)>5000: raise ValueError("Backup contains too many entries")
            seen_paths=set()
            file_paths=set()
            normalized_paths=[]
            for member in members:
                if "\\" in member.filename:
                    raise ValueError("Backup paths must use portable forward slashes")
                name=PurePosixPath(member.filename)
                if name.is_absolute() or ".." in name.parts or not name.parts or name.parts[0] not in allowed_roots:
                    raise ValueError("Backup contains an unsafe or unsupported path")
                for component in name.parts:
                    stem=component.split(".",1)[0].rstrip(" .").casefold()
                    if ":" in component or component.endswith(("."," ")) or stem in {
                        "con","prn","aux","nul",*(f"com{i}" for i in range(1,10)),*(f"lpt{i}" for i in range(1,10)),
                    }:
                        raise ValueError("Backup contains a path that is not portable across supported filesystems")
                normalized=unicodedata.normalize("NFC",name.as_posix()).casefold()
                if normalized in seen_paths:
                    raise ValueError("Backup contains duplicate or filesystem-colliding paths")
                seen_paths.add(normalized)
                normalized_paths.append((name,normalized,member.is_dir()))
                if not member.is_dir(): file_paths.add(normalized)
                mode=(member.external_attr >> 16) & 0o170000
                if mode==0o120000: raise ValueError("Symbolic links are not permitted in backups")
                total += member.file_size
                if total>500_000_000: raise ValueError("Backup expands beyond the 500 MB limit")
            for name,normalized,is_directory in normalized_paths:
                if is_directory: continue
                parent=PurePosixPath()
                for component in name.parts[:-1]:
                    parent=parent/component
                    if unicodedata.normalize("NFC",parent.as_posix()).casefold() in file_paths:
                        raise ValueError("Backup contains a file/directory path conflict")
            # Check all destinations and parent components before restoring any member.
            root=self.root.resolve()
            for name,_,is_directory in normalized_paths:
                target=self.root.joinpath(*name.parts)
                resolved=target.resolve()
                if root not in resolved.parents and resolved!=root:
                    raise ValueError("Backup path escapes workspace root")
                if is_directory:
                    continue
                if target.exists() and overwrite and target.is_dir():
                    raise ValueError("Backup file conflicts with an existing directory")
                parent=target.parent
                while parent!=self.root and root in parent.resolve().parents:
                    if parent.exists() and not parent.is_dir():
                        raise ValueError("Backup parent conflicts with an existing file")
                    parent=parent.parent
            corrupt_member=archive.testzip()
            if corrupt_member is not None:
                raise ValueError(f"Backup member failed its CRC check: {corrupt_member}")
            for member in members:
                if member.is_dir(): continue
                target=(self.root / member.filename).resolve()
                if self.root.resolve() not in target.parents: raise ValueError("Backup path escapes workspace root")
                if target.exists() and not overwrite: continue
                target.parent.mkdir(parents=True, exist_ok=True)
                data=archive.read(member)
                fd,tmp=tempfile.mkstemp(prefix=".restore-",dir=target.parent)
                try:
                    with os.fdopen(fd,"wb") as handle: handle.write(data); handle.flush(); os.fsync(handle.fileno())
                    os.replace(tmp,target)
                finally:
                    if os.path.exists(tmp): os.unlink(tmp)
                written.append(member.filename)
        return {"restored_files":len(written),"skipped_existing":len(members)-len(written),"paths":written}

    @_workspace_locked
    def get_monitor_snapshot(self, monitor_id: str):
        path = self.monitors / (re.sub(r"[^A-Za-z0-9_-]", "_", monitor_id) + ".json")
        if not path.exists(): return None
        return self._read(path)

    @_workspace_locked
    def save_monitor_snapshot(self, monitor_id: str, records: list[dict[str, Any]]):
        """Persist a literature snapshot and return additions, changes and removals."""
        safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", monitor_id)
        path = self.monitors / (safe_id + ".json")
        previous = self._read(path) if path.exists() else {"records": {}}
        def record_id(row): return str(row.get("doi") or row.get("openalex_id") or row.get("id") or row.get("title") or "").strip().casefold()
        current = {record_id(row): row for row in records if record_id(row)}
        old = previous.get("records", {})
        added = [current[k] for k in sorted(current.keys() - old.keys())]
        removed = sorted(old.keys() - current.keys())
        changed = []
        fields = ("title", "abstract", "year", "publication_date", "is_retracted", "retraction_status", "updated_date")
        for key in sorted(current.keys() & old.keys()):
            before, after = old[key], current[key]
            diffs = {field: {"before": before.get(field), "after": after.get(field)} for field in fields if before.get(field) != after.get(field)}
            if diffs: changed.append({"record_id": key, "changes": diffs, "before": before, "after": after})
        snapshot = {"monitor_id": safe_id, "captured_at": _now(), "records": current}
        self._write(path, snapshot)
        return {"monitor_id": safe_id, "captured_at": snapshot["captured_at"], "new_records": added,
                "removed_record_ids": removed, "changed_records": changed,
                "retraction_or_correction_flags": [row for row in changed if row["after"].get("is_retracted") or row["after"].get("retraction_status")],
                "monitoring_mode": "user_triggered_provider_refresh_and_persisted_snapshot"}

    @_workspace_locked
    def create_chat(self,title="New chat",project_id=None):
        if project_id is not None:
            project_id = self._validate_id(project_id, "project")
            self.get_project(project_id)
        c={"id":_id("chat"),"title":title,"project_id":project_id,"created_at":_now(),"updated_at":_now(),"messages":[]}
        self._write(self.chats/f"{c['id']}.json",c); return c
    @_workspace_locked
    def list_chats(self):
        rows=[]
        for f in self.chats.glob("*.json"):
            try: rows.append(self._read(f))
            except (OSError,ValueError): continue
        return sorted(rows,key=lambda x:x.get("updated_at", ""),reverse=True)
    @_workspace_locked
    def get_chat(self,cid):
        cid = self._validate_id(cid, "chat")
        return self._read(self.chats/f"{cid}.json")
    @_workspace_locked
    def add_message(self,cid,role,content):
        c=self.get_chat(cid); c["messages"].append({"role":role,"content":content,"at":_now()})
        if len(c["messages"])==1 and role=="user":c["title"]=content[:52]
        c["updated_at"]=_now(); self._write(self.chats/f"{cid}.json",c); return c
