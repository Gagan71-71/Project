#!/usr/bin/env python3
"""Auditable research -> validate -> build -> test -> benchmark -> local publish cycle."""
from __future__ import annotations
import argparse, csv, datetime as dt, errno, hashlib, json, os, re, shlex, shutil, stat, subprocess, sys, time, urllib.parse, uuid, zipfile
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT/"src"))
from sycophancy_search.secure_egress import managed_get
CFG=json.loads((HERE/"config.json").read_text())
UA="IndependentResearchWorkspace/AutonomousCycle (+mailto:research-qa@example.org)"
_ACTIVE_RUN_OUTPUT=None
_ACTIVE_RUN_OUTPUT_FD=None

def stamp(): return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")

def _safe_output_name(name):
    value = os.fspath(name)
    if (
        not value
        or value in {".", ".."}
        or os.path.basename(value) != value
        or "/" in value
        or "\\" in value
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", value)
    ):
        raise ValueError("Run output must be a single safe filename.")
    return value


def _create_run_output(run_id, base_dir=None):
    """Create reports/run_id without following a pre-existing path component."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}", str(run_id)):
        raise ValueError("Autonomous run ID is not a safe directory name.")
    base_fd, base_absolute = _open_directory_nofollow(base_dir or HERE, "report root")
    reports_fd = None
    run_created = False
    try:
        try:
            os.mkdir("reports", 0o700, dir_fd=base_fd)
        except FileExistsError:
            pass
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
        try:
            reports_fd = os.open("reports", flags, dir_fd=base_fd)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise ValueError("Autonomous reports path must be a real directory, not a symlink.") from None
            raise
        reports_info = os.fstat(reports_fd)
        expected_uid = getattr(os, "geteuid", lambda: reports_info.st_uid)()
        if (
            not stat.S_ISDIR(reports_info.st_mode)
            or reports_info.st_uid != expected_uid
            or stat.S_IMODE(reports_info.st_mode) & 0o022
        ):
            raise ValueError("Autonomous reports directory has unsafe ownership or write permissions.")
        try:
            os.mkdir(str(run_id), 0o700, dir_fd=reports_fd)
            run_created = True
        except FileExistsError:
            raise ValueError("Autonomous run output already exists; refusing to reuse it.") from None
        try:
            run_fd = os.open(str(run_id), flags, dir_fd=reports_fd)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise ValueError("Autonomous run output must be a real directory.") from None
            raise
        run_info = os.fstat(run_fd)
        if (
            not stat.S_ISDIR(run_info.st_mode)
            or run_info.st_uid != expected_uid
            or stat.S_IMODE(run_info.st_mode) & 0o077
        ):
            os.close(run_fd)
            raise ValueError("Autonomous run output directory has unsafe ownership or permissions.")
        return Path(base_absolute) / "reports" / str(run_id), run_fd
    except Exception:
        if run_created and reports_fd is not None:
            try:
                os.rmdir(str(run_id), dir_fd=reports_fd)
            except OSError:
                pass
        raise
    finally:
        if reports_fd is not None:
            os.close(reports_fd)
        os.close(base_fd)


def _write_run_output_bytes(name, payload):
    """Atomically write one run artifact relative to the held output directory FD."""
    if _ACTIVE_RUN_OUTPUT_FD is None:
        raise RuntimeError("No descriptor-anchored autonomous run output is active.")
    name = _safe_output_name(name)
    if not isinstance(payload, bytes):
        raise TypeError("Run output payload must be bytes.")
    try:
        existing = os.stat(name, dir_fd=_ACTIVE_RUN_OUTPUT_FD, follow_symlinks=False)
    except FileNotFoundError:
        existing = None
    if existing is not None:
        if stat.S_ISLNK(existing.st_mode) or not stat.S_ISREG(existing.st_mode) or existing.st_nlink != 1:
            raise ValueError("Existing run artifact is linked or is not a regular file.")
    temporary = ".artifact-" + uuid.uuid4().hex + ".tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(temporary, flags, 0o600, dir_fd=_ACTIVE_RUN_OUTPUT_FD)
    try:
        view = memoryview(payload)
        while view:
            written = os.write(fd, view)
            if written <= 0:
                raise OSError("Short write while recording autonomous run artifact.")
            view = view[written:]
        os.fsync(fd)
    except Exception:
        os.close(fd)
        try:
            os.unlink(temporary, dir_fd=_ACTIVE_RUN_OUTPUT_FD)
        except OSError:
            pass
        raise
    else:
        os.close(fd)
    try:
        os.replace(
            temporary,
            name,
            src_dir_fd=_ACTIVE_RUN_OUTPUT_FD,
            dst_dir_fd=_ACTIVE_RUN_OUTPUT_FD,
        )
    finally:
        try:
            os.unlink(temporary, dir_fd=_ACTIVE_RUN_OUTPUT_FD)
        except FileNotFoundError:
            pass


def _write_run_output_text(name, value):
    _write_run_output_bytes(name, str(value).encode("utf-8"))


def write_json(p,obj):
    path = Path(p)
    payload = json.dumps(obj, indent=2, ensure_ascii=False).encode("utf-8")
    if (
        _ACTIVE_RUN_OUTPUT_FD is not None
        and _ACTIVE_RUN_OUTPUT is not None
        and os.path.abspath(os.fspath(path.parent)) == os.path.abspath(os.fspath(_ACTIVE_RUN_OUTPUT))
    ):
        _write_run_output_bytes(path.name, payload)
        return
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(payload)

def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()
def get_json(url, timeout=20):
    allowed={"api.openalex.org","api.crossref.org","api.semanticscholar.org"}
    response=managed_get(url,allowed_hosts=allowed,headers={"User-Agent":UA,"Accept":"application/json"},
                         timeout=timeout,max_response_bytes=8_000_000)
    try:
        response.raise_for_status()
        return json.loads(response.content.decode("utf-8","replace"))
    finally:
        response.close()
def safe_slug(s): return re.sub(r"[^a-z0-9]+","-",s.lower()).strip("-")[:60] or "research-cycle"

def workspace_copy_ignore(directory, names):
    """Exclude generated state and local credentials from an isolated copy."""
    ignored=set(shutil.ignore_patterns(
        ".git", ".venv", "venv", "env", "__pycache__", "*.py[cod]", "build", "dist", "*.egg-info",
        ".pytest_cache", ".mypy_cache", ".ruff_cache", ".coverage", "htmlcov", "*.log",
        ".env", ".env.*", ".aws", ".ssh", ".azure", ".kube", ".config", ".docker", ".netrc", ".npmrc", ".pypirc",
        ".git-credentials", "secrets", "secrets.*", "*_secrets.*", "credentials*", "*credential*",
        "*.pem", "*.key", "*.p12", "*.pfx", "*.asc", "*.secret", "*.secrets", "*.tfstate*",
        "kubeconfig", "id_rsa*", "id_ed25519*",
    )(directory, names))
    # Keep the checked-in, credential-free template for fresh workspace setup.
    ignored.discard(".env.example")
    active=Path(os.path.abspath(_ACTIVE_RUN_OUTPUT)) if _ACTIVE_RUN_OUTPUT else None
    current=Path(os.path.abspath(directory))
    if active and active.parent==current:
        ignored.add(active.name)
    if active and active==current:
        ignored.update(names)
    return ignored

def _require_descriptor_safe_filesystem():
    """Require the POSIX openat/O_NOFOLLOW primitives used by secure workspace copying."""
    supported = (
        os.name == "posix"
        and hasattr(os, "O_NOFOLLOW")
        and hasattr(os, "O_DIRECTORY")
        and os.open in os.supports_dir_fd
        and os.stat in os.supports_dir_fd
        and os.mkdir in os.supports_dir_fd
        and os.listdir in os.supports_fd
    )
    if not supported:
        raise ValueError(
            "Secure autonomous workspace operations require POSIX dir_fd and O_NOFOLLOW support; "
            "refusing an unsafe filesystem fallback."
        )


def _directory_signature(info):
    return (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns)


def _file_signature(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink)


def _open_directory_nofollow(path, label):
    """Open every path component relative to an already-open directory, never following links."""
    _require_descriptor_safe_filesystem()
    absolute = os.path.abspath(os.fspath(path))
    parts = Path(absolute).parts
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    fd = None
    try:
        fd = os.open(os.path.sep, flags)
        for component in parts[1:]:
            next_fd = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        if not stat.S_ISDIR(os.fstat(fd).st_mode):
            raise ValueError(f"Autonomous workspace {label} must be a directory.")
        return fd, absolute
    except OSError as exc:
        if fd is not None:
            os.close(fd)
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise ValueError(
                f"Symlinked or non-directory component in autonomous workspace {label} path is not allowed."
            ) from None
        raise


def _open_child_directory_nofollow(parent_fd, name, expected):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(name, flags, dir_fd=parent_fd)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENOENT):
            raise ValueError(f"Workspace source changed or a symlink appeared at: {name}") from None
        raise
    actual = os.fstat(fd)
    if not stat.S_ISDIR(actual.st_mode) or (actual.st_dev, actual.st_ino) != (expected.st_dev, expected.st_ino):
        os.close(fd)
        raise ValueError(f"Workspace source directory changed during secure copy: {name}")
    return fd


def _open_regular_file_nofollow(parent_fd, name, expected):
    flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(name, flags, dir_fd=parent_fd)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENOENT):
            raise ValueError(f"Workspace source changed or a symlink appeared at: {name}") from None
        raise
    actual = os.fstat(fd)
    if (
        not stat.S_ISREG(actual.st_mode)
        or (actual.st_dev, actual.st_ino) != (expected.st_dev, expected.st_ino)
        or actual.st_nlink != 1
    ):
        os.close(fd)
        raise ValueError(f"Workspace source file changed, is linked, or is not regular: {name}")
    return fd


def _validate_directory_fd(directory_fd, display_path):
    before = os.fstat(directory_fd)
    for name in sorted(os.listdir(directory_fd)):
        try:
            info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError:
            raise ValueError(f"Workspace source changed during validation: {display_path / name}") from None
        if stat.S_ISLNK(info.st_mode):
            raise ValueError(f"Symlink is not allowed in autonomous workspace copy: {display_path / name}")
        if stat.S_ISDIR(info.st_mode):
            child_fd = _open_child_directory_nofollow(directory_fd, name, info)
            try:
                _validate_directory_fd(child_fd, display_path / name)
            finally:
                os.close(child_fd)
        elif stat.S_ISREG(info.st_mode):
            if info.st_nlink != 1:
                raise ValueError(f"Hard-linked workspace file is not allowed: {display_path / name}")
        else:
            raise ValueError(f"Special filesystem entry is not allowed in workspace copy: {display_path / name}")
    after = os.fstat(directory_fd)
    if _directory_signature(before) != _directory_signature(after):
        raise ValueError(f"Workspace directory changed during validation: {display_path}")


def reject_symlinks(root):
    """Reject symlinked path components, links, hard links and special files in a source tree."""
    root = Path(root)
    if root.is_symlink():
        raise ValueError("Symlink is not allowed as autonomous workspace source root.")
    fd, absolute = _open_directory_nofollow(root, "source root")
    try:
        _validate_directory_fd(fd, Path(absolute))
    finally:
        os.close(fd)


def _copy_directory_fd(source_fd, destination_fd, source_display):
    """Copy one directory using anchored descriptors and verify it stayed unchanged."""
    before = os.fstat(source_fd)
    names = sorted(os.listdir(source_fd))
    ignored = workspace_copy_ignore(str(source_display), names)
    for name in names:
        if name in ignored:
            continue
        try:
            info = os.stat(name, dir_fd=source_fd, follow_symlinks=False)
        except FileNotFoundError:
            raise ValueError(f"Workspace source changed during secure copy: {source_display / name}") from None
        if stat.S_ISLNK(info.st_mode):
            raise ValueError(f"Symlink is not allowed in autonomous workspace copy: {source_display / name}")
        if stat.S_ISDIR(info.st_mode):
            child_source_fd = _open_child_directory_nofollow(source_fd, name, info)
            try:
                os.mkdir(name, 0o755, dir_fd=destination_fd)
                child_destination_fd = os.open(
                    name,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
                    dir_fd=destination_fd,
                )
                try:
                    _copy_directory_fd(child_source_fd, child_destination_fd, source_display / name)
                    os.fchmod(child_destination_fd, 0o755)
                finally:
                    os.close(child_destination_fd)
            finally:
                os.close(child_source_fd)
        elif stat.S_ISREG(info.st_mode):
            if info.st_nlink != 1:
                raise ValueError(f"Hard-linked workspace file is not allowed: {source_display / name}")
            source_file_fd = _open_regular_file_nofollow(source_fd, name, info)
            try:
                before_file = os.fstat(source_file_fd)
                destination_file_fd = os.open(
                    name,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
                    0o600,
                    dir_fd=destination_fd,
                )
                try:
                    while True:
                        chunk = os.read(source_file_fd, 1024 * 1024)
                        if not chunk:
                            break
                        view = memoryview(chunk)
                        while view:
                            written = os.write(destination_file_fd, view)
                            if written <= 0:
                                raise OSError("Short write while copying autonomous workspace file.")
                            view = view[written:]
                    after_file = os.fstat(source_file_fd)
                    if _file_signature(before_file) != _file_signature(after_file):
                        raise ValueError(f"Workspace source file changed during secure copy: {source_display / name}")
                    mode = 0o755 if before_file.st_mode & 0o111 else 0o644
                    os.fchmod(destination_file_fd, mode)
                finally:
                    os.close(destination_file_fd)
            finally:
                os.close(source_file_fd)
        else:
            raise ValueError(f"Special filesystem entry is not allowed in workspace copy: {source_display / name}")
    after = os.fstat(source_fd)
    if _directory_signature(before) != _directory_signature(after):
        raise ValueError(f"Workspace directory changed during secure copy: {source_display}")


def copy_workspace_safely(source, destination):
    """Copy a workspace without following path components or racing source entries."""
    source = Path(source)
    if source.is_symlink():
        raise ValueError("Symlink is not allowed as autonomous workspace source root.")
    source_fd, source_absolute = _open_directory_nofollow(source, "source")
    destination_absolute = os.path.abspath(os.fspath(destination))
    destination_name = os.path.basename(destination_absolute)
    if not destination_name or destination_name in {".", ".."}:
        os.close(source_fd)
        raise ValueError("Autonomous workspace destination must name a new directory.")
    try:
        common = os.path.commonpath((source_absolute, destination_absolute))
    except ValueError:
        common = None
    if common == source_absolute:
        active = os.path.abspath(_ACTIVE_RUN_OUTPUT) if _ACTIVE_RUN_OUTPUT else None
        try:
            is_active_output = bool(active) and os.path.commonpath((active, destination_absolute)) == active
        except ValueError:
            is_active_output = False
        if not is_active_output:
            os.close(source_fd)
            raise ValueError("Workspace destination inside its source is allowed only under the active run output.")
    destination_parent_fd = None
    destination_created = False
    try:
        destination_parent_fd, _ = _open_directory_nofollow(os.path.dirname(destination_absolute), "destination parent")
        os.mkdir(destination_name, 0o700, dir_fd=destination_parent_fd)
        destination_created = True
        destination_fd = os.open(
            destination_name,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
            dir_fd=destination_parent_fd,
        )
        try:
            _copy_directory_fd(source_fd, destination_fd, Path(source_absolute))
            os.fchmod(destination_fd, 0o755)
        finally:
            os.close(destination_fd)
    except Exception:
        if destination_created:
            try:
                _remove_partial_workspace_at(destination_parent_fd, destination_name)
            except Exception as cleanup_error:
                raise RuntimeError(
                    "Workspace copy failed and descriptor-relative cleanup failed closed; "
                    "inspect the partial destination before retrying."
                ) from cleanup_error
        raise
    finally:
        if destination_parent_fd is not None:
            os.close(destination_parent_fd)
        os.close(source_fd)


def _remove_partial_workspace_at(parent_fd, name):
    """Remove a partial copy relative to its already-open parent, never by re-resolving a path."""
    if name in {"", ".", ".."} or os.path.basename(name) != name:
        raise ValueError("Partial workspace cleanup requires a single directory name.")
    if not getattr(shutil.rmtree, "avoids_symlink_attacks", False):
        raise RuntimeError(
            "Symlink-resistant descriptor-relative cleanup is unavailable; refusing a path-based fallback."
        )
    try:
        shutil.rmtree(name, dir_fd=parent_fd)
    except FileNotFoundError:
        return


def _archive_workspace_directory(directory_fd, archive, prefix, manifest):
    """Stream regular files into a ZIP without following workspace links."""
    before_directory = os.fstat(directory_fd)
    for name in sorted(os.listdir(directory_fd)):
        if (
            not name
            or name in {".", ".."}
            or "/" in name
            or "\\" in name
            or any(ord(character) < 32 for character in name)
        ):
            raise ValueError("Release workspace contains a non-portable path component.")
        relative = f"{prefix}/{name}" if prefix else name
        if relative == "autonomous_cycle/reports" or relative.startswith("autonomous_cycle/reports/"):
            continue
        info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        if stat.S_ISLNK(info.st_mode):
            raise ValueError(f"Release workspace symlink is not allowed: {relative}")
        if stat.S_ISDIR(info.st_mode):
            child_fd = _open_child_directory_nofollow(directory_fd, name, info)
            try:
                _archive_workspace_directory(child_fd, archive, relative, manifest)
            finally:
                os.close(child_fd)
        elif stat.S_ISREG(info.st_mode):
            file_fd = _open_regular_file_nofollow(directory_fd, name, info)
            try:
                before_file = os.fstat(file_fd)
                digest = hashlib.sha256()
                byte_count = 0
                zip_info = zipfile.ZipInfo(relative)
                zip_info.compress_type = zipfile.ZIP_DEFLATED
                file_mode = 0o755 if before_file.st_mode & 0o111 else 0o644
                zip_info.external_attr = (stat.S_IFREG | file_mode) << 16
                with archive.open(zip_info, "w") as zipped:
                    while True:
                        chunk = os.read(file_fd, 1024 * 1024)
                        if not chunk:
                            break
                        digest.update(chunk)
                        byte_count += len(chunk)
                        zipped.write(chunk)
                after_file = os.fstat(file_fd)
                if _file_signature(before_file) != _file_signature(after_file):
                    raise ValueError(f"Release workspace file changed while archiving: {relative}")
                manifest.append({
                    "path": relative,
                    "sha256": digest.hexdigest(),
                    "bytes": byte_count,
                })
            finally:
                os.close(file_fd)
        else:
            raise ValueError(f"Release workspace contains a special filesystem entry: {relative}")
    after_directory = os.fstat(directory_fd)
    if _directory_signature(before_directory) != _directory_signature(after_directory):
        raise ValueError(f"Release workspace directory changed while archiving: {prefix or '.'}")


def _create_release_artifacts(workspace):
    """Build a manifest and ZIP from descriptor-opened, non-linked workspace entries."""
    if _ACTIVE_RUN_OUTPUT_FD is None:
        raise RuntimeError("No descriptor-anchored autonomous run output is active.")
    workspace_fd, _ = _open_directory_nofollow(workspace, "release workspace")
    temporary = ".release-candidate-" + uuid.uuid4().hex + ".tmp"
    archive_fd = None
    try:
        flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
        archive_fd = os.open(temporary, flags, 0o600, dir_fd=_ACTIVE_RUN_OUTPUT_FD)
        manifest = []
        with os.fdopen(archive_fd, "w+b") as archive_file:
            archive_fd = None
            with zipfile.ZipFile(
                archive_file, mode="w", compression=zipfile.ZIP_DEFLATED, allowZip64=True
            ) as archive:
                _archive_workspace_directory(workspace_fd, archive, "", manifest)
            archive_file.flush()
            os.fsync(archive_file.fileno())
        _write_run_output_bytes(
            "release_manifest.json",
            json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8"),
        )
        os.link(
            temporary,
            "release_candidate.zip",
            src_dir_fd=_ACTIVE_RUN_OUTPUT_FD,
            dst_dir_fd=_ACTIVE_RUN_OUTPUT_FD,
            follow_symlinks=False,
        )
        os.unlink(temporary, dir_fd=_ACTIVE_RUN_OUTPUT_FD)
        return manifest
    except Exception:
        if archive_fd is not None:
            os.close(archive_fd)
        try:
            os.unlink(temporary, dir_fd=_ACTIVE_RUN_OUTPUT_FD)
        except OSError:
            pass
        raise
    finally:
        os.close(workspace_fd)


def safe_subprocess_env(workspace, source_env=None):
    """Build a minimal child environment without inherited credentials."""
    source = os.environ if source_env is None else source_env
    allowed = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TMP", "TEMP", "TMPDIR",
               "LANG", "LC_ALL", "LC_CTYPE", "TERM")
    env = {key: source[key] for key in allowed if source.get(key)}
    env["HOME"] = str(workspace)
    if source.get("USERPROFILE"):
        env["USERPROFILE"] = str(workspace)
    env["PYTHONNOUSERSITE"] = "1"
    return env

def parse_agent_command(command):
    """Parse an executable and arguments; shell syntax is intentionally unsupported."""
    try:
        argv = shlex.split(command)
    except ValueError as exc:
        raise ValueError(f"Invalid RESEARCH_AGENT_COMMAND: {exc}") from exc
    if not argv:
        raise ValueError("RESEARCH_AGENT_COMMAND must name an executable.")
    return argv

def container_agent_command(runtime, image, command, workspace):
    """Build a no-network container invocation; never execute the agent on host."""
    if Path(runtime).name not in {"docker", "podman"}:
        raise ValueError("Agent container runtime must be Docker or Podman.")
    # A mutable tag can silently change the code executed by an autonomous agent.
    # Require a content-addressed image so the runtime cannot pull a different build
    # under the same tag between review, test and execution.
    if not image or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:+-]*@sha256:[a-f0-9]{64}", image):
        raise ValueError("RESEARCH_AGENT_CONTAINER_IMAGE must be pinned by a lowercase sha256 digest.")
    workspace_fd, workspace_absolute = _open_directory_nofollow(workspace, "agent workspace")
    try:
        if not stat.S_ISDIR(os.fstat(workspace_fd).st_mode):
            raise ValueError("Agent workspace must be an existing directory.")
    finally:
        os.close(workspace_fd)
    workspace_path = Path(workspace_absolute)
    # Docker/Podman --mount uses comma-separated options; reject paths that could
    # inject additional mount options into the generated argument.
    if any(ch in str(workspace_path) for ch in (",", "\n", "\r")):
        raise ValueError("Agent workspace path contains unsupported mount syntax.")
    workspace=str(workspace_path)
    # On POSIX hosts, map the container process to the invoking non-root user.
    # This prevents a compromised agent from writing root-owned files through
    # the only writable bind mount. Refuse root execution rather than silently
    # running the agent with container UID 0.
    uid_getter = getattr(os, "getuid", None)
    gid_getter = getattr(os, "getgid", None)
    user_args = []
    if uid_getter is not None and gid_getter is not None:
        uid, gid = uid_getter(), gid_getter()
        if uid == 0:
            raise ValueError("Agent container must run under a non-root host identity.")
        user_args = ["--user", f"{uid}:{gid}"]
    # The container network flag does not constrain daemon-side image pulls.
    # Require the digest-pinned image to be preloaded; never pull it at agent launch.
    return [runtime,"run","--rm","-i",*user_args,"--pull=never","--network=none","--read-only","--cap-drop=ALL",
            "--security-opt=no-new-privileges","--pids-limit=256","--memory=4g","--cpus=2",
            "--tmpfs","/tmp:rw,nosuid,nodev,size=1g","--mount",f"type=bind,src={workspace},dst=/workspace,rw",
            "--workdir","/workspace",image,*command]
def _read_container_id_at(directory_fd):
    """Read a runtime-written container ID without following a cidfile symlink."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open("container.id", flags, dir_fd=directory_fd)
    except OSError:
        return ""
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return ""
        value = os.read(fd, 256).decode("ascii").strip()
    except (OSError, UnicodeError):
        return ""
    finally:
        os.close(fd)
    return value if re.fullmatch(r"[0-9a-f]{12,64}", value) else ""


def _runtime_cli(runtime, args, cwd, env):
    """Run a bounded, shell-free Docker/Podman control command.

    When cwd is the private /dev/fd/N control directory, explicitly inherit N.
    The directory descriptor is close-on-exec and otherwise disappears before
    Docker/Podman can resolve cwd or HOME on macOS.
    """
    try:
        run_options = {}
        descriptor_match = re.fullmatch(r"/dev/fd/([0-9]+)", str(cwd))
        if descriptor_match:
            run_options["pass_fds"] = (int(descriptor_match.group(1)),)
        return subprocess.run(
            [runtime, *args],
            shell=False,
            cwd=cwd,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=30,
            check=False,
            **run_options,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def _runtime_container_ids(runtime, label, cwd, env):
    """Return all IDs carrying this invocation's unique label, or None on uncertainty."""
    result = _runtime_cli(
        runtime, ["ps", "--all", "--quiet", "--filter", f"label={label}"], cwd, env
    )
    if result is None or result.returncode != 0:
        return None
    output = result.stdout or ""
    if isinstance(output, bytes):
        output = output.decode("utf-8", "replace")
    ids = [line.strip() for line in output.splitlines() if line.strip()]
    if any(not re.fullmatch(r"[0-9a-f]{12,64}", value) for value in ids):
        return None
    return list(dict.fromkeys(ids))


def run_container_process(command, runtime, output_dir, *, timeout, **run_kwargs):
    """Run a container and stop it if the client-side timeout expires.

    Docker/Podman may leave the daemon-side container running after the CLI is
    killed by subprocess.run(timeout=...). A unique runtime label identifies the
    invocation; the cidfile is retained as diagnostic evidence. Only IDs returned
    by the runtime's exact-label query are eligible for termination. If cleanup
    cannot be confirmed, return a distinct failure code and preserve the record.
    """
    if len(command) < 2 or command[0] != runtime or command[1] != "run":
        raise ValueError("Container process helper accepts only a generated Docker/Podman run command.")

    parent_fd, parent_absolute = _open_directory_nofollow(output_dir, "container control parent")
    control_name = ".container-control-" + uuid.uuid4().hex
    control_fd = None
    control_created = False
    preserve_control = False
    try:
        os.mkdir(control_name, 0o700, dir_fd=parent_fd)
        control_created = True
        control_fd = os.open(
            control_name,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
            dir_fd=parent_fd,
        )
        label = "autonomous-cycle-" + uuid.uuid4().hex
        run_kwargs = dict(run_kwargs)
        existing_pass_fds = tuple(run_kwargs.get("pass_fds", ()))
        # Keep the already-open control directory available to the child. Using
        # /dev/fd/<fd> for cwd, HOME and cidfile prevents a renamed/replaced
        # output pathname from redirecting host CLI file access.
        run_kwargs["pass_fds"] = tuple(dict.fromkeys((*existing_pass_fds, control_fd)))
        control_home = os.path.join("/dev/fd", str(control_fd))
        try:
            descriptor_info = os.fstat(control_fd)
        except OSError as exc:
            raise ValueError("Descriptor-backed container control paths are unavailable.") from exc
        if not stat.S_ISDIR(descriptor_info.st_mode):
            raise ValueError("Descriptor-backed container control descriptor is not a directory.")
        # macOS exposes inherited descriptors through its devfs /dev/fd namespace.
        # stat(/dev/fd/N) does not reliably report the same inode tuple as fstat(N)
        # on supported macOS runners, even though the descriptor itself remains
        # pinned and is explicitly inherited by the child. Keep the stronger alias
        # identity check on platforms where the namespace has stable stat identity.
        if sys.platform != "darwin":
            try:
                path_info = os.stat(control_home)
            except OSError as exc:
                raise ValueError("Descriptor-backed container control paths are unavailable.") from exc
            if (descriptor_info.st_dev, descriptor_info.st_ino) != (
                path_info.st_dev, path_info.st_ino
            ):
                raise ValueError("Descriptor-backed container control path does not identify the opened directory.")
        # Resolve the cidfile relative to the inherited directory descriptor.
        # On macOS /dev/fd/N works as cwd but is not reliably traversable as
        # /dev/fd/N/container.id. Relative resolution stays anchored to the open
        # directory and never reopens the mutable output pathname.
        cidfile = "container.id"
        wrapped = list(command)
        wrapped[2:2] = ["--cidfile", cidfile, "--label", label]
        runtime_env = dict(run_kwargs.get("env") or {})
        # The agent can create files inside its writable workspace while the
        # container is running. Never let host runtime CLI processes read
        # configuration or credential helpers from that workspace.
        runtime_env["HOME"] = control_home
        runtime_env["USERPROFILE"] = control_home
        for key in ("DOCKER_CONFIG", "XDG_CONFIG_HOME", "CONTAINERS_AUTH_FILE", "REGISTRY_AUTH_FILE"):
            runtime_env.pop(key, None)
        run_kwargs["env"] = runtime_env
        # All generated mount sources are absolute. Run the host CLI from its
        # private, descriptor-backed control directory, not the writable workspace.
        run_kwargs["cwd"] = control_home
        cwd = control_home
        env = runtime_env

        try:
            return subprocess.run(wrapped, shell=False, timeout=timeout, **run_kwargs)
        except subprocess.TimeoutExpired as exc:
            cid = _read_container_id_at(control_fd)
            ids = _runtime_container_ids(runtime, label, cwd, env)

            cleanup_confirmed = ids is not None
            if ids is not None:
                # Never kill an ID merely because it appeared in a mutable cidfile.
                # The runtime's exact-label query is the authorization boundary.
                for container_id in ids:
                    _runtime_cli(runtime, ["kill", container_id], cwd, env)
                remaining = _runtime_container_ids(runtime, label, cwd, env)
                cleanup_confirmed = remaining == []

            partial = exc.output or ""
            if isinstance(partial, bytes):
                partial = partial.decode("utf-8", "replace")
            if cleanup_confirmed:
                message = (
                    str(partial)
                    + f"\nContainer command exceeded {timeout} seconds. "
                    + "Runtime inspection confirmed no container with this invocation label remains."
                )
                return subprocess.CompletedProcess(wrapped, 124, stdout=message)

            preserve_control = True
            message = (
                str(partial)
                + f"\nContainer command exceeded {timeout} seconds. "
                + "Container cleanup could not be confirmed; inspect control directory "
                + f"{control_name!r} under the original opened output directory "
                + f"(normally {parent_absolute!r}; recorded ID: {cid or 'unavailable'}) and "
                + f"runtime label {label} before retrying."
            )
            return subprocess.CompletedProcess(wrapped, 125, stdout=message)
    finally:
        if control_fd is not None:
            if not preserve_control:
                try:
                    os.unlink("container.id", dir_fd=control_fd)
                except OSError:
                    pass
            os.close(control_fd)
        if control_created and not preserve_control:
            try:
                os.rmdir(control_name, dir_fd=parent_fd)
            except OSError:
                pass
        os.close(parent_fd)


def source_entry(provider, record):
    return {
      "provider":provider,
      "title":record.get("title") or record.get("display_name") or "",
      "doi":record.get("doi") or "",
      "year":record.get("publication_year") or record.get("year"),
      "url":record.get("id") or record.get("URL") or record.get("url") or "",
      "abstract":record.get("abstract") or record.get("abstract_inverted_index") or "",
      "authors":record.get("authorships") or record.get("author") or [],
      "retrieved_at":dt.datetime.now(dt.timezone.utc).isoformat()
    }
def search_openalex(query, limit):
    url="https://api.openalex.org/works?"+urllib.parse.urlencode({"search":query,"per-page":min(limit,100),"mailto":"research-qa@example.org"})
    d=get_json(url,CFG["request_timeout_seconds"])
    return [source_entry("OpenAlex",x) for x in d.get("results",[])]
def search_crossref(query, limit):
    url="https://api.crossref.org/works?"+urllib.parse.urlencode({"query":query,"rows":min(limit,100),"mailto":"research-qa@example.org"})
    d=get_json(url,CFG["request_timeout_seconds"])
    return [source_entry("Crossref",x) for x in d.get("message",{}).get("items",[])]
def search_semantic(query,limit):
    url="https://api.semanticscholar.org/graph/v1/paper/search?"+urllib.parse.urlencode({"query":query,"limit":min(limit,100),"fields":"title,year,abstract,externalIds,url,authors"})
    d=get_json(url,CFG["request_timeout_seconds"])
    out=[]
    for x in d.get("data",[]):
        out.append({"provider":"Semantic Scholar","title":x.get("title",""),"doi":(x.get("externalIds") or {}).get("DOI",""),
          "year":x.get("year"),"url":x.get("url",""),"abstract":x.get("abstract") or "",
          "authors":x.get("authors") or [],"retrieved_at":dt.datetime.now(dt.timezone.utc).isoformat()})
    return out
def dedupe(records):
    seen=set(); out=[]
    for r in records:
        key=(str(r.get("doi") or "").lower().replace("https://doi.org/","").strip() or re.sub(r"\W+"," ",r.get("title","").lower()).strip())
        if key and key not in seen: seen.add(key); out.append(r)
    return out
def run_tests(workspace, out, runtime, image):
    env=safe_subprocess_env(workspace)
    env["PYTHONPATH"]="/workspace/src"
    env["DISABLE_EMBEDDINGS"]="1"
    cmd=container_agent_command(runtime,image,["python","-m","pytest","-q","tests"],workspace)
    if not (workspace/"tests").exists(): return {"status":"not_run","reason":"No tests directory in isolated workspace"}
    p=run_container_process(cmd,runtime,out,timeout=7200,cwd=workspace,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    _write_run_output_text("test.log", p.stdout)
    return {"status":"passed" if p.returncode==0 else "failed","return_code":p.returncode,"log":"test.log","command":"pytest -q tests"}
def benchmark(workspace,out,runtime,image):
    # Execute existing benchmark tests; do not invent quality scores from absent gold labels.
    candidates=[workspace/"tests/test_large_scale_benchmark.py",workspace/"tests/test_multi_topic_suite.py"]
    existing=[str(p.relative_to(workspace)) for p in candidates if p.exists()]
    if not existing: return {"status":"not_run","reason":"No benchmark test modules found"}
    p=run_container_process(container_agent_command(runtime,image,["python","-m","pytest","-q",*existing],workspace),runtime,out,timeout=7200,cwd=workspace,env=safe_subprocess_env(workspace),text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    _write_run_output_text("benchmark.log", p.stdout)
    return {"status":"passed" if p.returncode==0 else "failed","return_code":p.returncode,"modules":existing,"log":"benchmark.log",
            "quality_note":"Passing benchmark code tests is not a retrieval-quality score. Gold-labelled topic runs are reported separately."}
def main():
    ap=argparse.ArgumentParser()
    g=ap.add_mutually_exclusive_group(required=True); g.add_argument("--prompt"); g.add_argument("--prompt-file")
    ap.add_argument("--workspace",default=str(ROOT)); ap.add_argument("--agent-command",default=os.getenv("RESEARCH_AGENT_COMMAND",""))
    args=ap.parse_args()
    prompt=args.prompt if args.prompt is not None else Path(args.prompt_file).read_text()
    if not prompt.strip(): raise SystemExit("Research prompt is empty.")
    runid=stamp()+"_"+safe_slug(prompt[:70])
    out, output_fd = _create_run_output(runid)
    global _ACTIVE_RUN_OUTPUT, _ACTIVE_RUN_OUTPUT_FD
    _ACTIVE_RUN_OUTPUT=out
    _ACTIVE_RUN_OUTPUT_FD=output_fd
    stages=[]
    def stage(name,status,detail): stages.append({"stage":name,"status":status,"detail":detail})
    # 1. Research
    records=[]; provider_results={}
    for name,fn in [("OpenAlex",search_openalex),("Crossref",search_crossref)]:
        try:
            got=fn(prompt,CFG["max_records_per_provider"]); records+=got
            provider_results[name]={"status":"passed","records":len(got)}
        except Exception as e:
            provider_results[name]={"status":"failed","error":str(e)}
    if os.getenv("SEMANTIC_SCHOLAR_API_KEY") or CFG.get("try_semantic_scholar",False):
        try:
            got=search_semantic(prompt,CFG["max_records_per_provider"]); records+=got
            provider_results["Semantic Scholar"]={"status":"passed","records":len(got)}
        except Exception as e: provider_results["Semantic Scholar"]={"status":"failed","error":str(e)}
    records=dedupe(records)
    write_json(out/"literature_evidence.json",records)
    stage("literature_research","passed" if records else "attention_required",{"providers":provider_results,"unique_records":len(records)})
    # 2. Integrity / evidence limits
    integrity=[]
    for r in records:
        doi=str(r.get("doi") or "")
        integrity.append({"title_present":bool(r.get("title")),"year_valid":isinstance(r.get("year"),int) and 1600<=r["year"]<=dt.datetime.now().year+1,
          "doi_present":bool(doi),"url_present":bool(r.get("url")),"provider":r["provider"]})
    stage("metadata_validation","passed" if records and all(x["title_present"] for x in integrity) else "attention_required",
          {"records_checked":len(integrity),"missing_titles":sum(not x["title_present"] for x in integrity)})
    # 3. Research synthesis & implementation spec; no unsupported claim of LLM synthesis.
    report={
      "prompt":prompt,"generated_at":dt.datetime.now(dt.timezone.utc).isoformat(),
      "research_summary":"Raw provider records are collected for this prompt. This runner does not generate a literature synthesis unless a configured research-agent backend is invoked.",
      "corpus_size":len(records),"providers":provider_results,
      "candidate_gaps":["Assess relevance against human-labelled judgements","Measure recall against a defined topic corpus","Test evidence alignment and contradiction handling","Measure full-text access and lawful coverage"],
      "implementation_plan":["Define acceptance criteria from the research prompt","Implement only in isolated workspace","Run unit/regression tests","Run benchmark tests and compare to a frozen baseline","Package only if all required gates pass"],
      "limitations":["Provider search is metadata-oriented","No full-text interpretation is claimed by this runner","No claim of novelty or superiority without external review"]
    }
    write_json(out/"research_and_gap_report.json",report)
    stage("research_synthesis_and_gap_analysis","drafted",{"file":"research_and_gap_report.json"})
    # 4. Isolated workspace
    # Preserve the caller-supplied path so the copy guard can reject a symlink root.
    src=Path(args.workspace)
    work=out/"isolated_workspace"
    copy_workspace_safely(src,work)
    stage("isolated_build_workspace","ready",{"path":"isolated_workspace","source_read_only":True})
    # 5. Build: optional coding agent adapter. Explicitly no agent = spec-only.
    build={"status":"build_not_executed","reason":"No RESEARCH_AGENT_COMMAND configured; no coding agent was invoked."}
    if args.agent_command:
        try:
            agent_argv=parse_agent_command(args.agent_command)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        runtime=shutil.which(os.getenv("RESEARCH_AGENT_CONTAINER_RUNTIME","docker"))
        image=os.getenv("RESEARCH_AGENT_CONTAINER_IMAGE","").strip()
        if not runtime or not image:
            build={"status":"blocked_container_unavailable","reason":"Host execution is disabled. Configure Docker/Podman and a prebuilt RESEARCH_AGENT_CONTAINER_IMAGE; no credentials or host filesystem are passed to agents."}
        else:
            report_dir=work/".codex-research"; report_dir.mkdir()
            write_json(report_dir/"gap_report.json", report)
            task=("Implement only in /workspace. Read .codex-research/gap_report.json. Preserve APIs; add tests. "
                  "Do not access external network, credentials, host files, or deploy. Prompt:\n"+prompt)
            container_cmd=container_agent_command(runtime,image,agent_argv,work)
            p=run_container_process(container_cmd,runtime,out,timeout=7200,input=task,text=True,cwd=work,env=safe_subprocess_env(work),stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            _write_run_output_text("build_agent.log", p.stdout)
            build={"status":"completed" if p.returncode==0 else "failed","return_code":p.returncode,"log":"build_agent.log",
                   "isolation":{"runtime":Path(runtime).name,"network":"disabled","root_filesystem":"read_only","writable_mount":"isolated_workspace_only","credentials":"not_inherited"}}
    write_json(out/"build_result.json",build); stage("implementation",build["status"],build)
    # 6. Test and benchmark isolated workspace
    runtime=shutil.which(os.getenv("RESEARCH_AGENT_CONTAINER_RUNTIME","docker"))
    image=os.getenv("RESEARCH_AGENT_CONTAINER_IMAGE","").strip()
    if build["status"]!="completed":
        tests={"status":"not_run","reason":"No code patch generated in this run."}
        bench={"status":"not_run","reason":"No code patch generated in this run."}
    elif not runtime or not image:
        tests={"status":"blocked_container_unavailable","reason":"Tests of isolated agent output are never executed on the host; Docker/Podman and an agent image are required."}
        bench={"status":"blocked_container_unavailable","reason":"Benchmark tests require the same isolated no-network container boundary."}
    else:
        tests=run_tests(work,out,runtime,image)
        bench=benchmark(work,out,runtime,image)
    stage("regression_tests",tests["status"],tests); stage("benchmark_validation",bench["status"],bench)
    # 7. Release gate
    passed=(build["status"]=="completed" and tests["status"]=="passed" and bench["status"]=="passed")
    release={"status":"local_release_candidate" if passed else "blocked","publish_target":"local_artifact_only",
      "public_deployment":False,"reason":"All build/test/benchmark gates passed" if passed else "Build, tests or benchmark gates incomplete/failed"}
    if passed:
        manifest = _create_release_artifacts(work)
    write_json(out/"release_gate.json",release); stage("local_publication",release["status"],release)
    final={"run_id":runid,"status":"passed" if passed else "incomplete_or_blocked","stages":stages,
           "artifacts":["literature_evidence.json","research_and_gap_report.json","build_result.json","test.log","benchmark.log","release_gate.json"],
           "autonomy_boundary":"Research collection and orchestration run automatically. AI code generation requires a configured local coding-agent command. Public deployment and production merge are disabled; local release candidate only.",
           "prompt":prompt}
    write_json(out/"cycle_summary.json",final)
    print(json.dumps(final,indent=2))
    result = 0 if passed else 2
    active_fd = _ACTIVE_RUN_OUTPUT_FD
    _ACTIVE_RUN_OUTPUT_FD = None
    _ACTIVE_RUN_OUTPUT = None
    if active_fd is not None:
        os.close(active_fd)
    return result
if __name__=="__main__": raise SystemExit(main())
