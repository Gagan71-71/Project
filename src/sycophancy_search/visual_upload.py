"""Strict validation of an uploaded patent-drawing query (or corpus drawing).

Every image that reaches feature extraction passes through :func:`validate_drawing_bytes`:

1. Byte-size limit, checked before anything is parsed.
2. Type detection by magic bytes, not by file name or the browser's MIME type. Accepted: PNG, JPEG,
   TIFF (classic, little or big endian), GIF, and single-page PDF when PyMuPDF is installed.
   Pillow's own format detection must agree with the magic bytes, so a polyglot file is refused.
3. Decompression-bomb guard: the pixel count from the header is checked against an explicit limit
   before decoding, and Pillow's ``MAX_IMAGE_PIXELS`` is held to the same limit (with its warning
   turned into an error) while the image is decoded. For a PDF the page size at the render DPI is
   checked before rendering.
4. Multi-frame files (animated GIF, multi-page TIFF or PDF) are refused unless the caller opts in to
   first-frame-only processing; PDFs are always single page.
5. Metadata is stripped: only pixels survive. The clean image is rebuilt from a pixel array and
   re-encoded as a PNG with no ancillary chunks, so EXIF, GPS, ICC, XMP and text chunks are gone.
   EXIF orientation is applied first so a phone photo of a sketch is upright.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
import threading
import warnings

from .visual_patent import VisualInputError

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_MAGIC = ((PNG_MAGIC, "PNG"), (b"\xff\xd8\xff", "JPEG"), (b"II*\x00", "TIFF"), (b"MM\x00*", "TIFF"),
          (b"GIF87a", "GIF"), (b"GIF89a", "GIF"), (b"%PDF-", "PDF"))
ACCEPTED_KINDS = ("PNG", "JPEG", "TIFF", "GIF", "PDF")
PDF_RENDER_DPI = 150
_PIL_LIMIT_LOCK = threading.Lock()


@dataclass(frozen=True)
class UploadLimits:
    max_bytes: int = 10 * 1024 * 1024
    max_pixels: int = 25_000_000
    min_side: int = 32
    first_frame_only: bool = False


@dataclass(frozen=True)
class ValidatedDrawing:
    kind: str
    width: int
    height: int
    source_sha256: str
    clean_png: bytes
    clean_sha256: str
    frames_in_source: int
    notes: tuple[str, ...]
    metadata_stripped: bool = True

    def facts(self) -> dict:
        return {"kind": self.kind, "width": self.width, "height": self.height,
                "source_sha256": self.source_sha256, "clean_sha256": self.clean_sha256,
                "frames_in_source": self.frames_in_source, "notes": list(self.notes),
                "metadata_stripped": self.metadata_stripped}


def detect_kind(data: bytes) -> str | None:
    """Return the file kind from its leading magic bytes, or None when it is not an accepted type."""
    for magic, kind in _MAGIC:
        if data.startswith(magic):
            return kind
    return None


def _pymupdf():
    try:
        import pymupdf  # noqa: WPS433
    except ImportError:
        try:
            import fitz as pymupdf  # noqa: WPS433  (older PyMuPDF releases)
        except ImportError:
            return None
    return pymupdf


def validate_drawing_bytes(data: bytes, limits: UploadLimits | None = None) -> tuple["object", ValidatedDrawing]:
    """Validate raw bytes and return ``(grayscale float array in [0, 1], ValidatedDrawing)``."""
    limits = limits or UploadLimits()
    if not isinstance(data, (bytes, bytearray)):
        raise VisualInputError("Upload must be raw bytes.")
    data = bytes(data)
    if not data:
        raise VisualInputError("Upload is empty.")
    if len(data) > limits.max_bytes:
        raise VisualInputError(f"Upload is {len(data)} bytes; the limit is {limits.max_bytes} bytes.")
    kind = detect_kind(data)
    if kind is None:
        raise VisualInputError("File type not recognised from its content. Upload a PNG, JPEG, TIFF or GIF "
                               "drawing, or a single-page PDF.")
    notes: list[str] = []
    if kind == "PDF":
        img, frames = _render_pdf(data, limits)
        notes.append(f"PDF page rendered at {PDF_RENDER_DPI} dpi")
    else:
        img, frames = _decode_raster(data, kind, limits, notes)
    return _finish(img, kind, frames, data, limits, notes)


def _decode_raster(data: bytes, kind: str, limits: UploadLimits, notes: list[str]):
    from PIL import Image, ImageOps

    with _PIL_LIMIT_LOCK, warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        previous = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = limits.max_pixels
        try:
            try:
                probe = Image.open(io.BytesIO(data))
            except (Image.DecompressionBombError, Image.DecompressionBombWarning):
                raise VisualInputError("Image pixel count is over the limit (possible decompression bomb).") from None
            except Exception as exc:
                raise VisualInputError(f"File is not a readable image ({type(exc).__name__}).") from None
            with probe:
                if (probe.format or "").upper() != kind:
                    raise VisualInputError("File content and image format disagree; refusing it.")
                width, height = probe.size
                if width * height > limits.max_pixels:
                    raise VisualInputError("Image pixel count is over the limit (possible decompression bomb).")
                frames = int(getattr(probe, "n_frames", 1) or 1)
                if frames > 1 and not limits.first_frame_only:
                    raise VisualInputError(f"File has {frames} frames or pages. Upload a single still drawing, "
                                           "or enable first-frame-only processing.")
                if frames > 1:
                    notes.append(f"only the first of {frames} frames was used")
                try:
                    probe.seek(0)
                    probe.load()
                    img = ImageOps.exif_transpose(probe)
                    img = _flatten(img)
                except (Image.DecompressionBombError, Image.DecompressionBombWarning):
                    raise VisualInputError("Image pixel count is over the limit (possible decompression bomb).") from None
                except VisualInputError:
                    raise
                except Exception as exc:
                    raise VisualInputError(f"Image could not be decoded; it may be corrupt or truncated "
                                           f"({type(exc).__name__}).") from None
        finally:
            Image.MAX_IMAGE_PIXELS = previous
    return img, frames


def _flatten(img):
    """Composite any transparency onto white and return an 8-bit grayscale image."""
    from PIL import Image

    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        img = Image.alpha_composite(white, rgba)
    if img.mode.startswith("I;16") or img.mode == "I":
        import numpy as np
        wide = np.asarray(img, dtype=np.float64)
        top = wide.max() or 1.0
        return Image.fromarray((wide * (255.0 / max(top, 255.0))).round().astype(np.uint8))
    return img.convert("L")


def _render_pdf(data: bytes, limits: UploadLimits):
    pymupdf = _pymupdf()
    if pymupdf is None:
        raise VisualInputError("PDF drawings need the optional PyMuPDF package, which is not installed. "
                               "Upload the drawing as PNG, JPEG, TIFF or GIF instead.")
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise VisualInputError(f"PDF could not be opened; it may be corrupt ({type(exc).__name__}).") from None
    with doc:
        if getattr(doc, "needs_pass", False) or getattr(doc, "is_encrypted", False):
            raise VisualInputError("PDF is encrypted or password protected; refusing it.")
        if doc.page_count != 1:
            raise VisualInputError(f"PDF has {doc.page_count} pages; only a single-page PDF drawing is accepted.")
        page = doc.load_page(0)
        scale = PDF_RENDER_DPI / 72.0
        width, height = int(page.rect.width * scale), int(page.rect.height * scale)
        if width * height > limits.max_pixels:
            raise VisualInputError("PDF page would render over the pixel limit.")
        try:
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY, alpha=False)
        except Exception as exc:
            raise VisualInputError(f"PDF page could not be rendered ({type(exc).__name__}).") from None
    from PIL import Image
    return Image.frombytes("L", (pix.width, pix.height), pix.samples), 1


def _finish(img, kind: str, frames: int, data: bytes, limits: UploadLimits, notes: list[str]):
    import numpy as np
    from PIL import Image

    width, height = img.size
    if min(width, height) < limits.min_side:
        raise VisualInputError(f"Image is smaller than {limits.min_side} pixels on a side.")
    pixels = np.asarray(img, dtype=np.uint8).copy()
    clean = Image.fromarray(pixels)  # pixels only: no info, EXIF, ICC or text chunks survive
    buf = io.BytesIO()
    clean.save(buf, format="PNG", optimize=False, compress_level=9)
    clean_png = buf.getvalue()
    drawing = ValidatedDrawing(kind=kind, width=width, height=height,
                               source_sha256=hashlib.sha256(data).hexdigest(), clean_png=clean_png,
                               clean_sha256=hashlib.sha256(clean_png).hexdigest(), frames_in_source=frames,
                               notes=tuple(notes))
    return pixels.astype(np.float64) / 255.0, drawing
