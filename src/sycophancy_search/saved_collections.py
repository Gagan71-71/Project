"""Persistent Saved Research Collections with provenance-preserving records.

This module is the storage/service foundation for the Saved workspace. It deliberately
stores source records as supplied: identifiers, facet, access, licence and provenance
are not reconstructed or silently discarded. It does not interpret scientific claims.

Project collections live in ``<workspace>/research_maps/<project>/collections`` (see
:func:`project_collections`). That folder is already covered by workspace backup and
restore, per-workspace export, deletion and tenant isolation, so collections follow the
same rules as research maps.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from filelock import FileLock

from .facets.schema import normalize_doi
from .scholarly_identity import normalize_pmid, record_kind
from .unified_research_item import FACETS, UnifiedResearchItem


SCHEMA = "formidable.saved-collection"
SCHEMA_VERSION = 1
_ID_RE = re.compile(r"^collection_[0-9a-f]{12}$")
_RECORD_ID_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,512}$")
_PROJECT_ID_RE = re.compile(r"^project_[0-9a-f]{12}$")
MAX_RECORDS = 5000
MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_TAGS = 20

# What a researcher should be able to see about a saved record. Absent values are
# reported as unavailable by describe_record; they are never filled in.
RECORD_FIELDS = ("title", "facet", "provider", "identifiers", "people", "published", "venue", "source_url", "summary",
                 "evidence_chunks", "claims", "study_design", "population", "intervention", "comparator", "outcome",
                 "effect_estimates", "limitations", "provenance", "access_status", "license_status", "retrieval")


class CollectionCorrupted(ValueError):
    """A collection file exists but cannot be read. Nothing was changed."""


class CollectionNotFound(FileNotFoundError):
    """No collection has this id."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_name(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Collection name must be a non-empty string.")
    name = value.strip()
    if len(name) > 200 or any(ord(ch) < 32 for ch in name):
        raise ValueError("Collection name must be at most 200 printable characters.")
    return name


def _record_id(record: Mapping[str, Any]) -> str:
    value = record.get("record_id") or record.get("id")
    if not isinstance(value, str) or not _RECORD_ID_RE.fullmatch(value):
        raise ValueError("Every saved record needs a stable, non-empty record_id (or id).")
    return value


def _clean_tags(tags: Any) -> list[str]:
    if isinstance(tags, str) or not isinstance(tags, Iterable):
        raise ValueError("Tags must be a list of short labels.")
    out: list[str] = []
    for tag in tags:
        if not isinstance(tag, str) or not tag.strip() or len(tag.strip()) > 60 or any(ord(c) < 32 for c in tag):
            raise ValueError("Each tag must be 1 to 60 printable characters.")
        if tag.strip().casefold() not in {t.casefold() for t in out}:
            out.append(tag.strip())
    if len(out) > MAX_TAGS:
        raise ValueError(f"A collection can have at most {MAX_TAGS} tags.")
    return out


def _clean_description(value: Any) -> str:
    if not isinstance(value, str) or len(value) > 5000:
        raise ValueError("Description must be a string of at most 5000 characters.")
    return value.strip()


def work_keys(record: Mapping[str, Any]) -> set[str]:
    """Exact-identifier keys for the same work. Facet and record kind are part of the key.

    A dataset never matches an article, and a preprint never matches its published article.
    """
    ids = record.get("identifiers") if isinstance(record.get("identifiers"), Mapping) else {}
    facet = str(record.get("facet") or "unspecified")
    kind = record_kind({**record, "doi": record.get("doi") or ids.get("doi")}) if facet in {"articles", "unspecified"} else facet
    keys = set()
    for name in ("doi", "dataset_doi"):
        doi = normalize_doi(record.get(name) or ids.get(name))
        if doi:
            keys.add(f"{facet}:{kind}:doi:{doi}")
    pmid = normalize_pmid(record.get("pmid") or ids.get("pmid"))
    if pmid:
        keys.add(f"{facet}:{kind}:pmid:{pmid}")
    return keys


def _source_summary(record: Mapping[str, Any]) -> dict[str, Any]:
    """The source-specific part of a duplicate, kept so no provider's provenance is lost."""
    return {k: record.get(k) for k in ("record_id", "provider", "source", "identifiers", "doi", "pmid", "source_url", "url",
                                       "provenance", "access_status", "license_status", "license_evidence", "retrieval")
            if record.get(k) not in (None, "", {}, [])}


def record_from_item(item: UnifiedResearchItem, *, ranked: Mapping[str, Any] | None = None,
                     query: str = "") -> dict[str, Any]:
    """Turn a search result from any facet into a saved record, keeping its facet and ranking signals."""
    record = item.to_model_record()
    record["provider"] = item.provider
    if ranked:
        record["retrieval"] = {k: ranked[k] for k in ("rank", "relevance", "credibility", "why_retrieved") if k in ranked}
        if query:
            record["retrieval"]["query"] = query
    return json.loads(json.dumps(record, ensure_ascii=False, allow_nan=False, default=str))


def record_from_paper(paper: Mapping[str, Any]) -> dict[str, Any]:
    """Turn a paper saved to a project into a collection record with a stable id."""
    row = {k: v for k, v in dict(paper).items() if v is not None}
    # ``saved_<hex>`` is new on every save, so it cannot identify the paper.
    if re.fullmatch(r"saved_[0-9a-f]{12}", str(row.get("id") or "")):
        row["project_saved_item_id"] = row.pop("id")
    facet = str(row.get("facet") or "articles")
    sources = row.get("sources")
    provider = row.get("provider") or row.get("source") or (", ".join(map(str, sources)) if isinstance(sources, list) else sources)
    item = UnifiedResearchItem.from_native(row, facet=facet if facet in FACETS else "articles", provider=provider or "unknown")
    return record_from_item(item)


def describe_record(record: Mapping[str, Any]) -> dict[str, Any]:
    """Which expected fields this record has. Missing ones are named, not guessed."""
    extension = record.get("extension") if isinstance(record.get("extension"), Mapping) else {}
    dates = record.get("dates") if isinstance(record.get("dates"), Mapping) else {}
    pico = record.get("pico") if isinstance(record.get("pico"), Mapping) else {}
    aliases = {"summary": record.get("abstract"), "people": record.get("authors"), "source_url": record.get("url"),
               "published": dates.get("published") or record.get("year"), "venue": extension.get("venue"),
               "study_design": extension.get("study_design"), "provider": record.get("source"),
               "population": pico.get("population"), "intervention": pico.get("intervention"),
               "comparator": pico.get("comparator"), "outcome": pico.get("outcome")}
    empty = (None, "", "unknown", [], {})
    present = [f for f in RECORD_FIELDS if record.get(f) not in empty or aliases.get(f) not in empty]
    return {"available": present, "unavailable": [f for f in RECORD_FIELDS if f not in present]}


def project_collections(workspace_root: str | os.PathLike, project_id: str) -> "SavedCollectionStore":
    """The collection store of one project. The caller must already have checked access to the project."""
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise ValueError("Invalid project id.")
    base = Path(workspace_root) / "research_maps" / project_id
    for folder in (base.parent, base):
        if folder.is_symlink():
            raise ValueError("Collection folders cannot be symlinks.")
    return SavedCollectionStore(base / "collections")


class SavedCollectionStore:
    """Atomic JSON-backed collection store; one file and lock per collection.

    The directory is created on demand. Collection identifiers are generated by this
    store and validated before being used in paths. JSON writes use a private temporary
    file, fsync, and atomic replace so an interrupted write cannot truncate a collection.
    """

    def __init__(self, directory: str | os.PathLike = "data/workspace/saved_collections"):
        self.directory = Path(directory)
        self._check_directory()
        self.directory.mkdir(parents=True, exist_ok=True)

    def _check_directory(self) -> None:
        if self.directory.is_symlink():
            raise ValueError("Collection folders cannot be symlinks.")

    def _path(self, collection_id: str) -> Path:
        if not isinstance(collection_id, str) or not _ID_RE.fullmatch(collection_id):
            raise ValueError("Invalid collection id.")
        self._check_directory()
        target = self.directory / f"{collection_id}.json"
        # The lock and previous-version files are opened too, so they get the same check.
        if any(Path(str(target) + suffix).is_symlink() for suffix in ("", ".lock", ".previous")):
            raise ValueError("Collection files cannot be symlinks.")
        return target

    def _previous_path(self, collection_id: str) -> Path:
        return Path(str(self._path(collection_id)) + ".previous")

    def _lock(self, collection_id: str) -> FileLock:
        return FileLock(str(self._path(collection_id)) + ".lock", timeout=10)

    def _require(self, collection_id: str) -> None:
        """Fail before locking, so an unknown id leaves no lock file behind."""
        if not self._path(collection_id).exists():
            raise CollectionNotFound("Collection not found.")

    def _load(self, path: Path, collection_id: str) -> dict[str, Any]:
        def reject(name: str) -> None:
            raise ValueError(f"{name} is not valid JSON.")
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                raise ValueError("The file is larger than a collection can be.")
            value = json.loads(path.read_text(encoding="utf-8"), parse_constant=reject)
            self._validate(value, collection_id)
        except FileNotFoundError:
            raise CollectionNotFound("Collection not found.") from None
        except (ValueError, RecursionError) as exc:  # JSONDecodeError and UnicodeDecodeError are ValueErrors
            raise CollectionCorrupted(f"This collection cannot be read: {exc}") from exc
        return value

    def _read(self, collection_id: str) -> dict[str, Any]:
        return self._load(self._path(collection_id), collection_id)

    @staticmethod
    def _validate(value: Any, expected_id: str | None = None) -> None:
        if not isinstance(value, dict) or value.get("schema") != SCHEMA:
            raise ValueError("Invalid saved collection document.")
        if value.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("Unsupported saved collection schema version.")
        collection_id = value.get("id")
        if not isinstance(collection_id, str) or not _ID_RE.fullmatch(collection_id):
            raise ValueError("Invalid collection identity.")
        if expected_id is not None and collection_id != expected_id:
            raise ValueError("Collection identity does not match its filename.")
        _clean_name(value.get("name"))
        records = value.get("records")
        if not isinstance(records, list):
            raise ValueError("Collection records must be a list.")
        seen: set[str] = set()
        for record in records:
            if not isinstance(record, dict):
                raise ValueError("Saved records must be objects.")
            rid = _record_id(record)
            if rid in seen:
                raise ValueError("Collection contains duplicate record ids.")
            seen.add(rid)
        if len(records) > MAX_RECORDS:
            raise ValueError(f"A collection can hold at most {MAX_RECORDS} records.")
        if not isinstance(value.get("description"), str):
            raise ValueError("Collection description must be a string.")
        _clean_tags(value.get("tags", []))
        if not isinstance(value.get("archived", False), bool):
            raise ValueError("archived must be true or false.")
        alternates = value.get("alternate_sources", {})
        if not isinstance(alternates, dict) or any(k not in seen or not isinstance(v, list) for k, v in alternates.items()):
            raise ValueError("Alternate sources must belong to a saved record.")
        if not isinstance(value.get("created_at"), str) or not isinstance(value.get("updated_at"), str):
            raise ValueError("Collection timestamps are required.")

    def _write(self, value: dict[str, Any]) -> None:
        self._validate(value, value["id"])
        target = self._path(value["id"])
        fd, temporary = tempfile.mkstemp(prefix=".collection-", suffix=".tmp", dir=self.directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(value, handle, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
                handle.flush()
                os.fsync(handle.fileno())
            if os.path.getsize(temporary) > MAX_FILE_BYTES:
                raise ValueError("The collection is too large to save. Split it into smaller collections.")
            self._keep_previous(value["id"], target)
            os.replace(temporary, target)
            try:
                directory_fd = os.open(self.directory, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            except OSError:
                # Some supported filesystems do not permit fsync on directories.
                pass
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _keep_previous(self, collection_id: str, target: Path) -> None:
        """Keep the last readable version, so a file damaged later can be recovered."""
        if not target.exists():
            return
        try:
            self._load(target, collection_id)
        except CollectionCorrupted:
            return  # never replace a good previous version with a damaged one
        fd, temporary = tempfile.mkstemp(prefix=".collection-", suffix=".tmp", dir=self.directory)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(target.read_bytes())
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self._previous_path(collection_id))
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def create(self, name: str, description: str = "", *, tags: Iterable[str] = (),
               request_id: str | None = None) -> dict[str, Any]:
        """Create a collection. The same ``request_id`` returns the same collection, so a resubmitted form adds nothing."""
        clean_name = _clean_name(name)
        description, tags = _clean_description(description), _clean_tags(tags)
        if request_id is not None and (not isinstance(request_id, str) or not request_id.strip()):
            raise ValueError("request_id must be a non-empty string.")
        token = (hashlib.sha256(("saved-collection\x1f" + request_id).encode("utf-8")).hexdigest()[:12] if request_id
                 else uuid.uuid4().hex[:12])
        now = _now()
        value = {
            "schema": SCHEMA,
            "schema_version": SCHEMA_VERSION,
            "id": f"collection_{token}",
            "name": clean_name,
            "description": description,
            "tags": tags,
            "archived": False,
            "created_at": now,
            "updated_at": now,
            "records": [],
            "alternate_sources": {},
        }
        with self._lock(value["id"]):
            if self._path(value["id"]).exists():
                return self._read(value["id"])
            self._write(value)
        return value

    def get(self, collection_id: str) -> dict[str, Any]:
        self._require(collection_id)
        with self._lock(collection_id):
            return self._read(collection_id)

    def scan(self) -> dict[str, list[dict[str, Any]]]:
        """Readable collections, newest first, plus the ones that exist but cannot be read."""
        rows, unreadable = [], []
        for path in self.directory.glob("collection_*.json"):
            if not _ID_RE.fullmatch(path.stem):
                continue
            try:
                value = self._read(path.stem)
                rows.append({
                    "id": value["id"], "name": value["name"],
                    "description": value["description"],
                    "tags": list(value.get("tags", [])), "archived": value.get("archived", False),
                    "record_count": len(value["records"]),
                    "facets": sorted({str(r.get("facet") or "unspecified") for r in value["records"]}),
                    "created_at": value["created_at"], "updated_at": value["updated_at"],
                })
            except CollectionNotFound:
                continue  # deleted while listing
            except (OSError, ValueError) as exc:
                try:
                    recoverable = self._previous_path(path.stem).exists()
                except ValueError:
                    recoverable = False
                unreadable.append({"id": path.stem, "reason": str(exc), "recoverable": recoverable})
        return {"collections": sorted(rows, key=lambda row: row["updated_at"], reverse=True),
                "unreadable": sorted(unreadable, key=lambda row: row["id"])}

    def list(self) -> list[dict[str, Any]]:
        return self.scan()["collections"]

    def recover_previous(self, collection_id: str) -> dict[str, Any]:
        """Replace a damaged file with its last readable version. The damaged file is kept beside it."""
        self._require(collection_id)
        with self._lock(collection_id):
            try:
                return self._read(collection_id)  # readable: there is nothing to recover
            except CollectionCorrupted:
                pass
            previous = self._load(self._previous_path(collection_id), collection_id)
            path = self._path(collection_id)
            os.replace(path, self.directory / f"{collection_id}.damaged-{uuid.uuid4().hex[:8]}")
            self._write(previous)
            return previous

    def rename(self, collection_id: str, name: str) -> dict[str, Any]:
        return self.update(collection_id, name=name)

    def update(self, collection_id: str, *, name: str | None = None, description: str | None = None,
               tags: Iterable[str] | None = None, archived: bool | None = None) -> dict[str, Any]:
        """Rename or organise a collection. Only the values given are changed."""
        changes: dict[str, Any] = {}
        if name is not None:
            changes["name"] = _clean_name(name)
        if description is not None:
            changes["description"] = _clean_description(description)
        if tags is not None:
            changes["tags"] = _clean_tags(tags)
        if archived is not None:
            if not isinstance(archived, bool):
                raise ValueError("archived must be true or false.")
            changes["archived"] = archived
        self._require(collection_id)
        with self._lock(collection_id):
            value = self._read(collection_id)
            if any(value.get(k) != v for k, v in changes.items()):
                value.update(changes)
                value["updated_at"] = _now()
                self._write(value)
            return value

    def add_records(self, collection_id: str, records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
        """Add records by stable identity; duplicates are reported and never overwritten.

        A record with a new id that shares an exact DOI or PMID with a saved record of the same
        facet and kind is the same work from another source. It is not added again; its source,
        provenance, access and licence are kept under ``alternate_sources``.
        """
        incoming = list(records)
        prepared: list[dict[str, Any]] = []
        incoming_ids: set[str] = set()
        for record in incoming:
            if not isinstance(record, Mapping):
                raise ValueError("Saved records must be mappings.")
            copied = dict(record)
            rid = _record_id(copied)
            if rid in incoming_ids:
                continue
            incoming_ids.add(rid)
            # Validate JSON compatibility before changing persistent state.
            try:
                json.dumps(copied, ensure_ascii=False, allow_nan=False)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Record {rid!r} is not valid finite JSON data.") from exc
            prepared.append(copied)
        self._require(collection_id)
        with self._lock(collection_id):
            value = self._read(collection_id)
            existing = {_record_id(record) for record in value["records"]}
            owner = {key: _record_id(record) for record in reversed(value["records"]) for key in work_keys(record)}
            alternates = value.setdefault("alternate_sources", {})
            added, skipped, same_work = [], [], []
            changed = False
            for record in prepared:
                rid = _record_id(record)
                if rid in existing:
                    skipped.append(rid)
                    continue
                keys = work_keys(record)
                match = next((owner[k] for k in sorted(keys) if k in owner), None)
                if match is not None:
                    same_work.append({"record_id": rid, "saved_as": match})
                    if rid not in {row.get("record_id") for row in alternates.get(match, [])}:
                        alternates.setdefault(match, []).append({**_source_summary(record), "record_id": rid})
                        changed = True
                    continue
                value["records"].append(record)
                existing.add(rid)
                owner.update({key: rid for key in keys})
                added.append(rid)
            if added or changed:
                value["updated_at"] = _now()
                self._write(value)
            return {"collection": value, "added": added, "skipped_existing": skipped,
                    "same_work": same_work}

    def remove_record(self, collection_id: str, record_id: str) -> dict[str, Any]:
        if not isinstance(record_id, str) or not _RECORD_ID_RE.fullmatch(record_id):
            raise ValueError("Invalid record id.")
        self._require(collection_id)
        with self._lock(collection_id):
            value = self._read(collection_id)
            before = len(value["records"])
            value["records"] = [row for row in value["records"] if _record_id(row) != record_id]
            removed = len(value["records"]) != before
            if removed:
                value.get("alternate_sources", {}).pop(record_id, None)
                value["updated_at"] = _now()
                self._write(value)
            return {"collection": value, "removed": removed}

    def delete(self, collection_id: str) -> bool:
        """Delete a collection and its kept versions. The empty lock file stays; removing it would be a race."""
        if not self._path(collection_id).exists():
            return False
        with self._lock(collection_id):
            path = self._path(collection_id)
            if not path.exists():
                return False
            path.unlink()
            self._previous_path(collection_id).unlink(missing_ok=True)
            for damaged in self.directory.glob(f"{collection_id}.damaged-*"):
                damaged.unlink(missing_ok=True)
            return True
