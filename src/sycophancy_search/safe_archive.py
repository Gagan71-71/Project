"""Inspect and extract untrusted zip/tar archives without trusting their headers.

Every member is checked before anything is written: portable relative paths
only (no absolute, drive-letter, backslash, ``..``, control-character or
colliding names), regular files and directories only (no symlinks, hardlinks,
devices, FIFOs or encrypted entries), and bounded member count, member size,
total uncompressed size and compression ratio. Extraction always goes into a
brand-new private temporary directory; sizes are re-counted while streaming, so
a header that under-states a member cannot expand past the limits. Archive
modes (setuid, executable bits) are discarded: files are written 0600 and
directories 0700.

The module never calls ``extractall``/``extract`` and never follows a link.
"""
from __future__ import annotations

import os
import shutil
import stat
import tarfile
import tempfile
import unicodedata
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterator

_COPY_CHUNK = 64 * 1024
_SUPPORTED_ZIP_COMPRESSION = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA}


class UnsafeArchiveError(ValueError):
    """The archive (or one member) violates the extraction policy; nothing was kept."""


@dataclass(frozen=True)
class ArchiveLimits:
    max_archive_bytes: int = 256 * 1024 * 1024
    max_members: int = 10_000
    max_member_bytes: int = 256 * 1024 * 1024
    max_total_bytes: int = 512 * 1024 * 1024
    # Ratio is only judged once a member (or the whole archive) is large enough
    # to matter, so tiny highly-compressible text files are not false positives.
    max_compression_ratio: float = 100.0
    ratio_min_bytes: int = 1024 * 1024
    max_path_chars: int = 1024
    max_path_depth: int = 32


@dataclass(frozen=True)
class ArchiveMember:
    name: str
    is_dir: bool
    size: int
    compressed_size: int | None


def _safe_member_path(raw: str, limits: ArchiveLimits) -> PurePosixPath:
    if not isinstance(raw, str) or not raw:
        raise UnsafeArchiveError("Archive member has an empty name.")
    if len(raw) > limits.max_path_chars:
        raise UnsafeArchiveError("Archive member name is too long.")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw):
        raise UnsafeArchiveError("Archive member name contains control characters.")
    if "\\" in raw:
        raise UnsafeArchiveError("Archive member name uses a backslash separator.")
    if raw.startswith("/") or (len(raw) >= 2 and raw[1] == ":"):
        raise UnsafeArchiveError("Archive member uses an absolute path.")
    trimmed = raw[:-1] if raw.endswith("/") else raw
    path = PurePosixPath(trimmed)
    parts = path.parts
    if not parts or any(part in ("", ".", "..") for part in trimmed.split("/")):
        raise UnsafeArchiveError("Archive member path escapes or is not canonical.")
    if len(parts) > limits.max_path_depth:
        raise UnsafeArchiveError("Archive member path is nested too deeply.")
    return path


def _collision_key(path: PurePosixPath) -> str:
    return unicodedata.normalize("NFC", path.as_posix()).casefold()


def _check_ratio(size: int, compressed: int, limits: ArchiveLimits, what: str) -> None:
    if size >= limits.ratio_min_bytes and size > limits.max_compression_ratio * max(compressed, 1):
        raise UnsafeArchiveError(f"{what} compression ratio exceeds the limit (possible archive bomb).")


def _zip_members(archive: zipfile.ZipFile, limits: ArchiveLimits) -> list[tuple[ArchiveMember, object]]:
    infos = archive.infolist()
    if len(infos) > limits.max_members:
        raise UnsafeArchiveError("Archive has too many members.")
    out = []
    for info in infos:
        path = _safe_member_path(info.filename, limits)
        mode = (info.external_attr >> 16) & 0o170000
        is_dir = info.is_dir()
        if mode not in ((0, stat.S_IFDIR) if is_dir else (0, stat.S_IFREG)):
            raise UnsafeArchiveError("Archive member is a link, device or other special file.")
        if info.flag_bits & 0x41:
            raise UnsafeArchiveError("Archive member is encrypted.")
        if info.compress_type not in _SUPPORTED_ZIP_COMPRESSION:
            raise UnsafeArchiveError("Archive member uses an unsupported compression method.")
        _check_ratio(info.file_size, info.compress_size, limits, "Archive member")
        out.append((ArchiveMember(path.as_posix(), is_dir, 0 if is_dir else info.file_size,
                                  info.compress_size), info))
    return out


def _tar_members(archive: tarfile.TarFile, limits: ArchiveLimits) -> list[tuple[ArchiveMember, object]]:
    out = []
    while True:
        info = archive.next()
        if info is None:
            break
        if len(out) >= limits.max_members:
            raise UnsafeArchiveError("Archive has too many members.")
        path = _safe_member_path(info.name, limits)
        if not (info.isreg() or info.isdir()):
            raise UnsafeArchiveError("Archive member is a link, device or other special file.")
        if info.issparse():
            raise UnsafeArchiveError("Archive member is a sparse file.")
        out.append((ArchiveMember(path.as_posix(), info.isdir(), 0 if info.isdir() else info.size, None), info))
    return out


def _open(path: Path, limits: ArchiveLimits):
    try:
        st = os.stat(path, follow_symlinks=False)
    except OSError:
        raise UnsafeArchiveError("Archive file cannot be read.") from None
    if not stat.S_ISREG(st.st_mode):
        raise UnsafeArchiveError("Archive path is not a regular file.")
    if st.st_size > limits.max_archive_bytes:
        raise UnsafeArchiveError("Archive file exceeds the size limit.")
    try:
        if zipfile.is_zipfile(path):
            return "zip", zipfile.ZipFile(path, "r"), st.st_size
        if tarfile.is_tarfile(path):
            return "tar", tarfile.open(path, "r:*"), st.st_size
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, OSError, ValueError):
        raise UnsafeArchiveError("Archive is corrupt or truncated.") from None
    raise UnsafeArchiveError("Unsupported archive format (expected zip or tar).")


def _validate(members: list[ArchiveMember], archive_bytes: int, limits: ArchiveLimits) -> None:
    seen: dict[str, bool] = {}
    total = 0
    for member in members:
        key = _collision_key(PurePosixPath(member.name))
        if key in seen:
            raise UnsafeArchiveError("Archive contains duplicate or case-colliding member paths.")
        seen[key] = member.is_dir
        if member.size < 0 or member.size > limits.max_member_bytes:
            raise UnsafeArchiveError("Archive member exceeds the per-member size limit.")
        total += member.size
        if total > limits.max_total_bytes:
            raise UnsafeArchiveError("Archive expands beyond the total uncompressed size limit.")
    for member in members:
        parent = PurePosixPath(member.name).parent
        while parent != PurePosixPath("."):
            if seen.get(_collision_key(parent)) is False:
                raise UnsafeArchiveError("Archive member is nested under a file of the same name.")
            parent = parent.parent
    _check_ratio(total, archive_bytes, limits, "Archive")


def _inspect(path: Path, limits: ArchiveLimits):
    kind, archive, archive_bytes = _open(path, limits)
    try:
        pairs = _zip_members(archive, limits) if kind == "zip" else _tar_members(archive, limits)
        _validate([member for member, _ in pairs], archive_bytes, limits)
    except UnsafeArchiveError:
        archive.close()
        raise
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, OSError, ValueError):
        archive.close()
        raise UnsafeArchiveError("Archive is corrupt or truncated.") from None
    return kind, archive, pairs


def inspect_archive(path: str | os.PathLike, limits: ArchiveLimits | None = None) -> list[ArchiveMember]:
    """Validate every member against the policy without writing anything."""
    _, archive, pairs = _inspect(Path(path), limits or ArchiveLimits())
    archive.close()
    return [member for member, _ in pairs]


def _write_member(stream, target_dir_fd: int, name: str, declared: int, budget: list[int]) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(name, flags, 0o600, dir_fd=target_dir_fd)
    written = 0
    with os.fdopen(fd, "wb") as out:
        while True:
            chunk = stream.read(_COPY_CHUNK)
            if not chunk:
                break
            written += len(chunk)
            budget[0] -= len(chunk)
            if written > declared or budget[0] < 0:
                raise UnsafeArchiveError("Archive member expanded beyond its declared size.")
            out.write(chunk)
    if written != declared:
        raise UnsafeArchiveError("Archive member is shorter than its declared size.")


def _open_dir_chain(root_fd: int, parts: tuple[str, ...]) -> int:
    """Open (creating) each directory below root without following links."""
    fd = os.dup(root_fd)
    for part in parts:
        try:
            os.mkdir(part, 0o700, dir_fd=fd)
        except FileExistsError:
            pass
        try:
            next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0), dir_fd=fd)
        finally:
            os.close(fd)
        fd = next_fd
    return fd


def extract_archive(path: str | os.PathLike, limits: ArchiveLimits | None = None, *,
                    parent_dir: str | os.PathLike | None = None) -> Path:
    """Extract into a fresh private temporary directory and return it.

    The caller owns (and must delete) the returned directory. On any policy
    violation or error the temporary directory is removed and
    :class:`UnsafeArchiveError` is raised.
    """
    limits = limits or ArchiveLimits()
    kind, archive, pairs = _inspect(Path(path), limits)
    destination = Path(tempfile.mkdtemp(prefix="safe-archive-", dir=parent_dir))
    try:
        with archive:
            root_fd = os.open(destination, os.O_RDONLY | os.O_DIRECTORY)
            try:
                budget = [limits.max_total_bytes]
                for member, info in pairs:
                    parts = PurePosixPath(member.name).parts
                    if member.is_dir:
                        os.close(_open_dir_chain(root_fd, parts))
                        continue
                    dir_fd = _open_dir_chain(root_fd, parts[:-1])
                    try:
                        stream = archive.open(info) if kind == "zip" else archive.extractfile(info)
                        if stream is None:
                            raise UnsafeArchiveError("Archive member has no readable data.")
                        with stream:
                            _write_member(stream, dir_fd, parts[-1], member.size, budget)
                    finally:
                        os.close(dir_fd)
            finally:
                os.close(root_fd)
        return destination
    except BaseException as exc:
        shutil.rmtree(destination, ignore_errors=True)
        if isinstance(exc, UnsafeArchiveError):
            raise
        if isinstance(exc, (zipfile.BadZipFile, tarfile.TarError, EOFError, OSError, ValueError, RuntimeError)):
            raise UnsafeArchiveError(f"Archive extraction failed ({type(exc).__name__}).") from None
        raise


@contextmanager
def extracted_archive(path: str | os.PathLike, limits: ArchiveLimits | None = None) -> Iterator[Path]:
    """Context manager: extract safely and always delete the directory afterwards."""
    destination = extract_archive(path, limits)
    try:
        yield destination
    finally:
        shutil.rmtree(destination, ignore_errors=True)
