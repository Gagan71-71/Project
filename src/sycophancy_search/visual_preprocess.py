"""Deterministic preprocessing for patent-drawing similarity (version ``PREPROCESS_VERSION``).

Patent drawings are black line art on white. Queries are often scans, phone photos of sketches or
JPEGs with compression noise, so every image (query and corpus alike) goes through the same fixed
steps before features are computed:

1. Grayscale: done by :mod:`visual_upload` (alpha composited onto white, 8-bit luminance).
2. Normalise: linear contrast stretch between the 0.05th and 99.95th intensity percentiles
   (patent line art is sparse, often under 1% ink, so a 1st-99th percentile stretch would erase it), clipped to
   [0, 1]. An image whose stretch range is under ``MIN_CONTRAST`` is treated as blank.
3. Binarise: Otsu's threshold on a 256-bin histogram of the normalised image, clamped to
   [``THRESHOLD_MIN``, ``THRESHOLD_MAX``]. Pixels below it are ink (0.0), the rest paper (1.0).
4. Crop to content: the bounding box of ink plus a margin of ``MARGIN_FRACTION`` of its longer side,
   padded with paper to a square so aspect ratio and placement on the sheet do not drive the score.
5. Resize: if the square is more than twice ``CANVAS`` pixels, ink is first thickened with a min
   filter so thin lines survive the reduction; then a box (area-average) resample to ``CANVAS``.

There is no randomness and no data-dependent choice other than the Otsu threshold and the crop box,
both pure functions of the pixels. Any change to these steps or constants must bump
``PREPROCESS_VERSION``, which makes every saved index refuse queries until it is rebuilt.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .visual_patent import FEATURE_VERSION, VisualInputError, compute_features

PREPROCESS_VERSION = "drawing-preprocess-v1"
EXTRACTOR_VERSION = f"{PREPROCESS_VERSION}+{FEATURE_VERSION}"
CANVAS = 256
MIN_CONTRAST = 0.08
THRESHOLD_MIN, THRESHOLD_MAX = 0.2, 0.8
MARGIN_FRACTION = 0.05
PERCENTILES = (0.05, 99.95)
PARAMETERS = {"canvas": CANVAS, "min_contrast": MIN_CONTRAST, "threshold_clamp": [THRESHOLD_MIN, THRESHOLD_MAX],
              "margin_fraction": MARGIN_FRACTION, "percentiles": list(PERCENTILES), "resample": "box",
              "thin_line_guard": "min filter when reduction > 2x", "binarise": "otsu"}


@dataclass
class Preprocessed:
    array: Any
    threshold: float
    crop_box: tuple[int, int, int, int]
    source_size: tuple[int, int]
    quality_flags: list[str] = field(default_factory=list)
    style: str = "line_drawing"


def _otsu(values) -> float:
    import numpy as np

    hist, edges = np.histogram(values, bins=256, range=(0.0, 1.0))
    total = hist.sum()
    centres = (edges[:-1] + edges[1:]) / 2
    weight_bg = np.cumsum(hist)
    weight_fg = total - weight_bg
    cum_mean = np.cumsum(hist * centres)
    mean_total = cum_mean[-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        between = (mean_total * weight_bg - cum_mean * total) ** 2 / (weight_bg * weight_fg)
    between = np.nan_to_num(between, nan=-1.0, posinf=-1.0)
    return float(centres[int(np.argmax(between))])


def _quality(arr) -> tuple[list[str], str]:
    h, w = arr.shape
    flags = []
    if min(h, w) < 128:
        flags.append("low_resolution")
    if float((arr < 0.6).mean()) < 0.005:
        flags.append("mostly_blank")
    gray_levels = float(((arr > 0.15) & (arr < 0.85)).mean())
    style = "line_drawing" if gray_levels < 0.15 else "photo_or_shaded"
    if style != "line_drawing":
        flags.append("not_line_art_patent_drawings_are_line_art")
    return flags, style


def preprocess(arr) -> Preprocessed:
    """Apply the documented steps 2-5 to a grayscale float array in [0, 1]."""
    import numpy as np
    from PIL import Image, ImageFilter

    arr = np.asarray(arr, dtype=np.float64)
    if arr.ndim != 2 or arr.size == 0:
        raise VisualInputError("Preprocessing needs a non-empty grayscale image.")
    flags, style = _quality(arr)
    lo, hi = np.percentile(arr, PERCENTILES)
    if hi - lo < MIN_CONTRAST:
        raise VisualInputError("Image is blank or has almost no contrast; there is nothing to compare.")
    norm = np.clip((arr - lo) / (hi - lo), 0.0, 1.0)
    threshold = min(THRESHOLD_MAX, max(THRESHOLD_MIN, _otsu(norm)))
    ink = norm < threshold
    if not ink.any():
        raise VisualInputError("Image is blank; there is nothing to compare.")
    ys, xs = np.where(ink)
    y0, y1, x0, x1 = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
    side = max(y1 - y0, x1 - x0)
    side += 2 * max(1, int(round(side * MARGIN_FRACTION)))
    square = np.ones((side, side), dtype=np.uint8) * 255
    oy, ox = (side - (y1 - y0)) // 2, (side - (x1 - x0)) // 2
    square[oy:oy + (y1 - y0), ox:ox + (x1 - x0)] = np.where(ink[y0:y1, x0:x1], 0, 255)
    img = Image.fromarray(square)
    factor = side / CANVAS
    if factor > 2:
        size = min(9, 2 * int(factor // 2) + 1)
        img = img.filter(ImageFilter.MinFilter(size))
    img = img.resize((CANVAS, CANVAS), Image.Resampling.BOX)
    out = np.asarray(img, dtype=np.float64) / 255.0
    return Preprocessed(out, round(threshold, 6), (x0, y0, x1, y1), (arr.shape[1], arr.shape[0]), flags, style)


def extract_features(arr) -> dict[str, Any]:
    """Preprocess then compute the explainable features; returns features tagged with ``EXTRACTOR_VERSION``."""
    pre = preprocess(arr)
    feats = compute_features(pre.array)
    w, h = pre.source_size
    feats.update({"extractor_version": EXTRACTOR_VERSION, "style": pre.style, "quality_flags": list(pre.quality_flags),
                  "source_aspect_ratio": round(w / h, 4), "binarise_threshold": pre.threshold})
    return feats
