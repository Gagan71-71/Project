"""Versioned, provenance-carrying patent drawing index with resource limits.

An index is one JSON file::

    {"manifest": {...}, "items": [...]}

The manifest records the schema version, the feature-extractor version (preprocessing + features),
the preprocessing parameters, when it was built, how many items it holds, the corpus it was built
from (name, description, who approved it) and a sha256 over the canonical items. Every item records
its patent number, figure id, source URL, licence, the sha256 of the original drawing file and of the
cleaned pixels, and its features.

A loaded index whose schema or extractor version differs from this code is refused, because scores
computed with different features are not comparable. Item count, content hash and per-item provenance
are verified on load, and a size / memory estimate is enforced before the file is parsed.

Nothing here downloads anything. Corpus drawings come from a local directory chosen by the owner.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import csv
import hashlib
import json
import os
import re

from .visual_patent import WEIGHTS, VisualInputError, compare_features, _explain
from .visual_preprocess import EXTRACTOR_VERSION, PARAMETERS, extract_features
from .visual_upload import UploadLimits, ValidatedDrawing, validate_drawing_bytes

INDEX_SCHEMA_VERSION = "drawing-index-v1"
SIMILARITY_CAVEAT = ("Visual similarity is not evidence of novelty, infringement or patentability. These are "
                     "candidates to read, not a legal opinion: a patent's claims, not its drawings, define what "
                     "it covers.")
REQUIRED_ITEM_FIELDS = ("patent_number", "figure_id", "source_url", "licence")
_SHA = re.compile(r"^[0-9a-f]{64}$")
# Rough in-memory cost of one parsed item (dicts, 72 floats, strings), used before parsing.
BYTES_PER_ITEM_ESTIMATE = 12_000
JSON_TO_MEMORY_FACTOR = 6


@dataclass(frozen=True)
class IndexLimits:
    max_items: int = 20_000
    max_file_bytes: int = 64 * 1024 * 1024
    max_memory_bytes: int = 512 * 1024 * 1024

    def estimate_memory(self, item_count: int, file_bytes: int = 0) -> int:
        return max(item_count * BYTES_PER_ITEM_ESTIMATE, file_bytes * JSON_TO_MEMORY_FACTOR)


def _canonical_items_sha(items: list[dict[str, Any]]) -> str:
    text = json.dumps(items, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def corpus_digest(items: list[dict[str, Any]]) -> str:
    """Digest of the corpus inputs only: each drawing's file hash and its provenance, order-independent.

    Unlike ``items_sha256`` it does not depend on the features, so two builds of the same corpus
    with different extractor versions share it.
    """
    rows = sorted((str(it.get("patent_number", "")), str(it.get("figure_id", "")), str(it.get("sha256", "")),
                   str(it.get("source_url", "")), str(it.get("licence", ""))) for it in items)
    return hashlib.sha256(json.dumps(rows, separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest()


def config_digest(manifest: dict[str, Any]) -> str:
    """Digest of everything that decides a score: schema, extractor version, preprocessing and weights."""
    config = {k: manifest.get(k) for k in ("schema_version", "feature_extractor_version", "preprocessing",
                                          "score_weights")}
    return hashlib.sha256(json.dumps(config, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode("ascii")).hexdigest()


def _created_at(explicit: str | None = None) -> str:
    if explicit:
        return explicit
    epoch = os.getenv("SOURCE_DATE_EPOCH", "").strip()
    moment = datetime.fromtimestamp(int(epoch), tz=timezone.utc) if epoch.isdigit() else datetime.now(timezone.utc)
    return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _check_item(item: dict[str, Any], where: str) -> None:
    for key in REQUIRED_ITEM_FIELDS:
        if not str(item.get(key, "")).strip():
            raise VisualInputError(f"{where}: missing required provenance field '{key}'.")
    url = str(item["source_url"]).strip()
    if "://" in url and not url.lower().startswith(("https://", "http://")):
        raise VisualInputError(f"{where}: source_url must be an http(s) URL or a plain reference.")
    for key in ("sha256", "clean_sha256"):
        if not _SHA.match(str(item.get(key, ""))):
            raise VisualInputError(f"{where}: '{key}' must be a lowercase sha256 hex digest.")


@dataclass
class DrawingIndex:
    manifest: dict[str, Any]
    items: list[dict[str, Any]]

    def to_json(self) -> str:
        return json.dumps({"manifest": self.manifest, "items": self.items}, sort_keys=True, indent=1,
                          ensure_ascii=True)

    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(self.to_json() + "\n", encoding="utf-8")
        tmp.replace(p)
        return p


def make_manifest(items: list[dict[str, Any]], *, corpus: dict[str, str], created_at: str | None = None,
                  limits: IndexLimits | None = None) -> dict[str, Any]:
    limits = limits or IndexLimits()
    manifest = {"schema_version": INDEX_SCHEMA_VERSION, "feature_extractor_version": EXTRACTOR_VERSION,
                "preprocessing": dict(PARAMETERS), "score_weights": dict(WEIGHTS), "created_at": _created_at(created_at),
                "item_count": len(items), "items_sha256": _canonical_items_sha(items),
                "corpus_sha256": corpus_digest(items), "corpus": dict(corpus),
                "limits": {"max_items": limits.max_items,
                           "estimated_memory_bytes": limits.estimate_memory(len(items))}}
    manifest["config_sha256"] = config_digest(manifest)
    return manifest


def make_item(data: bytes, *, patent_number: str, figure_id: str, source_url: str, licence: str,
              file: str = "", notes: str = "", upload_limits: UploadLimits | None = None) -> dict[str, Any]:
    """Validate one corpus drawing and return its index item (raises VisualInputError on bad input)."""
    arr, drawing = validate_drawing_bytes(data, upload_limits)
    item = {"patent_number": str(patent_number).strip(), "figure_id": str(figure_id).strip(),
            "source_url": str(source_url).strip(), "licence": str(licence).strip(), "file": file,
            "notes": str(notes or "").strip(), "sha256": drawing.source_sha256, "clean_sha256": drawing.clean_sha256,
            "image": {"kind": drawing.kind, "width": drawing.width, "height": drawing.height,
                      "frames_in_source": drawing.frames_in_source},
            "features": extract_features(arr)}
    _check_item(item, f"{patent_number} {figure_id}")
    return item


def load_index(path: str | Path, limits: IndexLimits | None = None) -> DrawingIndex:
    """Load and fully verify an index file; refuses version mismatches and over-limit indexes."""
    limits = limits or IndexLimits()
    p = Path(path)
    if p.is_symlink() or not p.is_file():
        raise VisualInputError("Drawing index path must be an existing regular file.")
    size = p.stat().st_size
    if size > limits.max_file_bytes:
        raise VisualInputError(f"Drawing index file is {size} bytes; the limit is {limits.max_file_bytes}.")
    if limits.estimate_memory(0, size) > limits.max_memory_bytes:
        raise VisualInputError("Drawing index would exceed the memory limit when loaded.")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise VisualInputError("Drawing index is not valid JSON.") from None
    if not isinstance(data, dict) or not isinstance(data.get("manifest"), dict) or not isinstance(data.get("items"), list):
        raise VisualInputError("Drawing index must contain a manifest and an items list.")
    manifest, items = data["manifest"], data["items"]
    if manifest.get("schema_version") != INDEX_SCHEMA_VERSION:
        raise VisualInputError(f"Drawing index schema is {manifest.get('schema_version')!r}; this version of "
                               f"Formidable reads {INDEX_SCHEMA_VERSION!r}. Rebuild the index.")
    if manifest.get("feature_extractor_version") != EXTRACTOR_VERSION:
        raise VisualInputError(f"Drawing index was built with feature extractor "
                               f"{manifest.get('feature_extractor_version')!r}, but this version uses "
                               f"{EXTRACTOR_VERSION!r}. Scores would not be comparable; rebuild the index.")
    if len(items) > limits.max_items:
        raise VisualInputError(f"Drawing index has {len(items)} items; the limit is {limits.max_items}.")
    if limits.estimate_memory(len(items), size) > limits.max_memory_bytes:
        raise VisualInputError("Drawing index would exceed the memory limit when loaded.")
    if manifest.get("item_count") != len(items):
        raise VisualInputError("Drawing index item count does not agree with its manifest.")
    if manifest.get("items_sha256") != _canonical_items_sha(items):
        raise VisualInputError("Drawing index content does not match its manifest hash; it was altered or damaged.")
    seen = set()
    for n, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise VisualInputError(f"Item {n}: must be an object.")
        _check_item(item, f"Item {n}")
        if (item.get("features") or {}).get("extractor_version") != EXTRACTOR_VERSION:
            raise VisualInputError(f"Item {n}: features were computed with another extractor; rebuild the index.")
        key = (item["patent_number"], item["figure_id"])
        if key in seen:
            raise VisualInputError(f"Item {n}: duplicate patent number and figure id {key}.")
        seen.add(key)
    # Indexes built before these digests existed lack them; when present they must agree.
    if "corpus_sha256" in manifest and manifest["corpus_sha256"] != corpus_digest(items):
        raise VisualInputError("Drawing index corpus digest does not match its items; it was altered or damaged.")
    if "config_sha256" in manifest and manifest["config_sha256"] != config_digest(manifest):
        raise VisualInputError("Drawing index configuration digest does not match; it was altered or damaged.")
    return DrawingIndex(manifest, items)


def query_index(index: DrawingIndex, data: bytes, *, top_k: int = 10,
                upload_limits: UploadLimits | None = None) -> dict[str, Any]:
    """Validate a query drawing and rank index items; returns candidates with provenance and score breakdown."""
    if index.manifest.get("feature_extractor_version") != EXTRACTOR_VERSION:
        raise VisualInputError("Drawing index feature version differs from this code; rebuild the index.")
    top_k = max(1, min(int(top_k), 100))
    arr, drawing = validate_drawing_bytes(data, upload_limits)
    return rank_features(index, extract_features(arr), drawing, top_k=top_k)


def rank_features(index: DrawingIndex, q: dict[str, Any], drawing: ValidatedDrawing, *, top_k: int) -> dict[str, Any]:
    corpus = index.manifest.get("corpus", {})
    rows = []
    for item in index.items:
        cmp = compare_features(q, item["features"])
        contributions = {k: round(WEIGHTS[k] * v, 4) for k, v in cmp["components"].items()}
        rows.append({"label": "visual_similarity_candidate", "patent_number": item["patent_number"],
                     "figure_id": item["figure_id"], "score": cmp["score"],
                     "score_breakdown": {"components": cmp["components"], "weights": dict(WEIGHTS),
                                         "weighted_contributions": contributions},
                     "explanation": _explain(cmp["components"]),
                     "provenance": {"source_url": item["source_url"], "licence": item["licence"],
                                    "drawing_sha256": item["sha256"], "file": item.get("file", ""),
                                    "corpus": corpus.get("name", ""), "corpus_approved_by": corpus.get("approved_by", ""),
                                    "index_created_at": index.manifest.get("created_at", "")}})
    rows.sort(key=lambda r: (-r["score"], r["patent_number"], r["figure_id"]))
    rows = rows[:top_k]
    for i, r in enumerate(rows, start=1):
        r["rank"] = i
    status = "ranked" if rows else "empty_index"
    return {"status": status, "caveat": SIMILARITY_CAVEAT, "candidates": rows,
            "query": {**drawing.facts(), "quality_flags": q["quality_flags"], "style": q["style"]},
            "feature_extractor_version": EXTRACTOR_VERSION, "index_item_count": len(index.items),
            "note": "" if rows else "The drawing index has no items, so there is nothing to rank."}


# ----------------------------------------------------------------------------- reproducible ingestion

MANIFEST_COLUMNS = ("file", "patent_number", "figure_id", "source_url", "licence")


def read_corpus_manifest(path: str | Path) -> list[dict[str, str]]:
    """Read the owner-supplied corpus manifest (CSV with a header row, or a JSON list of objects)."""
    p = Path(path)
    if not p.is_file():
        raise VisualInputError("Corpus manifest must be an existing file.")
    if p.suffix.lower() == ".json":
        rows = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(rows, dict):
            rows = rows.get("drawings", [])
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise VisualInputError("JSON corpus manifest must be a list of objects (or {'drawings': [...]}).")
    elif p.suffix.lower() == ".csv":
        with p.open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
    else:
        raise VisualInputError("Corpus manifest must be a .csv or .json file.")
    out = []
    for n, row in enumerate(rows, start=1):
        clean = {k: str(row.get(k, "") or "").strip() for k in (*MANIFEST_COLUMNS, "notes")}
        missing = [k for k in MANIFEST_COLUMNS if not clean[k]]
        if missing:
            raise VisualInputError(f"Manifest row {n}: missing {', '.join(missing)}.")
        out.append(clean)
    return out


def _safe_corpus_file(root: Path, rel: str, n: int) -> Path:
    if Path(rel).is_absolute() or ".." in Path(rel).parts:
        raise VisualInputError(f"Manifest row {n}: file must be a relative path inside the drawings directory.")
    candidate = root / rel
    if candidate.is_symlink() or not candidate.is_file():
        raise VisualInputError(f"Manifest row {n}: {rel} is not a regular file in the drawings directory.")
    if root.resolve() not in candidate.resolve().parents:
        raise VisualInputError(f"Manifest row {n}: {rel} resolves outside the drawings directory.")
    return candidate


def build_index_from_directory(drawings_dir: str | Path, manifest_path: str | Path, *, corpus_name: str,
                               approved_by: str, corpus_description: str = "", created_at: str | None = None,
                               limits: IndexLimits | None = None, upload_limits: UploadLimits | None = None,
                               skip_invalid: bool = False) -> tuple[DrawingIndex, list[dict[str, str]]]:
    """Build an index from local drawings listed in a manifest. Returns ``(index, rejected_rows)``.

    Items are sorted by (patent number, figure id) so the same inputs always give the same items and hash.
    """
    limits = limits or IndexLimits()
    if not corpus_name.strip() or not approved_by.strip():
        raise VisualInputError("A corpus name and the name of the owner who approved the corpus are required.")
    root = Path(drawings_dir)
    if not root.is_dir():
        raise VisualInputError("Drawings directory must exist.")
    rows = read_corpus_manifest(manifest_path)
    if len(rows) > limits.max_items:
        raise VisualInputError(f"Manifest lists {len(rows)} drawings; the limit is {limits.max_items}.")
    if limits.estimate_memory(len(rows)) > limits.max_memory_bytes:
        raise VisualInputError("Manifest is too large for the memory limit.")
    items, rejected, seen = [], [], set()
    for n, row in enumerate(rows, start=1):
        try:
            key = (row["patent_number"], row["figure_id"])
            if key in seen:
                raise VisualInputError(f"Manifest row {n}: duplicate patent number and figure id.")
            path = _safe_corpus_file(root, row["file"], n)
            item = make_item(path.read_bytes(), patent_number=row["patent_number"], figure_id=row["figure_id"],
                             source_url=row["source_url"], licence=row["licence"], file=row["file"],
                             notes=row["notes"], upload_limits=upload_limits)
            seen.add(key)
            items.append(item)
        except VisualInputError as exc:
            if not skip_invalid:
                raise VisualInputError(f"Manifest row {n} ({row['file']}): {exc}") from None
            rejected.append({"row": str(n), "file": row["file"], "reason": str(exc)})
    items.sort(key=lambda it: (it["patent_number"], it["figure_id"]))
    corpus = {"name": corpus_name.strip(), "description": corpus_description.strip(), "approved_by": approved_by.strip(),
              "manifest_file": Path(manifest_path).name,
              "manifest_file_sha256": hashlib.sha256(Path(manifest_path).read_bytes()).hexdigest()}
    return DrawingIndex(make_manifest(items, corpus=corpus, created_at=created_at, limits=limits), items), rejected


def verify_rebuild(index: DrawingIndex, drawings_dir: str | Path, manifest_path: str | Path, *,
                   upload_limits: UploadLimits | None = None) -> dict[str, Any]:
    """Rebuild from the same inputs and compare digests; nothing is written.

    Reports ``reproducible`` only when the items, corpus inputs, configuration and corpus manifest
    file all match. ``created_at`` is reused from the index, so it never causes a difference.
    """
    corpus = index.manifest.get("corpus", {})
    rebuilt, rejected = build_index_from_directory(
        drawings_dir, manifest_path, corpus_name=corpus.get("name", ""), approved_by=corpus.get("approved_by", ""),
        corpus_description=corpus.get("description", ""), created_at=index.manifest.get("created_at"),
        limits=IndexLimits(max_items=max(IndexLimits().max_items, len(index.items))), upload_limits=upload_limits,
        skip_invalid=True)
    checks = {
        "items_sha256": (index.manifest.get("items_sha256"), rebuilt.manifest["items_sha256"]),
        "corpus_sha256": (index.manifest.get("corpus_sha256", corpus_digest(index.items)),
                          rebuilt.manifest["corpus_sha256"]),
        "config_sha256": (index.manifest.get("config_sha256", config_digest(index.manifest)),
                          rebuilt.manifest["config_sha256"]),
        "corpus_manifest_file_sha256": (corpus.get("manifest_file_sha256"),
                                        rebuilt.manifest["corpus"]["manifest_file_sha256"]),
        "item_count": (index.manifest.get("item_count"), rebuilt.manifest["item_count"]),
    }
    differences = [name for name, (old, new) in checks.items() if old != new and old is not None]
    unrecorded = [name for name, (old, _) in checks.items() if old is None]
    return {"reproducible": not differences and not rejected, "differences": differences,
            "not_recorded_in_index": unrecorded, "rejected_rows": rejected,
            "rebuilt": {k: v for k, (_, v) in checks.items()}}


def summarise_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    corpus = manifest.get("corpus", {})
    return {"items": manifest.get("item_count", 0), "corpus": corpus.get("name", ""),
            "approved_by": corpus.get("approved_by", ""), "created_at": manifest.get("created_at", ""),
            "feature_extractor_version": manifest.get("feature_extractor_version", ""),
            "schema_version": manifest.get("schema_version", ""),
            "corpus_sha256": manifest.get("corpus_sha256", ""), "config_sha256": manifest.get("config_sha256", "")}
