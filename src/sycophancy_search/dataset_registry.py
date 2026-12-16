"""Workspace-bound dataset records: every dataset belongs to exactly one project, and access fails closed.

Records live at ``<workspace>/datasets/<project_id>/<dataset_id>.json``. Each record states the
project it is bound to and carries a SHA-256 over its own canonical content. A read succeeds
only when

* both identifiers have the exact shape this module and :class:`WorkspaceStore` generate
  (caller input is never treated as a path),
* the file is a regular file (not a symlink) in that project's folder,
* the record's own ``workspace_binding.project_id`` equals the project asked for, and
* the record hash still matches.

Anything else, including a dataset that exists but belongs to another project, raises the
same :class:`DatasetAccessError`, so one workspace cannot even learn that another workspace's
dataset exists. Cell values are stored only when the stated terms allow it (see
:mod:`dataset_terms`); the raw file is never stored here.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
import copy
import hashlib
import json
import os
import re
import tempfile

from filelock import FileLock

from .dataset_terms import redact_profile, visibility

RECORD_SCHEMA = "formidable-dataset-record-v1"
_PROJECT = re.compile(r"project_[0-9a-f]{12}")
_DATASET = re.compile(r"dataset_[0-9a-f]{16}")
ACCESS_DENIED = "Dataset not found in this workspace."


class DatasetAccessError(PermissionError):
    """Access refused. The message is the same whether the dataset is missing or belongs elsewhere."""

    code = "access_denied"


class DatasetRecordError(ValueError):
    """A record could not be created from the given inputs."""


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _record_sha(record: Mapping[str, Any]) -> str:
    body = {k: v for k, v in record.items() if k != "record_sha256"}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def dataset_id_for(sha256: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{64}", str(sha256 or "")):
        raise DatasetRecordError("A dataset id needs the file's lowercase SHA-256.")
    return "dataset_" + sha256[:16]


class DatasetRegistry:
    """Per-project dataset records under a workspace root."""

    def __init__(self, workspace_root: str | Path, *, project_exists=None):
        self.root = Path(workspace_root).absolute() / "datasets"
        self.root.mkdir(parents=True, exist_ok=True)
        # Named like the workspace's own lock so workspace backups skip it.
        self._lock = FileLock(str(self.root.parent / ".workspace-datasets.lock"), timeout=30)
        # Optional callable(project_id) -> bool, e.g. backed by WorkspaceStore.get_project.
        self._project_exists = project_exists

    # ------------------------------------------------------------------ paths and checks
    def _project_dir(self, project_id: Any) -> Path:
        pid = str(project_id or "")
        if not _PROJECT.fullmatch(pid):
            raise DatasetAccessError(ACCESS_DENIED)
        if self._project_exists is not None:
            try:
                exists = bool(self._project_exists(pid))
            except (OSError, ValueError, KeyError):
                exists = False
            if not exists:
                raise DatasetAccessError(ACCESS_DENIED)
        return self.root / pid

    def _record_path(self, project_id: Any, dataset_id: Any) -> Path:
        folder = self._project_dir(project_id)
        did = str(dataset_id or "")
        if not _DATASET.fullmatch(did):
            raise DatasetAccessError(ACCESS_DENIED)
        return folder / f"{did}.json"

    def _write(self, path: Path, record: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".dataset-", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(record, handle, ensure_ascii=False, indent=1, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def _read_verified(self, project_id: str, path: Path) -> dict[str, Any]:
        if path.is_symlink() or not path.is_file():
            raise DatasetAccessError(ACCESS_DENIED)
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            raise DatasetAccessError(ACCESS_DENIED) from None
        if not isinstance(record, dict) or record.get("schema") != RECORD_SCHEMA:
            raise DatasetAccessError(ACCESS_DENIED)
        if (record.get("workspace_binding") or {}).get("project_id") != project_id:
            raise DatasetAccessError(ACCESS_DENIED)
        if record.get("dataset_id") != path.stem or record.get("record_sha256") != _record_sha(record):
            raise DatasetAccessError(ACCESS_DENIED)
        return record

    # ------------------------------------------------------------------ public API
    def register(self, project_id: str, profile: Mapping[str, Any], provenance: Mapping[str, Any],
                 terms: Mapping[str, Any], *, validation: Mapping[str, Any] | None = None,
                 links: list[Mapping[str, Any]] | None = None) -> dict[str, Any]:
        """Bind a profiled dataset to one project. Re-registering the same file updates that record."""
        if provenance.get("sha256") != profile.get("sha256"):
            raise DatasetRecordError("Provenance does not belong to this dataset (SHA-256 differs).")
        if validation is not None and validation.get("dataset_sha256") not in (None, profile.get("sha256")):
            raise DatasetRecordError("Validation report does not belong to this dataset (SHA-256 differs).")
        did = dataset_id_for(str(profile.get("sha256")))
        with self._lock:
            path = self._record_path(project_id, did)
            created_at = _now()
            if path.exists():
                created_at = self._read_verified(str(project_id), path).get("created_at", created_at)
            record = {
                "schema": RECORD_SCHEMA,
                "dataset_id": did,
                "workspace_binding": {"project_id": str(project_id), "bound_at": _now(),
                                      "rule": "readable only from this project; other projects are refused"},
                "created_at": created_at,
                "updated_at": _now(),
                "file_name": profile.get("file_name"),
                "sha256": profile.get("sha256"),
                "profile": redact_profile(profile, terms, purpose="saved"),
                "provenance": {k: v for k, v in provenance.items() if k != "manifest"},
                "provenance_manifest_sha256": (provenance.get("manifest") or {}).get("manifest_sha256"),
                "terms": dict(terms),
                "visibility": visibility(terms),
                "validation": copy.deepcopy(dict(validation)) if validation else None,
                "links": [copy.deepcopy(dict(link)) for link in (links or [])],
            }
            record["record_sha256"] = _record_sha(record)
            self._write(path, record)
            return record

    def get(self, project_id: str, dataset_id: str) -> dict[str, Any]:
        """Return a record bound to ``project_id``; anything else raises :class:`DatasetAccessError`."""
        path = self._record_path(project_id, dataset_id)
        return self._read_verified(str(project_id), path)

    def list(self, project_id: str, *, include_restricted: bool = False) -> list[dict[str, Any]]:
        """Records of one project. Restricted datasets are listed only when asked for explicitly."""
        folder = self._project_dir(project_id)
        if not folder.is_dir() or folder.is_symlink():
            return []
        rows = []
        for path in sorted(folder.glob("dataset_*.json")):
            try:
                record = self._read_verified(str(project_id), path)
            except DatasetAccessError:
                continue  # unreadable or foreign records are skipped, never shown
            if record["visibility"]["restricted"] and not include_restricted:
                continue
            rows.append(record)
        return rows

    def update(self, project_id: str, dataset_id: str, *, validation: Mapping[str, Any] | None = None,
               links: list[Mapping[str, Any]] | None = None) -> dict[str, Any]:
        with self._lock:
            path = self._record_path(project_id, dataset_id)
            record = self._read_verified(str(project_id), path)
            if validation is not None:
                if validation.get("dataset_sha256") not in (None, record["sha256"]):
                    raise DatasetRecordError("Validation report does not belong to this dataset.")
                record["validation"] = copy.deepcopy(dict(validation))
            if links is not None:
                record["links"] = [copy.deepcopy(dict(link)) for link in links]
            record["updated_at"] = _now()
            record["record_sha256"] = _record_sha(record)
            self._write(path, record)
            return record
