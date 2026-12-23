"""Strict SHA-256 manifest guarding benchmark and label fixtures against accidental change.

Benchmark scripts legitimately regenerate some outputs, so the manifest does not
forbid change; it makes change explicit. ``verify_fixture_manifest`` reports
every modified, missing, unlisted or unsafe fixture, and the manifest can only
be refreshed through ``build_fixture_manifest`` with a stated reason (an
explicit file list must cover every discovered fixture: partial refreshes that
silently drop fixtures from the manifest are refused).

The manifest detects accidental changes; it is not a signature, reviewer
attestation, or proof that labels are scientifically valid.

Fixture paths are restricted to regular files below benchmark/ or data/.
Symlinks, special files, traversal paths, malformed manifests and duplicate
JSON keys fail closed. CRLF is normalized to LF before hashing so Windows
checkout conversion does not create false modifications.
"""
from __future__ import annotations

import json
import os
import re
import stat
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

MANIFEST_RELATIVE_PATH = "benchmark/FIXTURE_MANIFEST.json"
FIXTURE_DIRECTORIES = ("benchmark", "data")
FIXTURE_SUFFIXES = frozenset({".csv", ".json", ".ris"})
MANIFEST_SCHEMA_VERSION = 1
_DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")
_MANIFEST_FIELDS = frozenset({
    "schema_version", "purpose", "digest", "updated_at", "update_reason", "files"
})
_DIGEST_DESCRIPTION = "sha256 over file bytes with CRLF normalized to LF"


def _root_path(root: Path) -> Path:
    root = Path(root)
    try:
        metadata = root.lstat()
    except OSError as exc:
        raise ValueError(f"Fixture root is unavailable: {root}") from exc
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise ValueError("Fixture root must be a real directory, not a symlink or special file")
    try:
        return root.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"Fixture root cannot be resolved: {root}") from exc


def _validate_fixture_name(
    name: Any, *, allow_manifest: bool = False, data_suffix_only: bool = True
) -> tuple[str, ...]:
    """Validate a manifest path; ``data_suffix_only=False`` admits pinned non-data files.

    Discovery only ever finds data fixtures (.csv/.json/.ris). A manifest may
    additionally *pin* protocol-critical files under benchmark/ or data/ (for
    example an adjudication-dataset preparation script or its README) so that a
    change to them is surfaced as a modification too.
    """
    if not isinstance(name, str) or not name or "\x00" in name:
        raise ValueError("Fixture paths must be non-empty strings")
    if "\\" in name or name.startswith("/") or PureWindowsPath(name).is_absolute() or PureWindowsPath(name).drive:
        raise ValueError(f"Fixture path must be a relative POSIX path: {name!r}")
    parts = tuple(name.split("/"))
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError(f"Fixture path contains an unsafe path component: {name!r}")
    if allow_manifest and name == MANIFEST_RELATIVE_PATH:
        return parts
    if parts[0] not in FIXTURE_DIRECTORIES:
        raise ValueError(f"Fixture path must be below benchmark/ or data/: {name!r}")
    if name == MANIFEST_RELATIVE_PATH:
        raise ValueError("The fixture manifest cannot list itself")
    if data_suffix_only and PurePosixPath(name).suffix.lower() not in FIXTURE_SUFFIXES:
        raise ValueError(f"Unsupported benchmark fixture type: {name!r}")
    return parts


def _path_state(root: Path, name: str, *, allow_manifest: bool = False) -> tuple[str, Path | None]:
    parts = _validate_fixture_name(name, allow_manifest=allow_manifest, data_suffix_only=False)
    current = root
    for index, part in enumerate(parts):
        current = current / part
        try:
            metadata = current.lstat()
        except FileNotFoundError:
            return "missing", None
        except OSError:
            return "unsafe", None
        if stat.S_ISLNK(metadata.st_mode):
            return "unsafe", None
        if index < len(parts) - 1:
            if not stat.S_ISDIR(metadata.st_mode):
                return "unsafe", None
        elif not stat.S_ISREG(metadata.st_mode):
            return "unsafe", None
    return "regular", current


def fixture_digest(path: Path) -> str:
    """Hash file bytes after CRLF-to-LF normalization."""
    return sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _scan_fixtures(
    root: Path, *, excluded_paths: set[str] | None = None
) -> tuple[list[str], list[str]]:
    found: list[str] = []
    unsafe: list[str] = []
    excluded = {MANIFEST_RELATIVE_PATH}
    excluded.update(excluded_paths or set())

    def onerror(error: OSError) -> None:
        filename = getattr(error, "filename", None)
        if filename:
            try:
                unsafe.append(Path(filename).relative_to(root).as_posix())
            except ValueError:
                unsafe.append(str(filename))
        else:
            unsafe.append("<unreadable-fixture-directory>")

    for directory in FIXTURE_DIRECTORIES:
        base = root / directory
        try:
            metadata = base.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            unsafe.append(directory)
            continue
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            unsafe.append(directory)
            continue

        for current, directory_names, file_names in os.walk(
            base, topdown=True, followlinks=False, onerror=onerror
        ):
            current_path = Path(current)
            for name in list(directory_names):
                candidate = current_path / name
                relative = candidate.relative_to(root).as_posix()
                try:
                    child = candidate.lstat()
                except OSError:
                    unsafe.append(relative)
                    directory_names.remove(name)
                    continue
                if stat.S_ISLNK(child.st_mode) or not stat.S_ISDIR(child.st_mode):
                    unsafe.append(relative)
                    directory_names.remove(name)
                elif relative == "data/workspace":
                    # The app's git-ignored user data (projects, drafts) is never a fixture.
                    directory_names.remove(name)

            for name in file_names:
                candidate = current_path / name
                relative = candidate.relative_to(root).as_posix()
                if relative in excluded or PurePosixPath(name).suffix.lower() not in FIXTURE_SUFFIXES:
                    continue
                try:
                    child = candidate.lstat()
                except OSError:
                    unsafe.append(relative)
                    continue
                if stat.S_ISLNK(child.st_mode) or not stat.S_ISREG(child.st_mode):
                    unsafe.append(relative)
                    continue
                try:
                    _validate_fixture_name(relative)
                except ValueError:
                    unsafe.append(relative)
                    continue
                found.append(relative)

    return sorted(set(found)), sorted(set(unsafe))


def discover_fixtures(root: Path) -> list[str]:
    """Return sorted fixture paths; reject symlinks and special fixture entries."""
    root = _root_path(root)
    found, unsafe = _scan_fixtures(root)
    if unsafe:
        raise ValueError(f"Unsafe benchmark fixture entries: {unsafe}")
    return found


def build_fixture_manifest(
    root: Path, *, reason: str, files: list[str] | None = None
) -> dict[str, Any]:
    """Create a manifest; every deliberate refresh requires a recorded reason."""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("Updating the fixture manifest requires a stated reason")
    root = _root_path(root)
    discovered, unsafe = _scan_fixtures(root)
    if unsafe:
        raise ValueError(f"Cannot build a manifest with unsafe fixture entries: {unsafe}")

    if files is None:
        selected = discovered
    else:
        if not isinstance(files, (list, tuple)):
            raise ValueError("files must be a list or tuple of fixture paths")
        selected = list(files)
        for name in selected:
            _validate_fixture_name(name, data_suffix_only=False)
        if len(selected) != len(set(selected)):
            raise ValueError("Fixture manifest input contains duplicate paths")
        selected = sorted(selected)
        omitted = sorted(set(discovered) - set(selected))
        if omitted:
            # A refresh may pin extra in-scope files, but may never silently
            # drop a discovered data fixture from integrity checking.
            raise ValueError(
                "Explicit fixture paths must include every discovered fixture "
                f"(omitted={omitted})"
            )

    digests: dict[str, str] = {}
    for name in selected:
        state, path = _path_state(root, name)
        if state != "regular" or path is None:
            raise ValueError(f"Fixture path is not a regular non-symlink file: {name!r}")
        digests[name] = fixture_digest(path)

    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "purpose": "Detect accidental modification of benchmark and label fixtures.",
        "digest": _DIGEST_DESCRIPTION,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "update_reason": reason.strip(),
        "files": digests,
    }


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON object key in fixture manifest: {key!r}")
        result[key] = value
    return result


def _manifest_relative_path(root: Path, manifest_path: Path | None) -> str:
    if manifest_path is None:
        return MANIFEST_RELATIVE_PATH
    candidate = Path(manifest_path)
    raw = str(manifest_path)
    if "\\" in raw or PureWindowsPath(raw).drive:
        raise ValueError("Manifest path must use a relative POSIX path inside the fixture root")
    if candidate.is_absolute():
        try:
            relative = candidate.relative_to(root)
        except ValueError:
            # ``root`` is resolved; resolve only the parent so an aliased root
            # (e.g. macOS /var -> /private/var) still matches, while a symlinked
            # manifest file itself is still rejected by _path_state.
            try:
                relative = (candidate.parent.resolve() / candidate.name).relative_to(root)
            except (OSError, ValueError) as exc:
                raise ValueError("Manifest path must remain inside the fixture root") from exc
    else:
        relative = candidate
    name = relative.as_posix()
    parts = _validate_fixture_name(name, allow_manifest=True)
    if not name.endswith(".json"):
        raise ValueError("Manifest path must end in .json")
    return "/".join(parts)


def _load_manifest(path: Path) -> dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8")
        manifest = json.loads(raw, object_pairs_hook=_unique_object)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"Fixture manifest cannot be parsed safely: {exc}") from exc

    if not isinstance(manifest, dict) or set(manifest) != _MANIFEST_FIELDS:
        raise ValueError("Fixture manifest has missing or unknown top-level fields")
    version = manifest["schema_version"]
    if type(version) is not int or version != MANIFEST_SCHEMA_VERSION:
        raise ValueError("Fixture manifest uses an unsupported schema_version")
    if manifest["purpose"] != "Detect accidental modification of benchmark and label fixtures.":
        raise ValueError("Fixture manifest purpose is missing or unsupported")
    if manifest["digest"] != _DIGEST_DESCRIPTION:
        raise ValueError("Fixture manifest digest description is missing or unsupported")
    reason = manifest["update_reason"]
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("Fixture manifest update_reason must be non-empty")
    timestamp = manifest["updated_at"]
    if not isinstance(timestamp, str) or not timestamp.strip():
        raise ValueError("Fixture manifest updated_at must be an ISO-8601 timestamp")
    try:
        parsed_timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Fixture manifest updated_at must be an ISO-8601 timestamp") from exc
    if parsed_timestamp.tzinfo is None or parsed_timestamp.utcoffset() is None:
        raise ValueError("Fixture manifest updated_at must include a timezone")

    expected = manifest["files"]
    if not isinstance(expected, dict):
        raise ValueError("Fixture manifest files must be an object")
    for name, digest in expected.items():
        _validate_fixture_name(name, data_suffix_only=False)
        if not isinstance(digest, str) or not _DIGEST_RE.fullmatch(digest):
            raise ValueError(f"Fixture digest for {name!r} must be 64 lowercase hexadecimal characters")
    return manifest


def verify_fixture_manifest(
    root: Path, manifest_path: Path | None = None
) -> dict[str, Any]:
    """Verify every listed fixture and report missing, modified, unlisted or unsafe paths."""
    root = _root_path(root)
    manifest_name = _manifest_relative_path(root, manifest_path)
    state, manifest_file = _path_state(root, manifest_name, allow_manifest=True)
    if state != "regular" or manifest_file is None:
        raise ValueError("Fixture manifest must be a regular non-symlink file inside the fixture root")
    manifest = _load_manifest(manifest_file)

    modified: list[str] = []
    missing: list[str] = []
    unsafe: list[str] = []
    for name, expected_digest in sorted(manifest["files"].items()):
        state, path = _path_state(root, name)
        if state == "missing":
            missing.append(name)
        elif state == "unsafe" or path is None:
            unsafe.append(name)
        elif fixture_digest(path) != expected_digest:
            modified.append(name)

    discovered, scan_unsafe = _scan_fixtures(root, excluded_paths={manifest_name})
    unsafe = sorted(set(unsafe + scan_unsafe))
    unlisted = sorted(set(discovered) - set(manifest["files"]))
    return {
        "valid": not (modified or missing or unlisted or unsafe),
        "checked": len(manifest["files"]),
        "modified": modified,
        "missing": missing,
        "unlisted": unlisted,
        "unsafe": unsafe,
    }


def pinned_manifest_files(root: Path, manifest_path: Path | None = None) -> list[str]:
    """Return every path a refresh must keep: discovered fixtures plus still-present pins.

    Used by ``scripts/verify_benchmark_fixtures.py --update`` so that a refresh
    does not silently drop pinned non-data files (they are dropped only when the
    file itself no longer exists, which the stated reason must then explain).
    """
    root = _root_path(root)
    discovered = discover_fixtures(root)
    manifest_name = _manifest_relative_path(root, manifest_path)
    state, manifest_file = _path_state(root, manifest_name, allow_manifest=True)
    if state == "missing":
        return discovered
    if state != "regular" or manifest_file is None:
        raise ValueError("Fixture manifest must be a regular non-symlink file inside the fixture root")
    manifest = _load_manifest(manifest_file)
    kept = set(discovered)
    for name in manifest["files"]:
        file_state, _ = _path_state(root, name)
        if file_state == "regular":
            kept.add(name)
        elif file_state == "unsafe":
            raise ValueError(f"Pinned fixture path is not a regular non-symlink file: {name!r}")
    return sorted(kept)
