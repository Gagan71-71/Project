"""Visual-to-patent candidate search over a locally supplied drawing index.

A user supplies a query image (a sketch, product photo or figure). Formidable
computes deterministic, explainable image features and ranks patent drawings
that were added to a local index with their provenance. Nothing is sent to a
remote service and no model is called.

What this is not: a legal opinion. Visual likeness says nothing about
infringement, validity, novelty or claim scope, because a patent's claims, not
its drawings, define what it covers. Every result carries that caveat, results
are labelled "visual similarity candidate", and no score is ever turned into a
"match" verdict.

Image safety: only common raster formats are opened, pixel count and byte size
are capped before decoding (decompression-bomb guard), images are decoded once
and reduced to grayscale, and no metadata (EXIF, GPS, text chunks) is kept.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Iterable
import hashlib
import json
import math

LEGAL_CAVEAT = ("Visual similarity only. This is not a determination of infringement, validity, novelty or "
                "patent scope; a patent's claims, not its drawings, define what it covers.")
ALLOWED_IMAGE_FORMATS = frozenset({"PNG", "JPEG", "GIF", "BMP", "TIFF", "WEBP"})
FEATURE_VERSION = "visual-features-v1"
_GRID = 8
_BINS = 8


class VisualInputError(ValueError):
    """An image could not be used safely."""


@dataclass(frozen=True)
class ImageLimits:
    max_bytes: int = 20 * 1024 * 1024
    max_pixels: int = 40_000_000
    min_side: int = 32


def _pil():
    try:
        from PIL import Image  # noqa: WPS433
    except ImportError:
        raise VisualInputError("Image features need the optional Pillow package, which is not installed.") from None
    return Image


def _np():
    import numpy as np
    return np


def load_grayscale(path: str | Path, limits: ImageLimits | None = None):
    """Open an image safely and return a float grayscale array in [0, 1] plus quality facts."""
    limits = limits or ImageLimits()
    Image = _pil()
    np = _np()
    p = Path(path)
    if p.is_symlink() or not p.is_file():
        raise VisualInputError("Image path must be a regular file.")
    size = p.stat().st_size
    if size == 0 or size > limits.max_bytes:
        raise VisualInputError(f"Image is {size} bytes; allowed range is 1 to {limits.max_bytes}.")
    data = p.read_bytes()
    import io
    previous = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = limits.max_pixels
    try:
        try:
            with Image.open(io.BytesIO(data)) as probe:
                fmt = (probe.format or "").upper()
                width, height = probe.size
                frames = getattr(probe, "n_frames", 1)
        except Image.DecompressionBombError:
            raise VisualInputError("Image pixel count is over the limit.") from None
        except Exception as exc:
            raise VisualInputError(f"File is not a readable image ({type(exc).__name__}).") from None
        if fmt not in ALLOWED_IMAGE_FORMATS:
            raise VisualInputError("Image format is not supported; use PNG, JPEG, GIF, BMP, TIFF or WebP.")
        if width * height > limits.max_pixels:
            raise VisualInputError("Image pixel count is over the limit.")
        if min(width, height) < limits.min_side:
            raise VisualInputError(f"Image is smaller than {limits.min_side} pixels on a side.")
        try:
            with Image.open(io.BytesIO(data)) as img:
                img.seek(0)
                gray = img.convert("L")
                gray.load()
        except Exception as exc:
            raise VisualInputError(f"Image could not be decoded ({type(exc).__name__}).") from None
    finally:
        Image.MAX_IMAGE_PIXELS = previous
    arr = np.asarray(gray, dtype=np.float64) / 255.0
    facts = {"format": fmt, "width": width, "height": height, "frames": frames,
             "sha256": hashlib.sha256(data).hexdigest(), "metadata_kept": False}
    return arr, facts


def _resize(arr, w: int, h: int):
    Image = _pil()
    np = _np()
    img = Image.fromarray((arr * 255).astype("uint8"), mode="L").resize((w, h), Image.Resampling.LANCZOS)
    return np.asarray(img, dtype=np.float64) / 255.0


def _crop_to_content(arr):
    """Crop to the bounding box of ink so position and margins do not drive the score."""
    np = _np()
    ink = arr < 0.6
    if not ink.any():
        return arr, False
    ys, xs = np.where(ink)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    side = max(y1 - y0, x1 - x0)
    cy, cx = (y0 + y1) // 2, (x0 + x1) // 2
    pad = np.ones((arr.shape[0] + 2 * side, arr.shape[1] + 2 * side))
    pad[side:side + arr.shape[0], side:side + arr.shape[1]] = arr
    cy, cx = cy + side, cx + side
    half = max(1, int(side * 0.55))
    return pad[cy - half:cy + half, cx - half:cx + half], True


def _dct2(a):
    np = _np()
    n = a.shape[0]
    k = np.arange(n)
    basis = np.cos(np.pi * (2 * k[None, :] + 1) * k[:, None] / (2 * n))
    return basis @ a @ basis.T


def _bits_to_hex(bits) -> str:
    value = 0
    for b in bits:
        value = (value << 1) | int(bool(b))
    return f"{value:0{len(bits) // 4}x}"


def compute_features(arr) -> dict[str, Any]:
    np = _np()
    ink_ratio_full = float((arr < 0.6).mean())
    content, has_ink = _crop_to_content(arr)
    if not has_ink:
        raise VisualInputError("Image is blank; there is nothing to compare.")
    small = _resize(content, 32, 32)
    dct = _dct2(small)[:8, :8].flatten()
    phash_bits = dct[1:] > np.median(dct[1:])
    dh = _resize(content, 9, 8)
    dhash_bits = (dh[:, 1:] > dh[:, :-1]).flatten()

    norm = _resize(content, 64, 64)
    gy, gx = np.gradient(norm)
    mag = np.hypot(gx, gy)
    angle = (np.arctan2(gy, gx) % np.pi)
    hist, _ = np.histogram(angle[mag > 0.05], bins=_BINS, range=(0, np.pi),
                           weights=mag[mag > 0.05])
    hist = hist / (hist.sum() or 1.0)
    grid = _resize(1.0 - content, _GRID, _GRID).flatten()
    grid = grid / (grid.sum() or 1.0)
    h, w = arr.shape
    flags = []
    if min(h, w) < 128:
        flags.append("low_resolution")
    if ink_ratio_full < 0.005:
        flags.append("mostly_blank")
    gray_levels = float(((arr > 0.15) & (arr < 0.85)).mean())
    style = "line_drawing" if gray_levels < 0.15 else "photo_or_shaded"
    if style != "line_drawing":
        flags.append("not_line_art_patent_drawings_are_line_art")
    return {"version": FEATURE_VERSION, "phash": _bits_to_hex(phash_bits), "dhash": _bits_to_hex(dhash_bits),
            "edge_orientation": [round(float(x), 6) for x in hist],
            "ink_grid": [round(float(x), 6) for x in grid],
            "aspect_ratio": round(w / h, 4), "ink_ratio": round(ink_ratio_full, 6), "style": style,
            "quality_flags": flags}


def _hamming_similarity(a: str, b: str) -> float:
    bits = len(a) * 4
    return 1.0 - bin(int(a, 16) ^ int(b, 16)).count("1") / bits


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


WEIGHTS = {"phash": 0.3, "dhash": 0.15, "edge_orientation": 0.3, "ink_layout": 0.25}


def compare_features(query: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    if query.get("version") != FEATURE_VERSION or candidate.get("version") != FEATURE_VERSION:
        raise VisualInputError("Feature versions differ; rebuild the index.")
    parts = {
        "phash": _hamming_similarity(query["phash"], candidate["phash"]),
        "dhash": _hamming_similarity(query["dhash"], candidate["dhash"]),
        "edge_orientation": _cosine(query["edge_orientation"], candidate["edge_orientation"]),
        "ink_layout": _cosine(query["ink_grid"], candidate["ink_grid"]),
    }
    score = sum(WEIGHTS[k] * v for k, v in parts.items())
    return {"score": round(score, 4), "components": {k: round(v, 4) for k, v in parts.items()}}


def _explain(components: dict[str, float]) -> str:
    names = {"phash": "overall shape (perceptual hash)", "dhash": "brightness gradients",
             "edge_orientation": "edge directions", "ink_layout": "where the lines sit"}
    ordered = sorted(components.items(), key=lambda kv: (-kv[1], kv[0]))
    strong = [names[k] for k, v in ordered if v >= 0.8]
    weak = [names[k] for k, v in ordered if v < 0.6]
    text = "Closest on " + (", ".join(strong) if strong else names[ordered[0][0]])
    if weak:
        text += "; differs in " + ", ".join(weak)
    return text + "."


@dataclass
class DrawingEntry:
    patent_record_id: str
    patent_number: str
    figure_label: str
    source: str
    provenance: dict[str, Any]
    features: dict[str, Any]
    image_sha256: str = ""
    licence_note: str = "Patent drawing reuse terms vary by office; check the source before republishing."

    def __post_init__(self) -> None:
        if not self.patent_record_id or not self.patent_number:
            raise VisualInputError("A drawing entry needs the patent record id and number it came from.")
        if not self.source or not self.provenance.get("retrieved_from"):
            raise VisualInputError("A drawing entry needs its source and where it was retrieved from.")


@dataclass
class PatentDrawingIndex:
    entries: list[DrawingEntry] = field(default_factory=list)

    def add_image(self, path: str | Path, *, patent_record_id: str, patent_number: str, figure_label: str,
                  source: str, retrieved_from: str, limits: ImageLimits | None = None) -> DrawingEntry:
        arr, facts = load_grayscale(path, limits)
        entry = DrawingEntry(patent_record_id, patent_number, figure_label, source,
                             {"retrieved_from": retrieved_from, "image_format": facts["format"],
                              "width": facts["width"], "height": facts["height"]},
                             compute_features(arr), facts["sha256"])
        if any(e.image_sha256 == entry.image_sha256 and e.patent_record_id == patent_record_id for e in self.entries):
            raise VisualInputError("This drawing is already in the index for that patent.")
        self.entries.append(entry)
        return entry

    def to_json(self) -> str:
        return json.dumps({"version": FEATURE_VERSION, "entries": [asdict(e) for e in self.entries]},
                          sort_keys=True, indent=2)

    @classmethod
    def from_json(cls, text: str) -> "PatentDrawingIndex":
        data = json.loads(text)
        if data.get("version") != FEATURE_VERSION:
            raise VisualInputError("Index was built with another feature version; rebuild it.")
        return cls([DrawingEntry(**e) for e in data.get("entries", [])])


def search_similar_drawings(query_path: str | Path, index: PatentDrawingIndex, *, top_k: int = 10,
                            limits: ImageLimits | None = None) -> dict[str, Any]:
    """Rank indexed patent drawings by visual similarity to a query image, with explanations."""
    if not index.entries:
        return {"query": None, "candidates": [], "caveat": LEGAL_CAVEAT,
                "status": "empty_index", "note": "No patent drawings have been added to the local index."}
    arr, facts = load_grayscale(query_path, limits)
    q = compute_features(arr)
    rows = []
    for e in index.entries:
        cmp = compare_features(q, e.features)
        rows.append({"label": "visual_similarity_candidate", "patent_record_id": e.patent_record_id,
                     "patent_number": e.patent_number, "figure_label": e.figure_label, "source": e.source,
                     "provenance": e.provenance, "similarity": cmp["score"], "components": cmp["components"],
                     "explanation": _explain(cmp["components"]), "licence_note": e.licence_note})
    rows.sort(key=lambda r: (-r["similarity"], r["patent_number"], r["figure_label"]))
    for i, r in enumerate(rows[:top_k], start=1):
        r["rank"] = i
    return {"query": {"sha256": facts["sha256"], "format": facts["format"], "width": facts["width"],
                      "height": facts["height"], "quality_flags": q["quality_flags"], "style": q["style"]},
            "candidates": rows[:top_k], "caveat": LEGAL_CAVEAT, "status": "ranked",
            "weights": dict(WEIGHTS), "feature_version": FEATURE_VERSION}

