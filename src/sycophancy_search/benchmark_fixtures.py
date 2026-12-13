"""SHA-256 manifest guarding benchmark and label fixtures against accidental change.

Benchmark scripts legitimately regenerate some outputs, so the manifest does not
forbid change; it makes change explicit. ``verify_fixture_manifest`` reports
every modified, missing or unlisted fixture, and the manifest can only be
refreshed through ``build_fixture_manifest`` with a stated reason.

Digests are computed over bytes with CRLF normalized to LF so that a Windows
checkout with line-ending conversion does not report false modifications.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any

MANIFEST_RELATIVE_PATH = "benchmark/FIXTURE_MANIFEST.json"
FIXTURE_DIRECTORIES = ("benchmark", "data")
FIXTURE_SUFFIXES = frozenset({".csv", ".json", ".ris"})
MANIFEST_SCHEMA_VERSION = 1


def fixture_digest(path: Path) -> str:
    return sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def discover_fixtures(root: Path) -> list[str]:
    """Data fixtures under the benchmark/ and data/ trees, as sorted POSIX paths."""
    root = Path(root)
    found = []
    for directory in FIXTURE_DIRECTORIES:
        base = root / directory
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if path.is_file() and not path.is_symlink() and path.suffix.lower() in FIXTURE_SUFFIXES:
                relative = path.relative_to(root).as_posix()
                if relative != MANIFEST_RELATIVE_PATH:
                    found.append(relative)
    return sorted(found)


def build_fixture_manifest(root: Path, *, reason: str, files: list[str] | None = None) -> dict[str, Any]:
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("Updating the fixture manifest requires a stated reason")
    root = Path(root)
    files = sorted(files if files is not None else discover_fixtures(root))
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "purpose": "Detect accidental modification of benchmark and label fixtures.",
        "digest": "sha256 over file bytes with CRLF normalized to LF",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "update_reason": reason.strip(),
        "files": {name: fixture_digest(root / name) for name in files},
    }


def verify_fixture_manifest(root: Path, manifest_path: Path | None = None) -> dict[str, Any]:
    root = Path(root)
    manifest_path = Path(manifest_path) if manifest_path else root / MANIFEST_RELATIVE_PATH
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != MANIFEST_SCHEMA_VERSION or not isinstance(manifest.get("files"), dict):
        raise ValueError("Fixture manifest is malformed or uses an unsupported schema_version")
    expected: dict[str, str] = manifest["files"]
    modified, missing = [], []
    for name, digest in sorted(expected.items()):
        path = root / name
        if not path.is_file():
            missing.append(name)
        elif fixture_digest(path) != digest:
            modified.append(name)
    unlisted = sorted(set(discover_fixtures(root)) - set(expected))
    return {
        "valid": not (modified or missing or unlisted),
        "checked": len(expected),
        "modified": modified,
        "missing": missing,
        "unlisted": unlisted,
    }
