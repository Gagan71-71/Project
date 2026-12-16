import io
import struct
import zlib

import pytest
from PIL import Image, ImageDraw

from visual_synth import draw_shape, encode, shape_bytes
from sycophancy_search import visual_upload
from sycophancy_search.visual_patent import VisualInputError
from sycophancy_search.visual_upload import UploadLimits, detect_kind, validate_drawing_bytes


def _png_chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)


def crafted_png(width, height, idat=b""):
    """A PNG whose header claims width x height, with almost no pixel data (a bomb-shaped header)."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (visual_upload.PNG_MAGIC + _png_chunk(b"IHDR", ihdr)
            + _png_chunk(b"IDAT", idat or zlib.compress(b"\x00" * 64)) + _png_chunk(b"IEND", b""))


@pytest.mark.parametrize("fmt,kind", [("PNG", "PNG"), ("JPEG", "JPEG"), ("TIFF", "TIFF"), ("GIF", "GIF")])
def test_accepted_raster_types_detected_by_magic(fmt, kind):
    data = shape_bytes("square", fmt)
    assert detect_kind(data) == kind
    arr, d = validate_drawing_bytes(data)
    assert d.kind == kind and arr.shape == (256, 256) and 0.0 <= arr.min() < arr.max() <= 1.0
    assert d.clean_png.startswith(visual_upload.PNG_MAGIC) and d.metadata_stripped


@pytest.mark.parametrize("fmt", ["BMP", "WEBP"])
def test_other_real_image_types_are_refused_by_magic(fmt):
    with pytest.raises(VisualInputError, match="not recognised"):
        validate_drawing_bytes(shape_bytes("square", fmt))


@pytest.mark.parametrize("data", [b"just some text", b"<svg xmlns='http://www.w3.org/2000/svg'/>",
                                  b"PK\x03\x04zipfile", b"\x00" * 100])
def test_wrong_magic_refused(data):
    with pytest.raises(VisualInputError, match="not recognised"):
        validate_drawing_bytes(data)


def test_magic_and_decoded_format_must_agree():
    # GIF magic glued onto a PNG body: Pillow cannot read it as GIF, so it is refused either way.
    with pytest.raises(VisualInputError):
        validate_drawing_bytes(b"GIF89a" + shape_bytes("square", "PNG"))


def test_empty_non_bytes_and_oversize_refused():
    with pytest.raises(VisualInputError, match="empty"):
        validate_drawing_bytes(b"")
    with pytest.raises(VisualInputError, match="raw bytes"):
        validate_drawing_bytes("not bytes")
    data = shape_bytes("square")
    with pytest.raises(VisualInputError, match="limit is 100 bytes"):
        validate_drawing_bytes(data, UploadLimits(max_bytes=100))


def test_decompression_bomb_header_refused_before_decoding():
    bomb = crafted_png(100_000, 100_000)
    assert len(bomb) < 200
    with pytest.raises(VisualInputError, match="pixel count is over the limit"):
        validate_drawing_bytes(bomb)


def test_real_highly_compressible_bomb_refused_with_lowered_limit():
    data = encode(Image.new("L", (3000, 3000), 255))
    assert len(data) < 50_000
    with pytest.raises(VisualInputError, match="pixel count is over the limit"):
        validate_drawing_bytes(data, UploadLimits(max_pixels=1_000_000))
    assert Image.MAX_IMAGE_PIXELS != 1_000_000  # the global limit is restored


@pytest.mark.parametrize("fmt", ["PNG", "JPEG"])
def test_truncated_image_refused(fmt):
    data = shape_bytes("circle", fmt, size=512)
    with pytest.raises(VisualInputError, match="corrupt or truncated|not a readable image"):
        validate_drawing_bytes(data[: len(data) // 2])


def test_corrupt_png_body_refused():
    with pytest.raises(VisualInputError):
        validate_drawing_bytes(crafted_png(64, 64, idat=b"this is not zlib data"))


def test_tiny_image_refused():
    with pytest.raises(VisualInputError, match="smaller than"):
        validate_drawing_bytes(encode(Image.new("L", (10, 10), 0)))


def _animated_gif():
    frames = [draw_shape(s).convert("P") for s in ("square", "circle")]
    buf = io.BytesIO()
    frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)
    return buf.getvalue()


def test_animated_gif_refused_unless_first_frame_only():
    data = _animated_gif()
    with pytest.raises(VisualInputError, match="2 frames"):
        validate_drawing_bytes(data)
    arr, d = validate_drawing_bytes(data, UploadLimits(first_frame_only=True))
    assert d.frames_in_source == 2 and "first of 2 frames" in d.notes[0]
    square_arr, _ = validate_drawing_bytes(shape_bytes("square"))
    assert abs(arr - square_arr).mean() < 0.02  # it really is the first frame


def test_multipage_tiff_refused_by_default():
    pages = [draw_shape("square"), draw_shape("cross")]
    buf = io.BytesIO()
    pages[0].save(buf, "TIFF", save_all=True, append_images=pages[1:])
    with pytest.raises(VisualInputError, match="frames or pages"):
        validate_drawing_bytes(buf.getvalue())


def test_metadata_stripped_from_png_text_and_jpeg_exif():
    from PIL import PngImagePlugin

    info = PngImagePlugin.PngInfo()
    info.add_text("Comment", "secret-owner-note")
    png = encode(draw_shape("square"), "PNG", pnginfo=info)
    exif = Image.Exif()
    exif[0x010E] = "secret-description"
    exif[0x8825] = {2: (1.0, 2.0, 3.0)}  # GPS IFD
    jpg = encode(draw_shape("square").convert("RGB"), "JPEG", exif=exif)
    for data in (png, jpg):
        assert b"secret" in data
        _, d = validate_drawing_bytes(data)
        assert b"secret" not in d.clean_png and b"Exif" not in d.clean_png
        with Image.open(io.BytesIO(d.clean_png)) as again:
            assert not {"exif", "Comment", "icc_profile", "xmp"} & set(again.info)
        assert "secret" not in str(d.facts())


def test_exif_orientation_applied_before_stripping():
    img = Image.new("L", (200, 100), 255)
    ImageDraw.Draw(img).rectangle([10, 10, 60, 90], fill=0)
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees clockwise on display
    _, d = validate_drawing_bytes(encode(img.convert("RGB"), "JPEG", exif=exif))
    assert (d.width, d.height) == (100, 200)


def test_transparent_background_becomes_white_not_black():
    img = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle([30, 30, 90, 90], outline=(0, 0, 0, 255), width=3)
    arr, _ = validate_drawing_bytes(encode(img))
    assert arr[0, 0] == 1.0 and arr[30, 30] == 0.0


def test_clean_output_is_deterministic():
    data = shape_bytes("triangle", "JPEG")
    a = validate_drawing_bytes(data)[1]
    b = validate_drawing_bytes(data)[1]
    assert a.clean_sha256 == b.clean_sha256 and a.source_sha256 == b.source_sha256


def _pdf(pages=1):
    pymupdf = visual_upload._pymupdf()
    if pymupdf is None:
        pytest.skip("PyMuPDF not installed")
    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page(width=300, height=300)
        page.draw_rect(pymupdf.Rect(60, 60, 240, 240), color=(0, 0, 0), width=3)
    data = doc.tobytes()
    doc.close()
    return data


def test_single_page_pdf_accepted_when_pymupdf_available():
    arr, d = validate_drawing_bytes(_pdf())
    assert d.kind == "PDF" and d.frames_in_source == 1 and arr.min() < 0.2
    assert d.width == int(300 * visual_upload.PDF_RENDER_DPI / 72)


def test_multipage_pdf_refused():
    with pytest.raises(VisualInputError, match="2 pages"):
        validate_drawing_bytes(_pdf(pages=2))


def test_pdf_over_pixel_limit_refused_before_render():
    with pytest.raises(VisualInputError, match="pixel limit"):
        validate_drawing_bytes(_pdf(), UploadLimits(max_pixels=10_000))


def test_corrupt_pdf_refused():
    if visual_upload._pymupdf() is None:
        pytest.skip("PyMuPDF not installed")
    with pytest.raises(VisualInputError, match="PDF"):
        validate_drawing_bytes(b"%PDF-1.7\nthis is not really a pdf")


def test_pdf_refused_with_clear_message_without_pymupdf(monkeypatch):
    monkeypatch.setattr(visual_upload, "_pymupdf", lambda: None)
    with pytest.raises(VisualInputError, match="PyMuPDF package, which is not installed"):
        validate_drawing_bytes(b"%PDF-1.7\n%fake")
