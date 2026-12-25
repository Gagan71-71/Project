"""Persistent local workspace store for projects, chats, searches and saved research."""
from __future__ import annotations
import json, os, tempfile, uuid, hashlib, re, shutil, zipfile, io, errno, zlib, lzma
from functools import wraps
from filelock import FileLock, Timeout
from pathlib import Path
from pathlib import PurePosixPath
from datetime import datetime, timezone
from typing import Any
import unicodedata, stat
from .deliverables import DELIVERABLES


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
    dir_fd_functions = (
        os.open, os.stat, os.mkdir, os.rename, os.unlink, os.link,
    )
    if (
        os.name != "posix"
        or any(function not in getattr(os, "supports_dir_fd", set()) for function in dir_fd_functions)
        or os.stat not in getattr(os, "supports_follow_symlinks", set())
        or os.link not in getattr(os, "supports_follow_symlinks", set())
        or os.listdir not in getattr(os, "supports_fd", set())
        or not getattr(os, "O_NOFOLLOW", 0)
        or not getattr(os, "O_DIRECTORY", 0)
    ):
        raise RuntimeError(
            "Race-resistant workspace backup/restore requires POSIX dir_fd, O_NOFOLLOW, "
            "O_DIRECTORY, descriptor-based listdir, and descriptor-relative rename/unlink/link support"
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


def _restore_identity(info):
    """Return the stable filesystem identity used for rollback authorization."""
    return (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))


_RESTORE_MARKER_RE = re.compile(r"\.workspace-restore-[0-9a-f]{32}\.txn\Z")
_RESTORE_STAGE_RE = re.compile(r"\.workspace-restore-stage-[0-9a-f]{32}\Z")
_RESTORE_BACKUP_RE = re.compile(r"\.workspace-restore-backup-[0-9a-f]{32}\Z")
_RESTORE_JOURNAL_LIMIT = 16 * 1024 * 1024
# Top-level workspace directories a backup may restore into (and therefore the
# only roots a recovery journal entry may name).
_RESTORE_ALLOWED_ROOTS = frozenset({"projects", "chats", "documents", "monitors", "research_maps", "datasets"})


# Restore journal format (schema 2): an append-only JSON-lines file.
#
#   line 1  {"schema_version":2,"created_at":...,"overwrite":...,"members":[...]}
#   then    {"op":"entry","entry":{path,temporary,backup,new_identity:null,backup_identity}}
#           {"op":"staged","index":i,"new_identity":[dev,ino,mode]}
#           {"op":"commit"}
#
# Every record is appended and fsynced *before* the filesystem mutation it
# describes, so an unterminated final line can only be a record whose mutation
# never started and is ignored. Appending keeps a restore O(members) in journal
# I/O (rewriting a whole JSON document per step was quadratic: ~60 s for a
# 5,000-member restore). The header is created atomically via a private
# temporary + rename, so a crash can never leave a marker without a header.
_RESTORE_JOURNAL_HEADER_FIELDS = frozenset({"schema_version", "created_at", "overwrite", "members"})


def _restore_journal_line(record):
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii") + b"\n"


def _check_private_restore_journal(info, root_device):
    if (
        not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
        or info.st_dev != root_device or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) & 0o077
    ):
        raise ValueError("Workspace restore journal failed filesystem integrity checks")


def _write_all(fd, payload, message):
    view = memoryview(payload)
    while view:
        count = os.write(fd, view)
        if count <= 0:
            raise OSError(message)
        view = view[count:]


def _create_restore_journal(root_fd, marker, header):
    """Durably create a journal containing only its header, before any mutation."""
    payload = _restore_journal_line(header)
    if len(payload) > _RESTORE_JOURNAL_LIMIT:
        raise ValueError("Workspace restore journal exceeds its size limit")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    temp = ".workspace-journal-" + uuid.uuid4().hex + ".tmp"
    fd = os.open(temp, flags, 0o600, dir_fd=root_fd)
    try:
        try:
            _write_all(fd, payload, "Short write creating restore journal")
            os.fsync(fd)
        finally:
            os.close(fd)
        os.rename(temp, marker, src_dir_fd=root_fd, dst_dir_fd=root_fd)
        os.fsync(root_fd)
    except Exception:
        for name in (temp, marker):
            try:
                os.unlink(name, dir_fd=root_fd)
            except OSError:
                pass
        try:
            os.fsync(root_fd)
        except OSError:
            pass
        raise


def _append_restore_journal(root_fd, marker, record):
    """Append one record and fsync it; on an in-process failure, cut the torn tail."""
    payload = _restore_journal_line(record)
    fd = os.open(
        marker, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
        dir_fd=root_fd,
    )
    try:
        info = os.fstat(fd)
        _check_private_restore_journal(info, os.fstat(root_fd).st_dev)
        current = os.stat(marker, dir_fd=root_fd, follow_symlinks=False)
        if _restore_identity(current) != _restore_identity(info):
            raise ValueError("Workspace restore journal changed during update")
        if info.st_size + len(payload) > _RESTORE_JOURNAL_LIMIT:
            raise ValueError("Workspace restore journal exceeds its size limit")
        try:
            _write_all(fd, payload, "Short write updating restore journal")
            os.fsync(fd)
        except Exception:
            try:
                os.ftruncate(fd, info.st_size)
                os.fsync(fd)
            except OSError:
                pass
            raise
    finally:
        os.close(fd)


def _read_restore_journal(root_fd, marker, root_device):
    if not _RESTORE_MARKER_RE.fullmatch(marker):
        raise ValueError("Workspace contains an invalid or legacy restore recovery marker")
    fd = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0), dir_fd=root_fd)
    try:
        info = os.fstat(fd)
        _check_private_restore_journal(info, root_device)
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, min(65536, _RESTORE_JOURNAL_LIMIT + 1 - total))
            if not chunk:
                break
            total += len(chunk)
            if total > _RESTORE_JOURNAL_LIMIT:
                raise ValueError("Workspace restore journal exceeds its size limit")
            chunks.append(chunk)
        after = os.stat(marker, dir_fd=root_fd, follow_symlinks=False)
        if _restore_identity(after) != _restore_identity(info) or after.st_nlink != 1:
            raise ValueError("Workspace restore journal changed while being read")
    finally:
        os.close(fd)

    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Workspace restore journal contains duplicate JSON keys")
            result[key] = value
        return result

    def reject_constant(value):
        raise ValueError("Workspace restore journal contains a non-finite number")

    lines = b"".join(chunks).split(b"\n")
    lines.pop()  # unterminated tail: a record whose mutation never began
    if not lines:
        raise ValueError((
            "Workspace restore journal has no complete header (a legacy schema-1 "
            "marker or a damaged journal); manual recovery is required"
        ))
    try:
        records = [
            json.loads(line.decode("utf-8"), object_pairs_hook=unique_pairs, parse_constant=reject_constant)
            for line in lines
        ]
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("Workspace restore journal is malformed; manual recovery is required") from exc

    header = records[0]
    if not isinstance(header, dict) or set(header) != _RESTORE_JOURNAL_HEADER_FIELDS:
        raise ValueError("Workspace restore journal schema is invalid; manual recovery is required")
    entries, state = [], "in_progress"
    for record in records[1:]:
        op = record.get("op") if isinstance(record, dict) else None
        if state == "committed":
            raise ValueError("Workspace restore journal has records after commit; manual recovery is required")
        if op == "entry" and set(record) == {"op", "entry"}:
            entry = record["entry"]
            if not isinstance(entry, dict) or entry.get("new_identity", 0) is not None:
                raise ValueError("Workspace restore journal entry schema is invalid")
            if len(entries) >= _BACKUP_MAX_ENTRIES:
                raise ValueError("Workspace restore journal schema is invalid; manual recovery is required")
            entries.append(dict(entry))
        elif op == "staged" and set(record) == {"op", "index", "new_identity"}:
            index = record["index"]
            if (
                type(index) is not int or not 0 <= index < len(entries)
                or entries[index].get("new_identity") is not None
                or record["new_identity"] is None
            ):
                raise ValueError("Workspace restore journal staging record is invalid")
            entries[index]["new_identity"] = record["new_identity"]
        elif op == "commit" and set(record) == {"op"}:
            state = "committed"
        else:
            raise ValueError("Workspace restore journal record is invalid; manual recovery is required")
    journal = {**header, "state": state, "entries": entries}

    if (
        not isinstance(journal, dict)
        or set(journal) != {"schema_version", "created_at", "overwrite", "members", "state", "entries"}
        or type(journal.get("schema_version")) is not int
        or journal["schema_version"] != 2
        or not isinstance(journal.get("state"), str)
        or journal["state"] not in {"in_progress", "committed"}
        or type(journal.get("overwrite")) is not bool
        or not isinstance(journal.get("created_at"), str)
        or not isinstance(journal.get("members"), list)
        or len(journal["members"]) > _BACKUP_MAX_ENTRIES
        or any(not isinstance(m, str) or len(m) > 4096 for m in journal["members"])
        or not isinstance(journal.get("entries"), list)
        or len(journal["entries"]) > _BACKUP_MAX_ENTRIES
    ):
        raise ValueError("Workspace restore journal schema is invalid; manual recovery is required")

    seen_paths, seen_names = set(), set()
    allowed_roots = _RESTORE_ALLOWED_ROOTS
    for entry in journal["entries"]:
        if not isinstance(entry, dict) or set(entry) != {
            "path", "temporary", "backup", "new_identity", "backup_identity"
        }:
            raise ValueError("Workspace restore journal entry schema is invalid")
        path = entry["path"]
        if (
            not isinstance(path, list) or len(path) < 2 or len(path) > 64
            or any(not isinstance(part, str) or len(part) > 255 for part in path)
            or path[0] not in allowed_roots
        ):
            raise ValueError("Workspace restore journal contains an unsafe path")
        for part in path:
            _validate_backup_component(part)
        key = tuple(unicodedata.normalize("NFC", part).casefold() for part in path)
        if key in seen_paths:
            raise ValueError("Workspace restore journal contains duplicate paths")
        seen_paths.add(key)
        temp, backup = entry["temporary"], entry["backup"]
        if not isinstance(temp, str) or not _RESTORE_STAGE_RE.fullmatch(temp) or temp in seen_names:
            raise ValueError("Workspace restore journal contains an invalid staging name")
        seen_names.add(temp)
        if backup is not None:
            if not isinstance(backup, str) or not _RESTORE_BACKUP_RE.fullmatch(backup) or backup in seen_names:
                raise ValueError("Workspace restore journal contains an invalid backup name")
            seen_names.add(backup)
        for field in ("new_identity", "backup_identity"):
            value = entry[field]
            if value is not None and (
                not isinstance(value, list) or len(value) != 3
                or any(type(part) is not int or part < 0 for part in value)
                or value[0] != root_device or value[2] != stat.S_IFREG
            ):
                raise ValueError("Workspace restore journal contains an invalid file identity")
        if (backup is None) != (entry["backup_identity"] is None):
            raise ValueError("Workspace restore journal backup metadata is inconsistent")
        if journal["state"] == "committed" and entry["new_identity"] is None:
            raise ValueError("Committed restore journal has an incomplete entry")
    return journal


def _restore_stat_optional(parent_fd, name, root_device):
    try:
        info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_dev != root_device or info.st_nlink not in {1, 2}:
        raise ValueError("Workspace recovery encountered a linked or unsupported file")
    return info


def _recover_restore_journal(root_fd, workspace_root, marker):
    root_device = os.fstat(root_fd).st_dev
    journal = _read_restore_journal(root_fd, marker, root_device)
    committed = journal["state"] == "committed"
    entries = journal["entries"] if committed else reversed(journal["entries"])
    for entry in entries:
        parts = entry["path"]
        parent_parts, target_name = parts[:-1], parts[-1]
        temp_name, backup_name = entry["temporary"], entry["backup"]
        new_id = tuple(entry["new_identity"]) if entry["new_identity"] is not None else None
        backup_id = tuple(entry["backup_identity"]) if entry["backup_identity"] is not None else None
        parent_fd = _open_restore_directory_chain(root_fd, parent_parts, root_device, create=False)
        if parent_fd is None:
            if not committed and new_id is None and backup_id is None:
                continue
            raise ValueError("Workspace recovery parent is missing; marker preserved")
        try:
            _assert_restore_directory_attached(workspace_root, root_fd, parent_parts, parent_fd, root_device)
            target = _restore_stat_optional(parent_fd, target_name, root_device)
            staged = _restore_stat_optional(parent_fd, temp_name, root_device)
            backup = _restore_stat_optional(parent_fd, backup_name, root_device) if backup_name else None

            if committed:
                if target is None or new_id is None or _restore_identity(target) != new_id:
                    raise ValueError("Committed restore target is missing or changed; marker preserved")
                if staged is not None:
                    if _restore_identity(staged) != new_id:
                        raise ValueError("Restore staging identity changed; marker preserved")
                    os.unlink(temp_name, dir_fd=parent_fd)
                if backup is not None:
                    if backup_id is None or _restore_identity(backup) != backup_id:
                        raise ValueError("Restore backup identity changed; marker preserved")
                    os.unlink(backup_name, dir_fd=parent_fd)
                os.fsync(parent_fd)
                continue

            if target is not None:
                target_id = _restore_identity(target)
                if new_id is not None and target_id == new_id:
                    os.unlink(target_name, dir_fd=parent_fd)
                    target = None
                elif backup_id is not None and target_id == backup_id:
                    pass
                else:
                    raise ValueError("Workspace recovery refused an unexpected destination; marker preserved")

            if staged is not None:
                if new_id is not None:
                    if _restore_identity(staged) != new_id:
                        raise ValueError("Restore staging identity changed; marker preserved")
                elif (
                    staged.st_nlink != 1 or staged.st_uid != os.getuid()
                    or stat.S_IMODE(staged.st_mode) & 0o077
                ):
                    raise ValueError("Unrecorded restore staging file is unsafe; marker preserved")
                os.unlink(temp_name, dir_fd=parent_fd)

            if backup_name is not None:
                if backup is not None:
                    if backup_id is None or _restore_identity(backup) != backup_id:
                        raise ValueError("Restore backup identity changed; marker preserved")
                    if target is None:
                        os.link(backup_name, target_name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd, follow_symlinks=False)
                        restored = _restore_stat_optional(parent_fd, target_name, root_device)
                        if restored is None or _restore_identity(restored) != backup_id or restored.st_nlink != 2:
                            raise ValueError("Workspace recovery could not restore original file")
                        os.unlink(backup_name, dir_fd=parent_fd)
                        restored = _restore_stat_optional(parent_fd, target_name, root_device)
                        if restored is None or _restore_identity(restored) != backup_id or restored.st_nlink != 1:
                            raise ValueError("Workspace recovery did not finalize original file")
                        target = restored
                    elif _restore_identity(target) == backup_id:
                        os.unlink(backup_name, dir_fd=parent_fd)
                    else:
                        raise ValueError("Workspace recovery cannot overwrite an unexpected destination")
                elif backup_id is not None and (target is None or _restore_identity(target) != backup_id):
                    raise ValueError("Workspace recovery cannot find original file; marker preserved")
            elif backup_id is not None:
                raise ValueError("Workspace recovery backup metadata is inconsistent")

            if backup_name is None and target is not None:
                raise ValueError("Workspace recovery found an unexpected new destination; marker preserved")
            os.fsync(parent_fd)
        finally:
            os.close(parent_fd)
    os.fsync(root_fd)
    os.unlink(marker, dir_fd=root_fd)
    os.fsync(root_fd)


def _recover_incomplete_restore_transactions(root_fd, workspace_root):
    names = os.listdir(root_fd)
    markers = [name for name in names if name.startswith(".workspace-restore-")]
    if len(markers) > 1:
        raise ValueError("Workspace contains multiple incomplete restore transactions; manual recovery is required")
    if markers:
        marker = markers[0]
        if not _RESTORE_MARKER_RE.fullmatch(marker):
            raise ValueError("Workspace contains an incomplete restore transaction with an invalid or legacy marker")
        _recover_restore_journal(root_fd, workspace_root, marker)
    for name in os.listdir(root_fd):
        if name.startswith(".workspace-journal-") and name.endswith(".tmp"):
            info = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
            if (
                not stat.S_ISREG(info.st_mode) or info.st_dev != os.fstat(root_fd).st_dev
                or info.st_nlink != 1 or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) & 0o077
            ):
                raise ValueError("Unsafe restore journal temporary; manual recovery is required")
            os.unlink(name, dir_fd=root_fd)
    os.fsync(root_fd)


def _open_restore_directory_chain(
    root_fd, components, root_device, *, create, created_directories=None
):
    """Open a destination directory chain relative to root_fd without following links.

    When creating directories, record each new directory's relative path and inode
    identity immediately so a later write failure can remove only directories
    created by this restore.
    """
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    current_fd = os.dup(root_fd)
    prefix = []
    try:
        for component in components:
            created = False
            try:
                before = os.stat(component, dir_fd=current_fd, follow_symlinks=False)
            except FileNotFoundError:
                if not create:
                    os.close(current_fd)
                    current_fd = None
                    return None
                try:
                    os.mkdir(component, 0o700, dir_fd=current_fd)
                    created = True
                except FileExistsError:
                    pass
                if created and created_directories is not None:
                    created_directories.append((tuple(prefix + [component]), None))
                before = os.stat(component, dir_fd=current_fd, follow_symlinks=False)
                if created:
                    if created_directories is not None:
                        created_directories[-1] = (
                            tuple(prefix + [component]), _restore_identity(before)
                        )
                    os.fsync(current_fd)

            if stat.S_ISLNK(before.st_mode):
                raise ValueError("Workspace restore path contains a symlink")
            if not stat.S_ISDIR(before.st_mode):
                raise ValueError("Workspace restore parent conflicts with an existing non-directory")
            if before.st_dev != root_device:
                raise ValueError("Workspace restore path crosses a mount boundary")

            try:
                child_fd = os.open(component, flags, dir_fd=current_fd)
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise ValueError("Workspace restore path contains a symlink") from None
                if exc.errno == errno.ENOTDIR:
                    try:
                        raced_entry = os.stat(component, dir_fd=current_fd, follow_symlinks=False)
                    except FileNotFoundError:
                        raise ValueError("Workspace restore directory changed or was removed") from None
                    if stat.S_ISLNK(raced_entry.st_mode):
                        raise ValueError("Workspace restore path contains a symlink") from None
                    if not stat.S_ISDIR(raced_entry.st_mode):
                        raise ValueError("Workspace restore parent conflicts with an existing non-directory") from None
                    raise ValueError("Workspace restore directory changed while it was opened") from None
                if exc.errno == errno.ENOENT:
                    raise ValueError("Workspace restore directory changed or was removed") from None
                raise

            try:
                opened = os.fstat(child_fd)
                after_name = os.stat(component, dir_fd=current_fd, follow_symlinks=False)
                if (
                    not stat.S_ISDIR(opened.st_mode)
                    or opened.st_dev != root_device
                    or _backup_stat_signature(before) != _backup_stat_signature(opened)
                    or _backup_stat_signature(opened) != _backup_stat_signature(after_name)
                ):
                    raise ValueError("Workspace restore directory changed while it was opened")
            except Exception:
                os.close(child_fd)
                raise

            os.close(current_fd)
            current_fd = child_fd
            prefix.append(component)
        return current_fd
    except Exception:
        if current_fd is not None:
            os.close(current_fd)
        raise


def _assert_restore_directory_attached(workspace_root, root_fd, components, directory_fd, root_device):
    """Confirm an opened destination directory is still reachable through the workspace path."""
    current_root_fd = _open_directory_chain_nofollow(workspace_root)
    try:
        original_root = os.fstat(root_fd)
        current_root = os.fstat(current_root_fd)
        if (original_root.st_dev, original_root.st_ino) != (current_root.st_dev, current_root.st_ino):
            raise ValueError("Workspace root changed during restore")
    finally:
        os.close(current_root_fd)

    current_directory_fd = _open_restore_directory_chain(
        root_fd, components, root_device, create=False
    )
    if current_directory_fd is None:
        raise ValueError("Workspace restore destination directory was detached")
    try:
        original_directory = os.fstat(directory_fd)
        current_directory = os.fstat(current_directory_fd)
        if (original_directory.st_dev, original_directory.st_ino) != (
            current_directory.st_dev, current_directory.st_ino
        ):
            raise ValueError("Workspace restore destination directory was replaced")
    finally:
        os.close(current_directory_fd)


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


def _iter_verified_backup_member_chunks(archive, member):
    """Yield ZIP member chunks while normalizing corrupt archive read failures."""
    try:
        with archive.open(member, "r") as input_file:
            while True:
                chunk = input_file.read(1024 * 1024)
                if not chunk:
                    break
                yield chunk
    except zipfile.BadZipFile as exc:
        if "CRC" in str(exc).upper():
            raise ValueError(f"Backup member failed CRC check: {member.filename}") from exc
        raise ValueError(f"Backup member is corrupt: {member.filename}") from exc
    except (EOFError, NotImplementedError, RuntimeError, OSError, zlib.error, lzma.LZMAError) as exc:
        raise ValueError(
            f"Backup member is truncated, encrypted, or uses unsupported compression: {member.filename}"
        ) from exc


class WorkspaceStore:
    def __init__(self, directory="data/workspace"):
        self.root=Path(directory).absolute(); self.root.mkdir(parents=True,exist_ok=True)
        # Recursive OS-backed lock protects JSON read-modify-write cycles across app/API processes.
        self._lock=FileLock(str(self.root/".workspace.lock"), timeout=30)
        self.projects=self.root/"projects"; self.chats=self.root/"chats"; self.documents=self.root/"documents"; self.monitors=self.root/"monitors"
        self.projects.mkdir(exist_ok=True); self.chats.mkdir(exist_ok=True); self.documents.mkdir(exist_ok=True); self.monitors.mkdir(exist_ok=True)
        # Recover a restore that was interrupted by a crash or power loss, using
        # its durable journal, before this store is used. Recovery never blocks
        # construction: when it cannot prove a safe outcome (or another process
        # holds the workspace lock, e.g. a restore in progress) the journal and
        # every file it names are preserved, the reason is kept in
        # ``restore_recovery_error``, and backup/restore keep failing closed.
        self.restore_recovery_error = None
        try:
            _require_descriptor_backup_support()
        except RuntimeError:
            pass
        else:
            try:
                with self._lock.acquire(timeout=0):
                    self._recover_restore_transactions()
            except Timeout:
                pass
            except (ValueError, OSError) as exc:
                self.restore_recovery_error = str(exc)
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

    def _recover_restore_transactions(self):
        """Recover a prior interrupted restore before exposing workspace operations.

        Caller must hold the workspace lock. Raises (fail closed, journal kept)
        when the journal or the files it names cannot be reconciled safely.
        """
        root_fd = _open_directory_chain_nofollow(self.root)
        try:
            _recover_incomplete_restore_transactions(root_fd, self.root)
        except (ValueError, OSError) as exc:
            self.restore_recovery_error = str(exc)
            raise
        finally:
            os.close(root_fd)
        self.restore_recovery_error = None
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
        normalized_name = unicodedata.normalize("NFC", name.strip()).casefold()
        if any(
            unicodedata.normalize("NFC", str(existing.get("name", "")).strip()).casefold() == normalized_name
            for existing in self.list_projects()
        ):
            raise ValueError("A project with this name already exists. Choose a different name.")
        p={"id":_id("project"),"name":name.strip(),"description":description.strip(),"created_at":_now(),"updated_at":_now(),"searches":[],"saved_items":[],"iasr_runs":[],"pri_runs":[],"artifacts":[],"events":[]}
        self._write(self.projects/f"{p['id']}.json",p); return p
    @_workspace_locked
    def list_projects(self, *, include_deleted=False):
        rows=[]
        for f in self.projects.glob("*.json"):
            try:
                row=self._read(f)
                if include_deleted or not row.get("deleted_at"):
                    rows.append(row)
            except (OSError,ValueError): continue
        return sorted(rows,key=lambda x:x.get("updated_at", ""),reverse=True)

    @_workspace_locked
    def rename_project(self, pid, name):
        name=str(name or "").strip()
        if not name: raise ValueError("Project name is required")
        project=self.get_project(pid)
        normalized=unicodedata.normalize("NFC",name).casefold()
        if any(x["id"]!=pid and unicodedata.normalize("NFC",str(x.get("name","")).strip()).casefold()==normalized
               for x in self.list_projects()):
            raise ValueError("A project with this name already exists.")
        project["name"]=name
        project.setdefault("events",[]).append({"type":"project_renamed","at":_now()})
        return self.update_project(project)

    @_workspace_locked
    def trash_project(self, pid):
        project=self.get_project(pid)
        if project.get("deleted_at"): return project
        project["deleted_at"]=_now()
        project.setdefault("events",[]).append({"type":"project_trashed","at":project["deleted_at"]})
        self.update_project(project)
        for chat in self.list_chats(project_id=pid, include_deleted=True):
            if not chat.get("deleted_at"):
                chat["deleted_at"]=project["deleted_at"]
                chat["deleted_with_project_id"]=pid
                chat["updated_at"]=_now()
                self._write(self.chats/f"{chat['id']}.json",chat)
        return project

    @_workspace_locked
    def restore_project(self, pid):
        project=self.get_project(pid)
        project.pop("deleted_at",None)
        project.setdefault("events",[]).append({"type":"project_restored","at":_now()})
        self.update_project(project)
        for chat in self.list_chats(project_id=pid, include_deleted=True):
            if chat.get("deleted_with_project_id")==pid:
                chat.pop("deleted_at",None)
                chat.pop("deleted_with_project_id",None)
                chat["updated_at"]=_now()
                self._write(self.chats/f"{chat['id']}.json",chat)
        return project

    @_workspace_locked
    def duplicate_project(self, pid, name=None):
        source=self.get_project(pid)
        new_id=_id("project")
        clone=json.loads(json.dumps(source,ensure_ascii=False,default=str))
        clone.update({"id":new_id,"name":str(name or (source.get("name","Project")+" copy")).strip(),
                      "created_at":_now(),"updated_at":_now()})
        clone.pop("deleted_at",None)
        if not clone["name"]: raise ValueError("Project name is required")
        if any(x["name"].casefold()==clone["name"].casefold() for x in self.list_projects()):
            raise ValueError("A project with this name already exists.")
        copied=[]
        try:
            for root_name in ("documents","research_maps"):
                source_dir=self.root/root_name/pid
                target_dir=self.root/root_name/new_id
                if not source_dir.exists(): continue
                if source_dir.is_symlink() or any(path.is_symlink() for path in source_dir.rglob("*")):
                    raise ValueError("Project assets contain a symlink and cannot be duplicated safely.")
                target_dir.parent.mkdir(parents=True,exist_ok=True)
                shutil.copytree(source_dir,target_dir)
                copied.append(target_dir)
            for artifact in clone.get("artifacts",[]):
                payload=artifact.get("payload") or {}
                stored=payload.get("stored_path")
                if stored:
                    old=f"documents/{pid}/"
                    if str(stored).startswith(old):
                        payload["stored_path"]="documents/"+new_id+"/"+str(stored)[len(old):]
            clone.setdefault("events",[]).append({"type":"project_duplicated","source_project_id":pid,"at":_now()})
            self._write(self.projects/f"{new_id}.json",clone)
            return clone
        except Exception:
            for path in copied:
                shutil.rmtree(path,ignore_errors=True)
            raise

    @_workspace_locked
    def list_trash(self):
        items=[]
        for project in self.list_projects(include_deleted=True):
            if project.get("deleted_at"):
                items.append({"kind":"project","id":project["id"],"title":project.get("name","Project"),
                              "deleted_at":project["deleted_at"],"project_id":project["id"]})
        for chat in self.list_chats(include_deleted=True):
            if chat.get("deleted_at") and not chat.get("deleted_with_project_id"):
                items.append({"kind":"chat","id":chat["id"],"title":chat.get("title","Chat"),
                              "deleted_at":chat["deleted_at"],"project_id":chat.get("project_id")})
        return sorted(items,key=lambda x:x["deleted_at"],reverse=True)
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
    def read_document_bytes(self, pid: str, artifact_id: str) -> tuple[str, bytes]:
        """Return (file name, bytes) of a PDF saved in this project, so it need not be re-uploaded.

        Fails closed: the artefact must be a ``source_document`` of this project,
        its stored file must sit directly inside this project's document folder
        (no symlinks, no traversal), and its bytes must still match the SHA-256
        recorded when it was saved.
        """
        pid = self._validate_id(pid, "project")
        project = self.get_project(pid)
        artifact = next((a for a in project.get("artifacts", [])
                         if a.get("id") == artifact_id and a.get("type") == "source_document"), None)
        if artifact is None:
            raise KeyError("Saved document not found in this project")
        payload = artifact.get("payload") or {}
        folder = (self.documents / pid).resolve()
        relative = Path(str(payload.get("stored_path") or ""))
        candidate = self.root / relative
        if relative.is_absolute() or ".." in relative.parts or candidate.is_symlink():
            raise ValueError("Saved document path is not inside this project")
        resolved = candidate.resolve()
        if resolved.parent != folder or not resolved.is_file():
            raise ValueError("Saved document path is not inside this project")
        content = resolved.read_bytes()
        if hashlib.sha256(content).hexdigest() != payload.get("sha256"):
            raise ValueError("Saved document no longer matches its recorded checksum")
        return str(payload.get("file_name") or resolved.name), content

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
        p=self.get_project(pid); key=str(item.get("doi") or item.get("url") or item.get("title") or "").strip().casefold()
        existing=next((x for x in p["saved_items"]
                       if str(x.get("doi") or x.get("url") or x.get("title") or "").strip().casefold()==key),None)
        if existing:
            saved_id=existing.get("id")
            prior_deliverables=list(existing.get("deliverables") or [])
            existing.update({k:v for k,v in item.items() if v not in (None,"",[],{}) and k not in {"id","saved_at","deliverables"}})
            existing["deliverables"]=list(dict.fromkeys(prior_deliverables+list(item.get("deliverables") or [])))
            item_id=saved_id
        else:
            archived=next((x for x in p.get("unsaved_items",[])
                           if key and str(x.get("doi") or x.get("url") or x.get("title") or "").strip().casefold()==key),None)
            if archived:
                # Saved again: the paper returns with its history, notes and appraisal.
                p["unsaved_items"]=[x for x in p["unsaved_items"] if x is not archived]
                archived.update({k:v for k,v in item.items() if v not in (None,"",[],{}) and k not in {"id","saved_at","deliverables","history"}})
                archived["deliverables"]=list(dict.fromkeys(list(archived.get("deliverables") or [])+list(item.get("deliverables") or [])))
                item=archived
            else:
                item={**item,"id":_id("saved"),"saved_at":_now(),"deliverables":list(dict.fromkeys(item.get("deliverables") or []))}
            p["saved_items"].append(item); item_id=item["id"]
            p["events"].append({"type":"item_saved","item_id":item_id,"at":_now()})
        self.update_project(p); return p

    @_workspace_locked
    def update_saved_item(self,pid,item_id,changes):
        project=self.get_project(pid)
        item=next((x for x in project.get("saved_items",[]) if x.get("id")==item_id),None)
        if item is None: raise KeyError("Saved paper not found in this project.")
        item.update({k:v for k,v in changes.items() if k not in {"id","saved_at","deliverables","history"}})
        self.update_project(project); return item

    @_workspace_locked
    def record_history(self,pid,item_id,entry):
        """Add a review-history entry to a saved paper, or replace the one with the same id."""
        project=self.get_project(pid)
        item=next((x for x in project.get("saved_items",[]) if x.get("id")==item_id),None)
        if item is None: raise KeyError("Saved paper not found in this project.")
        row={"id":_id("history"),"at":_now(),"status":"draft",**entry}
        rows=[x for x in item.get("history") or [] if x.get("id")!=row["id"]]
        item["history"]=rows+[row]
        self.update_project(project); return row

    @_workspace_locked
    def discard_history(self,pid,item_id,entry_id):
        """Remove a draft or failed entry. Final entries stay."""
        project=self.get_project(pid)
        item=next((x for x in project.get("saved_items",[]) if x.get("id")==item_id),None)
        if item is None: raise KeyError("Saved paper not found in this project.")
        item["history"]=[x for x in item.get("history") or [] if x.get("id")!=entry_id or x.get("status")=="final"]
        self.update_project(project); return item

    @_workspace_locked
    def unsave_item(self,pid,item):
        """Remove the saved paper that save_item would treat as the same as ``item``."""
        identity=lambda x:str(x.get("doi") or x.get("url") or x.get("title") or "").strip().casefold()
        p=self.get_project(pid); key=identity(item)
        removed=[x for x in p["saved_items"] if key and identity(x)==key]
        if removed:
            p["saved_items"]=[x for x in p["saved_items"] if x not in removed]
            p["unsaved_items"]=[x for x in p.get("unsaved_items",[]) if identity(x)!=key]+removed
            p["events"].extend({"type":"item_unsaved","item_id":x.get("id"),"at":_now()} for x in removed)
            self.update_project(p)
        return p

    @_workspace_locked
    def assign_item_deliverable(self,pid,item_id,deliverable):
        if deliverable not in DELIVERABLES: raise ValueError("Unsupported deliverable category.")
        project=self.get_project(pid)
        item=next((x for x in project.get("saved_items",[]) if x.get("id")==item_id),None)
        if item is None: raise KeyError("Saved paper not found in this project.")
        item["deliverables"]=list(dict.fromkeys(list(item.get("deliverables") or [])+[deliverable]))
        project.setdefault("events",[]).append({"type":"paper_assigned_to_deliverable","item_id":item_id,"deliverable":deliverable,"at":_now()})
        self.update_project(project); return item

    @_workspace_locked
    def remove_item_from_deliverable(self,pid,item_id,deliverable):
        project=self.get_project(pid)
        item=next((x for x in project.get("saved_items",[]) if x.get("id")==item_id),None)
        if item is None: raise KeyError("Saved paper not found in this project.")
        item["deliverables"]=[x for x in (item.get("deliverables") or []) if x!=deliverable]
        project.setdefault("events",[]).append({"type":"paper_removed_from_deliverable","item_id":item_id,"deliverable":deliverable,"at":_now()})
        self.update_project(project); return item

    @_workspace_locked
    def purge_chat(self,cid):
        cid=self._validate_id(cid,"chat")
        path=self.chats/f"{cid}.json"
        if path.is_symlink(): raise ValueError("Chat files cannot be symlinks.")
        if path.exists(): path.unlink()
        for pattern in (f"draft-{cid}.json", f"trash-*-draft-{cid}.json"):
            for draft in self.root.glob(f".research_sessions/*/{pattern}"):
                draft.unlink()
        return True

    @_workspace_locked
    def purge_project(self,pid):
        pid=self._validate_id(pid,"project")
        project=self.get_project(pid)
        if not project.get("deleted_at"):
            raise ValueError("Move the project to Trash before permanently deleting it.")
        for chat in self.list_chats(project_id=pid,include_deleted=True):
            self.purge_chat(chat["id"])
        for pattern in (f"draft-{pid}*.json", f"trash-*-draft-{pid}*.json"):
            for draft in self.root.glob(f".research_sessions/*/{pattern}"):
                draft.unlink()
        for root_name in ("documents","research_maps"):
            target=self.root/root_name/pid
            if target.is_symlink(): raise ValueError("Project asset folders cannot be symlinks.")
            if target.exists():
                if any(path.is_symlink() for path in target.rglob("*")):
                    raise ValueError("Project assets contain a symlink; permanent deletion was refused.")
                shutil.rmtree(target)
        path=self.projects/f"{pid}.json"
        if path.is_symlink(): raise ValueError("Project files cannot be symlinks.")
        if path.exists(): path.unlink()
        return True

    @_workspace_locked
    def migrate_legacy_research_maps(self) -> int:
        """Move pre-workspace research maps under the backup root without overwriting data."""
        legacy_root = self.root.parent / "research_maps"
        target_root = self.root / "research_maps"
        if legacy_root.is_symlink():
            raise ValueError("Legacy research-map directory cannot be a symlink")
        if not legacy_root.exists():
            return 0
        if not legacy_root.is_dir():
            raise ValueError("Legacy research-map path is not a directory")
        if target_root.is_symlink():
            raise ValueError("Workspace research-map directory cannot be a symlink")
        if target_root.exists():
            if not target_root.is_dir():
                raise ValueError("Workspace research-map path is not a directory")
            if any(target_root.iterdir()):
                raise ValueError(
                    "Both legacy and workspace research-map directories contain data; "
                    "automatic migration refused to overwrite either directory"
                )
            target_root.rmdir()
        for entry in legacy_root.rglob("*"):
            if entry.is_symlink():
                raise ValueError(
                    f"Legacy research-map migration refuses symlinks: {entry.relative_to(legacy_root)}"
                )
            if not (entry.is_file() or entry.is_dir()):
                raise ValueError("Legacy research-map directory contains an unsupported filesystem entry")
        file_count = sum(1 for entry in legacy_root.rglob("*") if entry.is_file())
        target_root.parent.mkdir(parents=True, exist_ok=True)
        # Both paths are beneath the same data directory. Rename preserves bytes
        # and metadata atomically without copying or following file links.
        os.replace(legacy_root, target_root)
        return file_count

    @_workspace_locked
    def create_backup(self) -> bytes:
        """Create a portable ZIP using descriptor-anchored, no-follow traversal."""
        self._recover_restore_transactions()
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
                # Drafts and research history are local session state; restore does not accept them.
                if not prefix and name == ".research_sessions":
                    continue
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
                if name.startswith(".workspace-restore-"):
                    raise ValueError(
                        "Workspace contains an incomplete restore transaction; "
                        "inspect the recovery marker before creating a backup"
                    )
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
        """Restore a validated ZIP with rollback for failures during file placement.

        Every member is CRC/size-preflighted before mutation. Files are first
        written to no-follow temporary siblings, then linked into place with
        no-clobber semantics. Existing files selected for overwrite are moved
        to same-directory recovery names until every member is committed.

        A durable workspace-root journal (``.workspace-restore-<hex>.txn``,
        schema 2) records every staging/backup name and inode identity *before*
        the corresponding filesystem mutation, and is switched to ``committed``
        only after all members are placed. After a crash, the next store open
        (or backup/restore) rolls an ``in_progress`` journal back to the
        original files, or finishes cleanup of a ``committed`` one. Recovery
        acts only on inodes whose identity matches the journal; anything
        unexpected preserves the journal and fails closed.
        """
        if not isinstance(content, bytes) or not content:
            raise ValueError("Backup must be non-empty bytes")
        self._recover_restore_transactions()

        allowed_roots = _RESTORE_ALLOWED_ROOTS
        written = []
        skipped_existing = 0
        root_fd = _open_directory_chain_nofollow(self.root)
        root_device = os.fstat(root_fd).st_dev
        marker_name = None
        rollback_entries = []
        created_directories = []
        temporary_cleanup_errors = []

        try:
            try:
                archive = zipfile.ZipFile(io.BytesIO(content), "r")
            except (zipfile.BadZipFile, EOFError) as exc:
                raise ValueError("Backup archive is corrupt or truncated") from exc

            with archive:
                members = archive.infolist()
                if len(members) > _BACKUP_MAX_ENTRIES:
                    raise ValueError("Backup contains too many entries")

                seen_paths = set()
                file_paths = set()
                normalized_paths = []
                declared_total = 0

                for member in members:
                    if chr(92) in member.filename:
                        raise ValueError("Backup paths must use portable forward slashes")
                    name = PurePosixPath(member.filename)
                    expected_name = (
                        member.filename[:-1]
                        if member.is_dir() and member.filename.endswith("/")
                        else member.filename
                    )
                    if name.as_posix() != expected_name:
                        raise ValueError("Backup contains a non-canonical path")
                    if (
                        name.is_absolute()
                        or ".." in name.parts
                        or not name.parts
                        or name.parts[0] not in allowed_roots
                    ):
                        raise ValueError("Backup contains an unsafe or unsupported path")

                    for component in name.parts:
                        _validate_backup_component(component)

                    normalized = unicodedata.normalize("NFC", name.as_posix()).casefold()
                    if normalized in seen_paths:
                        raise ValueError("Backup contains duplicate or filesystem-colliding paths")
                    seen_paths.add(normalized)
                    is_directory = member.is_dir()
                    normalized_paths.append((name, normalized, is_directory))
                    if not is_directory:
                        file_paths.add(normalized)

                    if member.flag_bits & 0x41:
                        raise ValueError("Backup contains an encrypted entry")
                    supported_compression = {
                        zipfile.ZIP_STORED,
                        zipfile.ZIP_DEFLATED,
                        zipfile.ZIP_BZIP2,
                        zipfile.ZIP_LZMA,
                    }
                    if member.compress_type not in supported_compression:
                        raise ValueError("Backup contains an unsupported compression method")

                    mode = (member.external_attr >> 16) & 0o170000
                    allowed_modes = (0, stat.S_IFDIR) if is_directory else (0, stat.S_IFREG)
                    if mode not in allowed_modes:
                        raise ValueError("Backup contains a symlink or unsupported filesystem entry")

                    if member.file_size < 0 or member.file_size > _BACKUP_MAX_BYTES - declared_total:
                        raise ValueError("Backup expands beyond the 500 MB limit")
                    declared_total += member.file_size

                for name, normalized, is_directory in normalized_paths:
                    if is_directory:
                        continue
                    parent = PurePosixPath()
                    for component in name.parts[:-1]:
                        parent = parent / component
                        parent_key = unicodedata.normalize("NFC", parent.as_posix()).casefold()
                        if parent_key in file_paths:
                            raise ValueError("Backup contains a file/directory path conflict")

                # Validate existing destinations without following links and before writing.
                for name, _, is_directory in normalized_paths:
                    parent_fd = _open_restore_directory_chain(
                        root_fd, name.parts[:-1], root_device, create=False
                    )
                    if parent_fd is None:
                        continue
                    try:
                        try:
                            existing = os.stat(
                                name.parts[-1], dir_fd=parent_fd, follow_symlinks=False
                            )
                        except FileNotFoundError:
                            continue

                        if is_directory:
                            if not stat.S_ISDIR(existing.st_mode):
                                raise ValueError("Backup directory conflicts with an existing non-directory")
                        else:
                            if (
                                not stat.S_ISREG(existing.st_mode)
                                or existing.st_nlink != 1
                                or existing.st_dev != root_device
                            ):
                                raise ValueError("Backup destination is linked, outside the workspace device, or not a regular file")
                    finally:
                        os.close(parent_fd)

                # Verify every member's CRC and actual expansion before workspace mutation.
                verified_total = 0
                for member in members:
                    if member.is_dir():
                        continue
                    actual_size = 0
                    for chunk in _iter_verified_backup_member_chunks(archive, member):
                        actual_size += len(chunk)
                        verified_total += len(chunk)
                        if (
                            actual_size > member.file_size
                            or verified_total > _BACKUP_MAX_BYTES
                        ):
                            raise ValueError("Backup expands beyond its declared size or the 500 MB limit")
                    if actual_size != member.file_size:
                        raise ValueError("Backup member size does not match its declared size")

                marker_name = ".workspace-restore-" + uuid.uuid4().hex + ".txn"
                _create_restore_journal(root_fd, marker_name, {
                    "schema_version": 2,
                    "created_at": _now(),
                    "overwrite": bool(overwrite),
                    "members": [member.filename for member in members],
                })
                journal_entry_count = 0

                commit_started = False
                try:
                    for member in members:
                        name = PurePosixPath(member.filename)
                        if member.is_dir():
                            directory_fd = _open_restore_directory_chain(
                                root_fd, name.parts, root_device, create=True,
                                created_directories=created_directories,
                            )
                            if directory_fd is None:
                                raise ValueError("Workspace restore directory could not be created")
                            try:
                                _assert_restore_directory_attached(
                                    self.root, root_fd, name.parts, directory_fd, root_device
                                )
                            finally:
                                os.close(directory_fd)
                            continue

                        parent_components = name.parts[:-1]
                        target_name = name.parts[-1]
                        parent_fd = _open_restore_directory_chain(
                            root_fd, parent_components, root_device, create=True,
                            created_directories=created_directories,
                        )
                        if parent_fd is None:
                            raise ValueError("Workspace restore parent directory could not be created")

                        temporary_name = ".workspace-restore-stage-" + uuid.uuid4().hex
                        temporary_fd = None
                        temporary_created = False
                        temporary_identity = None
                        try:
                            _assert_restore_directory_attached(
                                self.root, root_fd, parent_components, parent_fd, root_device
                            )
                            try:
                                existing = os.stat(
                                    target_name, dir_fd=parent_fd, follow_symlinks=False
                                )
                            except FileNotFoundError:
                                existing = None

                            if existing is not None:
                                if (
                                    not stat.S_ISREG(existing.st_mode)
                                    or existing.st_nlink != 1
                                    or existing.st_dev != root_device
                                ):
                                    raise ValueError("Backup destination is linked, outside the workspace device, or not a regular file")
                                if not overwrite:
                                    skipped_existing += 1
                                    continue

                            backup_name = (
                                ".workspace-restore-backup-" + uuid.uuid4().hex
                                if existing is not None else None
                            )
                            backup_identity = _restore_identity(existing) if existing is not None else None
                            entry = {
                                "parent_fd": os.dup(parent_fd),
                                "parent_components": parent_components,
                                "target_name": target_name,
                                "new_identity": None,
                                "backup_name": backup_name,
                                "backup_identity": backup_identity,
                            }
                            rollback_entries.append(entry)
                            journal_entry = {
                                "path": list(name.parts),
                                "temporary": temporary_name,
                                "backup": backup_name,
                                "new_identity": None,
                                "backup_identity": list(backup_identity) if backup_identity is not None else None,
                            }
                            _append_restore_journal(
                                root_fd, marker_name, {"op": "entry", "entry": journal_entry}
                            )
                            journal_index = journal_entry_count
                            journal_entry_count += 1

                            flags = (
                                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                                | getattr(os, "O_CLOEXEC", 0)
                            )
                            temporary_fd = os.open(
                                temporary_name, flags, 0o600, dir_fd=parent_fd
                            )
                            temporary_created = True
                            temporary_identity = _restore_identity(os.fstat(temporary_fd))
                            actual_size = 0
                            for chunk in _iter_verified_backup_member_chunks(archive, member):
                                actual_size += len(chunk)
                                if actual_size > member.file_size or actual_size > _BACKUP_MAX_BYTES:
                                    raise ValueError("Backup member grew beyond its validated size")
                                view = memoryview(chunk)
                                while view:
                                    written_bytes = os.write(temporary_fd, view)
                                    if written_bytes <= 0:
                                        raise OSError("Short write while restoring workspace backup")
                                    view = view[written_bytes:]

                            if actual_size != member.file_size:
                                raise ValueError("Backup member size changed during restore")
                            os.fsync(temporary_fd)
                            temporary_info = os.fstat(temporary_fd)
                            if (
                                not stat.S_ISREG(temporary_info.st_mode)
                                or temporary_info.st_nlink != 1
                                or temporary_info.st_size != actual_size
                                or _restore_identity(temporary_info) != temporary_identity
                            ):
                                raise ValueError("Workspace restore temporary file failed integrity checks")

                            entry["new_identity"] = _restore_identity(temporary_info)
                            _append_restore_journal(root_fd, marker_name, {
                                "op": "staged", "index": journal_index,
                                "new_identity": list(entry["new_identity"]),
                            })

                            if backup_name is not None:
                                os.rename(
                                    target_name, backup_name,
                                    src_dir_fd=parent_fd, dst_dir_fd=parent_fd,
                                )
                                os.fsync(parent_fd)
                                backup_info = os.stat(
                                    backup_name, dir_fd=parent_fd, follow_symlinks=False
                                )
                                if _restore_identity(backup_info) != entry["backup_identity"]:
                                    raise ValueError("Workspace restore target changed before overwrite backup")

                            os.link(
                                temporary_name, target_name,
                                src_dir_fd=parent_fd, dst_dir_fd=parent_fd,
                                follow_symlinks=False,
                            )
                            placed_info = os.stat(
                                target_name, dir_fd=parent_fd, follow_symlinks=False
                            )
                            if (
                                _restore_identity(placed_info) != entry["new_identity"]
                                or not stat.S_ISREG(placed_info.st_mode)
                                or placed_info.st_nlink != 2
                            ):
                                raise ValueError("Restored workspace file changed during atomic placement")
                            os.fsync(parent_fd)

                            os.unlink(temporary_name, dir_fd=parent_fd)
                            final_info = os.stat(
                                target_name, dir_fd=parent_fd, follow_symlinks=False
                            )
                            if (
                                _restore_identity(final_info) != entry["new_identity"]
                                or not stat.S_ISREG(final_info.st_mode)
                                or final_info.st_nlink != 1
                            ):
                                raise ValueError("Restored workspace file failed post-placement integrity checks")
                            os.fsync(parent_fd)
                            written.append(member.filename)
                        finally:
                            if temporary_fd is not None:
                                os.close(temporary_fd)
                            if temporary_created:
                                try:
                                    current_temporary = os.stat(
                                        temporary_name, dir_fd=parent_fd, follow_symlinks=False
                                    )
                                except FileNotFoundError:
                                    current_temporary = None
                                if current_temporary is not None:
                                    if (
                                        temporary_identity is None
                                        or _restore_identity(current_temporary) != temporary_identity
                                    ):
                                        temporary_cleanup_errors.append(
                                            "Staged restore file identity changed: " + temporary_name
                                        )
                                    else:
                                        try:
                                            os.unlink(temporary_name, dir_fd=parent_fd)
                                        except OSError as cleanup_error:
                                            temporary_cleanup_errors.append(
                                                "Could not remove staged restore file "
                                                + temporary_name + ": " + str(cleanup_error)
                                            )
                            os.close(parent_fd)

                    os.fsync(root_fd)
                    commit_started = True
                    _append_restore_journal(root_fd, marker_name, {"op": "commit"})
                except Exception as original_error:
                    if commit_started:
                        raise RuntimeError(
                            "Workspace restore commit journal update failed; preserve recovery marker: "
                            + str(marker_name)
                        ) from original_error
                    rollback_errors = list(temporary_cleanup_errors)

                    # Remove only targets whose inode is the one staged by this restore.
                    for entry in reversed(rollback_entries):
                        parent_fd = entry["parent_fd"]
                        target_name = entry["target_name"]
                        backup_name = entry["backup_name"]
                        backup_identity = entry["backup_identity"]
                        new_identity = entry["new_identity"]
                        try:
                            try:
                                target_info = os.stat(
                                    target_name, dir_fd=parent_fd, follow_symlinks=False
                                )
                            except FileNotFoundError:
                                target_info = None

                            if target_info is not None and _restore_identity(target_info) == new_identity:
                                os.unlink(target_name, dir_fd=parent_fd)
                                target_info = None
                            elif target_info is not None and (
                                backup_identity is None
                                or _restore_identity(target_info) != backup_identity
                            ):
                                raise RuntimeError(
                                    f"Rollback refused to remove a changed destination: {target_name}"
                                )

                            if backup_name is not None:
                                try:
                                    backup_info = os.stat(
                                        backup_name, dir_fd=parent_fd, follow_symlinks=False
                                    )
                                except FileNotFoundError:
                                    backup_info = None

                                if backup_info is not None:
                                    if _restore_identity(backup_info) != backup_identity:
                                        raise RuntimeError(
                                            f"Rollback backup identity changed: {backup_name}"
                                        )
                                    if target_info is not None:
                                        raise RuntimeError(
                                            f"Rollback cannot restore over an unexpected destination: {target_name}"
                                        )
                                    # Restore with no-clobber link placement so a
                                    # concurrent destination cannot be overwritten.
                                    os.link(
                                        backup_name, target_name,
                                        src_dir_fd=parent_fd, dst_dir_fd=parent_fd,
                                        follow_symlinks=False,
                                    )
                                    restored_info = os.stat(
                                        target_name, dir_fd=parent_fd, follow_symlinks=False
                                    )
                                    if (
                                        _restore_identity(restored_info) != backup_identity
                                        or restored_info.st_nlink != 2
                                    ):
                                        raise RuntimeError(
                                            f"Rollback did not restore the original destination: {target_name}"
                                        )
                                    os.unlink(backup_name, dir_fd=parent_fd)
                                    restored_info = os.stat(
                                        target_name, dir_fd=parent_fd, follow_symlinks=False
                                    )
                                    if (
                                        _restore_identity(restored_info) != backup_identity
                                        or restored_info.st_nlink != 1
                                    ):
                                        raise RuntimeError(
                                            f"Rollback did not finalize the original destination: {target_name}"
                                        )
                                elif target_info is None or _restore_identity(target_info) != backup_identity:
                                    raise RuntimeError(
                                        f"Rollback could not find the original destination: {target_name}"
                                    )

                            os.fsync(parent_fd)
                        except Exception as rollback_error:
                            rollback_errors.append(str(rollback_error))

                    # Remove only empty directories created by this restore, deepest first.
                    for components, identity in reversed(created_directories):
                        if identity is None:
                            rollback_errors.append(
                                "Rollback could not verify a newly created directory: " + "/".join(components)
                            )
                            continue
                        parent_fd = None
                        try:
                            parent_fd = _open_restore_directory_chain(
                                root_fd, components[:-1], root_device, create=False
                            )
                            if parent_fd is None:
                                continue
                            try:
                                directory_info = os.stat(
                                    components[-1], dir_fd=parent_fd, follow_symlinks=False
                                )
                            except FileNotFoundError:
                                continue
                            if (
                                not stat.S_ISDIR(directory_info.st_mode)
                                or _restore_identity(directory_info) != identity
                            ):
                                raise RuntimeError(
                                    "Rollback refused to remove a replaced directory: " + "/".join(components)
                                )
                            os.rmdir(components[-1], dir_fd=parent_fd)
                            os.fsync(parent_fd)
                        except OSError as rollback_error:
                            rollback_errors.append(
                                "Rollback could not remove directory "
                                + "/".join(components) + ": " + str(rollback_error)
                            )
                        except Exception as rollback_error:
                            rollback_errors.append(str(rollback_error))
                        finally:
                            if parent_fd is not None:
                                os.close(parent_fd)

                    if rollback_errors:
                        raise RuntimeError(
                            "Workspace restore failed and rollback was incomplete; preserve and inspect "
                            + str(marker_name) + ": " + "; ".join(rollback_errors)
                        ) from original_error

                    try:
                        os.unlink(marker_name, dir_fd=root_fd)
                        os.fsync(root_fd)
                    except OSError as marker_error:
                        raise RuntimeError(
                            "Workspace restore was rolled back, but its recovery marker could not be removed: "
                            + str(marker_name)
                        ) from marker_error
                    raise

                # All destination files are durable. Old overwritten files can now be discarded.
                cleanup_pending = []
                for entry in rollback_entries:
                    backup_name = entry["backup_name"]
                    if backup_name is None:
                        continue
                    try:
                        backup_info = os.stat(
                            backup_name, dir_fd=entry["parent_fd"], follow_symlinks=False
                        )
                    except FileNotFoundError:
                        continue
                    except OSError:
                        cleanup_pending.append(backup_name)
                        continue
                    if _restore_identity(backup_info) != entry["backup_identity"]:
                        cleanup_pending.append(backup_name)
                        continue
                    try:
                        os.unlink(backup_name, dir_fd=entry["parent_fd"])
                        os.fsync(entry["parent_fd"])
                    except OSError:
                        cleanup_pending.append(backup_name)

                if cleanup_pending:
                    # Preserve the marker so future backup/restore operations do not
                    # silently package or overwrite unresolved recovery material.
                    cleanup_pending.insert(0, marker_name)
                else:
                    try:
                        os.unlink(marker_name, dir_fd=root_fd)
                        os.fsync(root_fd)
                    except OSError:
                        cleanup_pending.append(marker_name)

                result = {
                    "restored_files": len(written),
                    "skipped_existing": skipped_existing,
                    "paths": written,
                }
                if cleanup_pending:
                    result["cleanup_pending"] = cleanup_pending
                return result
        finally:
            for entry in rollback_entries:
                try:
                    os.close(entry["parent_fd"])
                except OSError:
                    pass
            os.close(root_fd)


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
    def list_chats(self, project_id=None, *, include_deleted=False):
        rows=[]
        if project_id is not None:
            project_id=self._validate_id(project_id,"project")
        for f in self.chats.glob("*.json"):
            try:
                row=self._read(f)
                if not include_deleted and row.get("deleted_at"): continue
                if project_id is not None and row.get("project_id")!=project_id: continue
                rows.append(row)
            except (OSError,ValueError): continue
        return sorted(rows,key=lambda x:x.get("updated_at", ""),reverse=True)

    @_workspace_locked
    def rename_chat(self, cid, title):
        title=str(title or "").strip()
        if not title: raise ValueError("Chat title is required")
        chat=self.get_chat(cid); chat["title"]=title; chat["updated_at"]=_now()
        chat.setdefault("events",[]).append({"type":"chat_renamed","at":chat["updated_at"]})
        self._write(self.chats/f"{chat['id']}.json",chat); return chat

    @_workspace_locked
    def trash_chat(self, cid):
        chat=self.get_chat(cid)
        if not chat.get("deleted_at"):
            chat["deleted_at"]=_now(); chat["updated_at"]=chat["deleted_at"]
            chat.setdefault("events",[]).append({"type":"chat_trashed","at":chat["deleted_at"]})
            self._write(self.chats/f"{chat['id']}.json",chat)
        return chat

    @_workspace_locked
    def restore_chat(self, cid):
        chat=self.get_chat(cid)
        chat.pop("deleted_at",None); chat.pop("deleted_with_project_id",None)
        chat["updated_at"]=_now()
        chat.setdefault("events",[]).append({"type":"chat_restored","at":chat["updated_at"]})
        self._write(self.chats/f"{chat['id']}.json",chat); return chat

    @_workspace_locked
    def move_chat(self, cid, project_id=None):
        if project_id is not None:
            project_id=self._validate_id(project_id,"project")
            self.get_project(project_id)
        chat=self.get_chat(cid); chat["project_id"]=project_id; chat["updated_at"]=_now()
        chat.setdefault("events",[]).append({"type":"chat_moved","project_id":project_id,"at":chat["updated_at"]})
        self._write(self.chats/f"{chat['id']}.json",chat); return chat

    @_workspace_locked
    def duplicate_chat(self, cid, title=None):
        source=self.get_chat(cid)
        clone=json.loads(json.dumps(source,ensure_ascii=False,default=str))
        clone.update({"id":_id("chat"),"title":str(title or (source.get("title","Chat")+" copy")).strip(),
                      "created_at":_now(),"updated_at":_now()})
        clone.pop("deleted_at",None); clone.pop("deleted_with_project_id",None)
        if not clone["title"]: raise ValueError("Chat title is required")
        self._write(self.chats/f"{clone['id']}.json",clone); return clone

    @_workspace_locked
    def add_chat_note(self, cid, title, content):
        title=str(title or "").strip(); content=str(content or "").strip()
        if not title or not content: raise ValueError("Note title and content are required.")
        chat=self.get_chat(cid)
        note={"id":_id("note"),"title":title,"content":content,"created_at":_now()}
        chat.setdefault("notes",[]).append(note); chat["updated_at"]=_now()
        self._write(self.chats/f"{chat['id']}.json",chat); return note

    @_workspace_locked
    def add_project_note(self, pid, title, content):
        title=str(title or "").strip(); content=str(content or "").strip()
        if not title or not content: raise ValueError("Note title and content are required.")
        return self.add_artifact(pid,"project_note",title,{"content":content,"created_at":_now()})
    @_workspace_locked
    def get_chat(self,cid):
        cid = self._validate_id(cid, "chat")
        return self._read(self.chats/f"{cid}.json")
    @_workspace_locked
    def add_message(self,cid,role,content):
        c=self.get_chat(cid); c["messages"].append({"role":role,"content":content,"at":_now()})
        if len(c["messages"])==1 and role=="user":c["title"]=content[:52]
        c["updated_at"]=_now(); self._write(self.chats/f"{cid}.json",c); return c

    @_workspace_locked
    def update_chat(self, chat):
        cid=self._validate_id(chat.get("id"),"chat")
        chat["updated_at"]=_now()
        self._write(self.chats/f"{cid}.json",chat)
        return chat
