"""Synthetic drawings for visual patent search tests. No real patent drawings are used or committed."""
import csv
import io
import json

from PIL import Image, ImageDraw

SHAPES = ("square", "circle", "cross", "triangle")


def draw_shape(shape, size=256, offset=(0, 0), scale=1.0, width=4):
    img = Image.new("L", (size, size), 255)
    d = ImageDraw.Draw(img)
    c, r = size / 2, size * 0.3 * scale
    ox, oy = offset
    box = [c - r + ox, c - r + oy, c + r + ox, c + r + oy]
    if shape == "square":
        d.rectangle(box, outline=0, width=width)
    elif shape == "circle":
        d.ellipse(box, outline=0, width=width)
    elif shape == "cross":
        d.line([c - r + ox, c + oy, c + r + ox, c + oy], fill=0, width=width)
        d.line([c + ox, c - r + oy, c + ox, c + r + oy], fill=0, width=width)
    elif shape == "triangle":
        d.polygon([(c + ox, c - r + oy), (c - r + ox, c + r + oy), (c + r + ox, c + r + oy)], outline=0, width=width)
    else:
        raise ValueError(shape)
    return img


def encode(img, fmt="PNG", **kw):
    buf = io.BytesIO()
    img.save(buf, fmt, **kw)
    return buf.getvalue()


def shape_bytes(shape, fmt="PNG", **kw):
    return encode(draw_shape(shape, **kw), fmt)


def write_corpus(root, *, fmt="csv", shapes=SHAPES, extra_rows=()):
    """Write a synthetic drawing directory plus manifest; returns (drawings_dir, manifest_path)."""
    drawings = root / "drawings"
    drawings.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, shape in enumerate(shapes):
        name = f"{shape}.png"
        (drawings / name).write_bytes(shape_bytes(shape))
        rows.append({"file": name, "patent_number": f"US{9000000 + i}", "figure_id": "FIG. 1",
                     "source_url": f"https://example.invalid/synthetic/{shape}",
                     "licence": "Synthetic test drawing (generated in tests)", "notes": ""})
    rows.extend(extra_rows)
    if fmt == "json":
        manifest = root / "corpus.json"
        manifest.write_text(json.dumps(rows), encoding="utf-8")
    else:
        manifest = root / "corpus.csv"
        with manifest.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["file", "patent_number", "figure_id", "source_url", "licence", "notes"])
            w.writeheader()
            w.writerows(rows)
    return drawings, manifest


