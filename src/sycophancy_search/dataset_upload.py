"""Safe intake of a user-uploaded dataset file: validate, profile, record provenance.

The uploaded bytes are never executed or evaluated. This module

* checks the size before anything else, then the file name, then the content
  signature, and refuses a file whose content does not match its extension;
* refuses archives (the only zip container read is an Excel ``.xlsx``, which the
  bounded reader inspects in memory), executables, markup and other binaries;
* hands accepted bytes to :mod:`dataset_readers`, which parses within limits;
* builds a profile, a provenance record and an optional publication link from
  an exact identifier the user typed. Nothing is inferred: a licence the user
  did not state is ``unknown``, and similar titles never create a link.

The resulting item can be added to a Saved Map through the existing facet
import path (:func:`facets.saved_map.import_items_to_map`).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
import hashlib
import io
import json
import os
import re
import tempfile
import unicodedata
import zipfile
from urllib.parse import urlsplit

from .dataset_provenance import build_dataset_provenance_manifest
from .dataset_readers import DatasetReadError, ReadLimits, read_dataset_table, wide_encoding_bom
from .facets.saved_map import import_items_to_map
from .facets.schema import TypedRelationship, normalize_doi, stable_record_id
from .unified_research_item import UnifiedResearchItem

PROVENANCE_SCHEMA = "formidable-dataset-upload-provenance-v1"
MAX_UPLOAD_ENV = "FORMIDABLE_DATASET_UPLOAD_MAX_MB"
DEFAULT_MAX_UPLOAD_BYTES = 25 * 1024 * 1024
HARD_MAX_UPLOAD_BYTES = ReadLimits().max_bytes
ACCEPTED_EXTENSIONS = {".csv": "csv", ".tsv": "tsv", ".tab": "tsv", ".json": "json", ".jsonl": "jsonl",
                       ".ndjson": "jsonl", ".parquet": "parquet", ".xlsx": "xlsx"}
UPLOADER_TYPES = sorted(ext.lstrip(".") for ext in ACCEPTED_EXTENSIONS)
LICENCE_UNKNOWN = "unknown"
_ARCHIVE_EXTENSIONS = {".zip", ".gz", ".tgz", ".tar", ".bz2", ".xz", ".7z", ".rar", ".zst", ".lz4", ".jar", ".apk"}
_EXECUTABLE_EXTENSIONS = {".exe", ".dll", ".so", ".dylib", ".bin", ".com", ".scr", ".msi", ".app", ".bat", ".cmd",
                          ".sh", ".bash", ".ps1", ".vbs", ".js", ".py", ".pyc", ".rb", ".pl", ".php", ".elf",
                          ".pkl", ".pickle", ".joblib", ".npy", ".npz"}
_LEGACY_WORKBOOKS = {".xls", ".xlsm", ".xlsb", ".ods"}
_EXECUTABLE_MAGIC = (
    (b"\x7fELF", "ELF executable"), (b"\xfe\xed\xfa\xce", "Mach-O executable"),
    (b"\xfe\xed\xfa\xcf", "Mach-O executable"), (b"\xce\xfa\xed\xfe", "Mach-O executable"),
    (b"\xcf\xfa\xed\xfe", "Mach-O executable"), (b"\xca\xfe\xba\xbe", "Mach-O or Java class file"),
    (b"\x00asm", "WebAssembly module"), (b"#!", "script with an interpreter line"),
)
_ARCHIVE_MAGIC = (
    (b"\x1f\x8b", "gzip archive"), (b"\xfd7zXZ\x00", "xz archive"),
    (b"7z\xbc\xaf\x27\x1c", "7z archive"), (b"Rar!\x1a\x07", "RAR archive"), (b"\x28\xb5\x2f\xfd", "zstd archive"),
    (b"\x04\x22\x4d\x18", "lz4 archive"), (b"PK\x05\x06", "empty zip archive"), (b"PK\x07\x08", "spanned zip archive"),
)
_OTHER_BINARY_MAGIC = (
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "legacy Office (OLE) file"), (b"%PDF", "PDF document"),
    (b"\x89HDF", "HDF5 file"), (b"\x89PNG", "PNG image"), (b"\xff\xd8\xff", "JPEG image"), (b"SQLite format 3", "SQLite database"),
)
_MARKUP_PREFIXES = ("<!doctype", "<html", "<?xml", "<svg", "<script", "<head", "<body")
_PMID = re.compile(r"^(?:pmid:\s*)?([1-9]\d{0,8})$", re.I)
_PMCID = re.compile(r"^(?:pmcid:\s*)?(PMC[1-9]\d{0,9})$", re.I)
_ARXIV = re.compile(r"^(?:arxiv:\s*)?(\d{4}\.\d{4,5}(?:v\d+)?|[a-z\-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)$", re.I)


class DatasetUploadError(ValueError):
    """Base class for a refused upload; ``code`` is stable for UI and tests."""

    code = "upload_error"


class UploadTooLargeError(DatasetUploadError):
    code = "too_large"


class EmptyUploadError(DatasetUploadError):
    code = "empty"


class UnsafeFileNameError(DatasetUploadError):
    code = "unsafe_file_name"


class RefusedFileTypeError(DatasetUploadError):
    code = "refused_file_type"


class FormatMismatchError(DatasetUploadError):
    code = "format_mismatch"


class MalformedDatasetError(DatasetUploadError):
    code = "malformed"


class InvalidProvenanceError(DatasetUploadError):
    code = "invalid_provenance"


class InvalidIdentifierError(InvalidProvenanceError):
    code = "invalid_identifier"


@dataclass(frozen=True)
class UploadLimits:
    max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES
    max_rows: int = 100_000
    max_columns: int = 500
    preview_rows: int = 20
    preview_cell_chars: int = 200

    def __post_init__(self):
        if not 0 < self.max_bytes <= HARD_MAX_UPLOAD_BYTES:
            raise ValueError(f"max_bytes must be between 1 and {HARD_MAX_UPLOAD_BYTES}.")


def upload_limits_from_env(env: Mapping[str, str] | None = None) -> UploadLimits:
    """Read the upload size limit (whole megabytes) from the environment, clamped to the reader's limit."""
    raw = (env if env is not None else os.environ).get(MAX_UPLOAD_ENV, "").strip()
    if not raw:
        return UploadLimits()
    try:
        megabytes = int(raw)
    except ValueError:
        return UploadLimits()
    if megabytes <= 0:
        return UploadLimits()
    return UploadLimits(max_bytes=min(megabytes * 1024 * 1024, HARD_MAX_UPLOAD_BYTES))


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# ---------------------------------------------------------------------------
# File name and size
# ---------------------------------------------------------------------------

def check_size(size: int, limits: UploadLimits) -> None:
    if size <= 0:
        raise EmptyUploadError("The uploaded file is empty.")
    if size > limits.max_bytes:
        raise UploadTooLargeError(f"The file is {size} bytes; the upload limit is {limits.max_bytes} bytes.")


def sanitize_filename(name: str) -> str:
    """Return a display-safe base name, or refuse names that try to reach other paths."""
    if not isinstance(name, str) or not name.strip():
        raise UnsafeFileNameError("The file has no name.")
    text = unicodedata.normalize("NFC", name.strip())
    if len(text) > 255:
        raise UnsafeFileNameError("The file name is longer than 255 characters.")
    if any(ch in text for ch in ("/", "\\", "\x00")) or ".." in text or re.match(r"^[A-Za-z]:", text):
        raise UnsafeFileNameError("The file name contains a path; upload the file itself.")
    if any(unicodedata.category(ch).startswith("C") for ch in text):
        raise UnsafeFileNameError("The file name contains control characters.")
    if text.startswith("."):
        raise UnsafeFileNameError("Hidden file names (starting with a dot) are not accepted.")
    cleaned = re.sub(r"[^\w.\- ()]+", "_", text).strip(" _") or "dataset"
    return cleaned


def extension_format(file_name: str) -> str:
    suffix = Path(file_name).suffix.lower()
    if suffix in _ARCHIVE_EXTENSIONS:
        raise RefusedFileTypeError(f"Archives ({suffix}) are not extracted; upload the dataset file itself.")
    if suffix in _EXECUTABLE_EXTENSIONS:
        raise RefusedFileTypeError(f"{suffix} files can contain code and are not accepted.")
    if suffix in _LEGACY_WORKBOOKS:
        raise RefusedFileTypeError(f"{suffix} workbooks are not read; save the sheet as .xlsx or .csv.")
    if suffix not in ACCEPTED_EXTENSIONS:
        raise RefusedFileTypeError("Unsupported file type; accepted: " + ", ".join(sorted(ACCEPTED_EXTENSIONS)) + ".")
    return ACCEPTED_EXTENSIONS[suffix]


# ---------------------------------------------------------------------------
# Content detection
# ---------------------------------------------------------------------------

def _zip_kind(data: bytes) -> str:
    """Return ``xlsx`` or ``archive`` by reading the zip directory only (nothing is extracted)."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = {info.filename for info in zf.infolist()}
    except (zipfile.BadZipFile, ValueError, OSError):
        raise MalformedDatasetError("The file starts like a zip container but its directory is unreadable.") from None
    if "[Content_Types].xml" in names and "xl/workbook.xml" in names:
        return "xlsx"
    return "archive"


def _text_family(data: bytes) -> tuple[str, str]:
    """Return (``json``|``delimited``, first line) for a text file, or refuse markup."""
    sample = data[:65536]
    if sample.startswith(b"\xef\xbb\xbf"):
        sample = sample[3:]
    text = sample.decode("utf-8", "ignore") or sample.decode("cp1252", "ignore")
    stripped = text.lstrip()
    if not stripped:
        raise EmptyUploadError("The file holds only whitespace.")
    if stripped[:32].lower().startswith(_MARKUP_PREFIXES):
        raise RefusedFileTypeError("The file is an HTML/XML document, not a dataset.")
    first_line = stripped.splitlines()[0] if stripped.splitlines() else stripped
    return ("json" if stripped[0] in "[{" else "delimited"), first_line


def _looks_like_jsonl(data: bytes) -> bool:
    text = data[:65536].decode("utf-8", "ignore").lstrip("﻿")
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 2 or not lines[1].lstrip().startswith("{"):
        return False
    try:
        return isinstance(json.loads(lines[0]), dict)
    except ValueError:
        return False


def detect_upload_format(data: bytes, file_name: str) -> str:
    """Detect the format from the bytes and require it to agree with the extension."""
    claimed = extension_format(file_name)
    head, tail = data[:16], data[-8:]
    if head.startswith(b"MZ") and b"\x00" in data[:64]:
        raise RefusedFileTypeError("The content is a Windows executable; it is not accepted.")
    if re.match(rb"BZh[1-9]1AY&SY", head):
        raise RefusedFileTypeError("The content is a bzip2 archive; archives are not extracted.")
    for magic, label in _EXECUTABLE_MAGIC:
        if head.startswith(magic):
            raise RefusedFileTypeError(f"The content is a {label}; it is not accepted.")
    for magic, label in _ARCHIVE_MAGIC:
        if head.startswith(magic):
            raise RefusedFileTypeError(f"The content is a {label}; archives are not extracted.")
    if len(data) > 262 and data[257:262] == b"ustar":
        raise RefusedFileTypeError("The content is a tar archive; archives are not extracted.")
    for magic, label in _OTHER_BINARY_MAGIC:
        if head.startswith(magic):
            raise RefusedFileTypeError(f"The content is a {label}, not a supported dataset format.")
    if head.startswith(b"PK\x03\x04"):
        if _zip_kind(data) == "archive":
            raise RefusedFileTypeError("The content is a zip archive, not an Excel workbook; archives are not extracted.")
        detected = "xlsx"
    elif head.startswith(b"PAR1") and tail.endswith(b"PAR1"):
        detected = "parquet"
    elif head.startswith(b"\x80") and len(head) > 1 and head[1] in range(2, 6):
        raise RefusedFileTypeError("The content looks like a Python pickle, which can run code; it is not accepted.")
    elif wide_encoding_bom(head):
        raise RefusedFileTypeError(f"The content is {wide_encoding_bom(head)} text, which is binary here (it contains "
                                   "NUL bytes); save it as UTF-8 and upload it again.")
    elif b"\x00" in data[:8192]:
        raise RefusedFileTypeError("The content is binary (contains NUL bytes); text datasets must be UTF-8 or Windows-1252.")
    else:
        family, first_line = _text_family(data)
        if family == "json":
            if claimed == "json" and _looks_like_jsonl(data):
                raise FormatMismatchError("The content is JSON Lines (one object per line) but the name ends in .json; "
                                          "rename it to .jsonl.")
            detected = claimed if claimed in {"json", "jsonl"} else "json"
        else:
            has_tab, has_comma = "\t" in first_line, "," in first_line
            if claimed == "tsv":
                detected = "csv" if has_comma and not has_tab else "tsv"
            elif claimed == "csv":
                detected = "tsv" if has_tab and not has_comma else "csv"
            else:
                detected = "csv"
    if detected != claimed:
        raise FormatMismatchError(f"The file name says {claimed} but the content is {detected}.")
    return detected


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------

_REFUSAL_HINTS = ("zip bomb", "macro", "encrypted", "external workbooks", "unsafe member", "not an excel workbook")


def _reader_error(exc: DatasetReadError) -> DatasetUploadError:
    message = str(exc)
    if any(hint in message.lower() for hint in _REFUSAL_HINTS):
        return RefusedFileTypeError(message)
    if "is empty" in message.lower() or "no records" in message.lower():
        return EmptyUploadError(message)
    return MalformedDatasetError(message)


def _bounded(value: Any, limit: int) -> Any:
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + "…"
    return value


def process_upload(data: bytes, file_name: str, *, limits: UploadLimits | None = None,
                   uploaded_at: str | None = None) -> dict[str, Any]:
    """Validate and profile uploaded bytes. Raises a :class:`DatasetUploadError` subclass when refused."""
    return process_upload_table(data, file_name, limits=limits, uploaded_at=uploaded_at)["profile"]


def process_upload_table(data: bytes, file_name: str, *, limits: UploadLimits | None = None,
                         uploaded_at: str | None = None) -> dict[str, Any]:
    """Like :func:`process_upload`, also returning the bounded rows for schema validation.

    Returns ``{"profile", "columns", "rows", "parse_issues"}``.
    """
    limits = limits or upload_limits_from_env()
    if not isinstance(data, (bytes, bytearray)):
        raise MalformedDatasetError("Upload content must be bytes.")
    data = bytes(data)
    check_size(len(data), limits)
    safe_name = sanitize_filename(file_name)
    fmt = detect_upload_format(data, safe_name)
    digest = hashlib.sha256(data).hexdigest()
    read_limits = ReadLimits(max_bytes=limits.max_bytes, max_rows=limits.max_rows, max_columns=limits.max_columns,
                             preview_rows=limits.preview_rows)
    with tempfile.TemporaryDirectory(prefix="formidable-upload-") as tmp:
        target = Path(tmp) / f"upload.{fmt}"  # never the user's name
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        try:
            table = read_dataset_table(target, declared_format=fmt, limits=read_limits)
        except DatasetReadError as exc:
            raise _reader_error(exc) from None
    read = table["profile"]
    if read["sha256"] != digest:
        raise MalformedDatasetError("The file changed while it was being read.")
    rows = read["row_count_read"]
    columns = [{"name": c["name"], "inferred_type": c["inferred_type"], "missing_count": c["null_count"],
                "missing_percent": round(100.0 * c["null_count"] / rows, 2) if rows else 0.0}
               for c in read["columns"]]
    warnings = list(read["warnings"])
    if rows == 0:
        warnings.append("The file has a header but no data rows.")
    if read["truncated"]:
        warnings.append("Missing-value counts and types describe the rows that were read, not the whole file.")
    preview = [{k: _bounded(v, limits.preview_cell_chars) for k, v in row.items()} for row in read["preview"]]
    profile = {
        "record_type": "dataset_upload_profile",
        "file_name": safe_name,
        "detected_format": fmt,
        "size_bytes": len(data),
        "sha256": digest,
        "uploaded_at": uploaded_at or _now(),
        "encoding": read["encoding"],
        "sheets": read["sheets"],
        "row_count": rows,
        "row_count_seen": read["row_count_seen"],
        "truncated": read["truncated"],
        "column_count": read["column_count"],
        "columns": columns,
        "preview": preview,
        "warnings": warnings,
        "safety": {**read["safety"], "contents_executed": False, "content_type_checked": True},
    }
    return {"profile": profile, "columns": table["columns"], "rows": table["rows"],
            "parse_issues": table["parse_issues"]}


# ---------------------------------------------------------------------------
# Provenance and publication link
# ---------------------------------------------------------------------------

def _clean_text(value: Any, field: str, max_len: int) -> str:
    text = str(value or "").strip()
    if len(text) > max_len:
        raise InvalidProvenanceError(f"{field} is longer than {max_len} characters.")
    if any(unicodedata.category(ch) == "Cc" for ch in text):
        raise InvalidProvenanceError(f"{field} contains control characters.")
    return text


def validate_source_url(value: Any) -> str:
    """Return a user-stated https source URL, ``""`` when blank, or refuse it."""
    text = _clean_text(value, "Source URL", 2048)
    if not text:
        return ""
    parsed = urlsplit(text)
    if parsed.scheme != "https" or not parsed.netloc or " " in text:
        raise InvalidProvenanceError("Source URL must be a full https:// address.")
    if parsed.username or parsed.password:
        raise InvalidProvenanceError("Source URL must not contain a user name or password.")
    return text


def validate_doi(value: Any, field: str = "DOI") -> str:
    text = _clean_text(value, field, 512)
    if not text:
        return ""
    doi = normalize_doi(text)
    if not doi:
        raise InvalidIdentifierError(f"{field} is not a valid DOI (expected 10.<registrant>/<suffix>).")
    return doi


def build_upload_provenance(profile: Mapping[str, Any], *, source_url: str = "", source_doi: str = "",
                            licence: str = "") -> dict[str, Any]:
    """Record where the upload came from, as the user stated it. A blank licence stays ``unknown``."""
    url = validate_source_url(source_url)
    doi = validate_doi(source_doi, "Source DOI")
    stated = _clean_text(licence, "Licence", 200)
    licence_value = stated or LICENCE_UNKNOWN
    source = {
        "source_id": "upload-" + profile["sha256"][:16], "origin_type": "user_upload",
        "source_uri": url or None, "retrieved_at": None, "source_time_status": "unknown",
        "ingested_at": profile["uploaded_at"], "retrieval_method": "streamlit_file_upload",
        "file_name": profile["file_name"], "sha256": profile["sha256"], "byte_size": profile["size_bytes"],
        "license_status": licence_value, "access_scope": "user_supplied_file",
    }
    manifest = build_dataset_provenance_manifest(
        dataset_id="upload-" + profile["sha256"][:16], dataset_name=profile["file_name"], sources=[source],
        transformations=[], records=[], final_dataset_sha256=profile["sha256"], created_at=profile["uploaded_at"],
        metadata={"detected_format": profile["detected_format"], "source_doi": doi or None})
    return {
        "schema": PROVENANCE_SCHEMA,
        "origin_type": "user_upload",
        "file_name": profile["file_name"],
        "sha256": profile["sha256"],
        "byte_size": profile["size_bytes"],
        "format": profile["detected_format"],
        "uploaded_at": profile["uploaded_at"],
        "source_url": url or None,
        "source_url_basis": "user_stated_unverified" if url else "not_stated",
        "source_doi": doi or None,
        "source_doi_basis": "user_stated_unverified" if doi else "not_stated",
        "licence": licence_value,
        "licence_basis": "user_stated_unverified" if stated else "not_stated",
        "licence_note": "Licence is exactly what the user typed, or unknown; it is never inferred from the file.",
        "manifest": manifest,
    }


def parse_publication_identifier(value: Any) -> dict[str, str]:
    """Return ``{identifier_type, identifier}`` for an exact DOI, PMID, PMCID or arXiv id, or refuse."""
    text = _clean_text(value, "Publication identifier", 512)
    if not text:
        raise InvalidIdentifierError("Enter a publication DOI, PMID, PMCID or arXiv identifier.")
    doi = normalize_doi(text)
    if doi:
        return {"identifier_type": "doi", "identifier": doi}
    for kind, pattern in (("pmid", _PMID), ("pmcid", _PMCID), ("arxiv_id", _ARXIV)):
        match = pattern.match(text)
        if match:
            value = match.group(1)
            return {"identifier_type": kind, "identifier": value.upper() if kind == "pmcid" else value.lower()}
    raise InvalidIdentifierError("Not a valid DOI, PMID, PMCID or arXiv identifier. Titles are not used for linking.")


def dataset_record_id(sha256: str) -> str:
    return stable_record_id("datasets", "user_upload", {"sha256": sha256}, "")


def link_dataset_to_publication(sha256: str, identifier: Any) -> dict[str, Any]:
    """A user-asserted ``dataset_supplements_article`` link keyed on an exact identifier."""
    parsed = parse_publication_identifier(identifier)
    rel = TypedRelationship(
        relation="dataset_supplements_article", source_record_id=dataset_record_id(sha256),
        target_record_id=f"{parsed['identifier_type']}:{parsed['identifier']}", origin="user_asserted",
        verification="user_asserted_unverified",
        evidence={**parsed, "match_rule": "exact_identifier", "title_similarity_used": False,
                  "link_label": "confirmed", "link_basis": "explicit_identifier_stated_by_user"})
    return rel.to_dict()


# ---------------------------------------------------------------------------
# Saved Map
# ---------------------------------------------------------------------------

def to_research_item(profile: Mapping[str, Any], provenance: Mapping[str, Any], *,
                     publication_link: Mapping[str, Any] | None = None, title: str = "") -> UnifiedResearchItem:
    """Convert an accepted upload into a dataset record for the Saved Map (rows themselves are not stored)."""
    if provenance.get("sha256") != profile.get("sha256"):
        raise InvalidProvenanceError("Provenance does not belong to this upload (SHA-256 differs).")
    identifiers = {"sha256": profile["sha256"]}
    if provenance.get("source_doi"):
        identifiers["dataset_doi"] = provenance["source_doi"]
    stated = provenance["licence_basis"] == "user_stated_unverified"
    related = []
    if publication_link:
        ev = publication_link["evidence"]
        related.append({"relation_type": "IsSupplementTo", "identifier": ev["identifier"],
                        "identifier_type": ev["identifier_type"], "origin": "user_asserted"})
    record = {
        "record_id": dataset_record_id(profile["sha256"]),
        "record_type": "dataset_ingested",
        "title": _clean_text(title, "Title", 300) or profile["file_name"],
        "summary": (f"Uploaded {profile['detected_format']} dataset: {profile['row_count']} rows read, "
                    f"{profile['column_count']} columns."),
        "identifiers": identifiers,
        "dates": {"uploaded": profile["uploaded_at"]},
        "source_url": provenance.get("source_url") or "",
        "access_status": "user_supplied_file",
        "license_status": "licence_stated_by_user_unverified" if stated else "licence_unknown",
        "license_evidence": {"stated": provenance["licence"], "basis": provenance["licence_basis"],
                             "note": provenance["licence_note"]},
        "provenance": {"provider": "user_upload", "retrieval_method": "streamlit_file_upload",
                       **{k: provenance[k] for k in ("file_name", "sha256", "byte_size", "format", "uploaded_at",
                                                     "source_url", "source_url_basis", "source_doi",
                                                     "source_doi_basis", "licence", "licence_basis")},
                       "manifest_sha256": provenance["manifest"]["manifest_sha256"]},
        "verification": {"status": "unverified", "integrity": "sha256_recorded"},
        "entity_edges": [dict(publication_link)] if publication_link else [],
        "extension": {"kind": "dataset", "ingested": True, "format": profile["detected_format"],
                      "row_count": profile["row_count"], "row_count_seen": profile["row_count_seen"],
                      "truncated": profile["truncated"], "column_count": profile["column_count"],
                      "columns": [dict(c) for c in profile["columns"]], "warnings": list(profile["warnings"]),
                      "safety": dict(profile["safety"]), "related_identifiers": related,
                      "provenance_manifest": provenance["manifest"]},
    }
    return UnifiedResearchItem.from_native(record, facet="datasets", provider="user_upload")


def _node_identifier(paper: Mapping[str, Any], kind: str) -> str:
    ids = paper.get("identifiers") or {}
    raw = ids.get(kind) or paper.get(kind) or ""
    if kind == "doi":
        return normalize_doi(raw)
    return str(raw).strip().upper() if kind == "pmcid" else str(raw).strip().lower()


def find_linked_publication_node(research_map: Any, publication_link: Mapping[str, Any]) -> str | None:
    """Return the id of a non-dataset node whose identifier equals the link target exactly."""
    ev = publication_link["evidence"]
    for node_id, node in research_map.nodes.items():
        paper = node.paper or {}
        if paper.get("facet") == "datasets":
            continue
        if _node_identifier(paper, ev["identifier_type"]) == ev["identifier"]:
            return node_id
    return None


def add_upload_to_map(service: Any, store: Any, item: UnifiedResearchItem, *,
                      map_id: str | None = None) -> dict[str, Any]:
    """Add the dataset to a Saved Map on an explicit user action.

    When the map already holds the linked publication (exact identifier), the
    dataset is attached under it; otherwise the existing facet import path is used.
    """
    link = item.entity_edges[0] if item.entity_edges else None
    if map_id and link:
        research_map = store.get(map_id)
        on_map = {str((n.metadata or {}).get("record_id")) for n in research_map.nodes.values()}
        parent = find_linked_publication_node(research_map, link)
        if parent and item.record_id not in on_map:
            service.attach_research_item(map_id, parent, item, relation="dataset_supplements_article")
            return {"map_id": map_id, "added": 1, "skipped": 0, "linked_to_node": parent,
                    "items": [{"record_id": item.record_id, "title": item.title, "status": "added_under_publication"}]}
    report = import_items_to_map(service, store, [item], map_id=map_id)
    report["linked_to_node"] = None
    return report
