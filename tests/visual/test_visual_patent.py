import json

import pytest

PIL = pytest.importorskip("PIL", reason="Pillow is needed for image features")
from PIL import Image, ImageDraw

from sycophancy_search.visual_patent import (LEGAL_CAVEAT, DrawingEntry, ImageLimits, PatentDrawingIndex,
                                             VisualInputError, compare_features, compute_features,
                                             load_grayscale, search_similar_drawings)


def drawing(tmp_path, name, shape, size=256, offset=(0, 0), scale=1.0, fmt="PNG", width=4):
    img = Image.new("L", (size, size), 255)
    d = ImageDraw.Draw(img)
    c = size / 2
    r = size * 0.3 * scale
    ox, oy = offset
    if shape == "square":
        d.rectangle([c - r + ox, c - r + oy, c + r + ox, c + r + oy], outline=0, width=width)
    elif shape == "circle":
        d.ellipse([c - r + ox, c - r + oy, c + r + ox, c + r + oy], outline=0, width=width)
    elif shape == "cross":
        d.line([c - r + ox, c + oy, c + r + ox, c + oy], fill=0, width=width)
        d.line([c + ox, c - r + oy, c + ox, c + r + oy], fill=0, width=width)
    elif shape == "triangle":
        d.polygon([(c + ox, c - r + oy), (c - r + ox, c + r + oy), (c + r + ox, c + r + oy)], outline=0, width=width)
    p = tmp_path / name
    img.save(p, fmt)
    return p


def build_index(tmp_path):
    idx = PatentDrawingIndex()
    for i, shape in enumerate(["square", "circle", "cross", "triangle"]):
        idx.add_image(drawing(tmp_path, f"{shape}.png", shape), patent_record_id=f"rec-{shape}",
                      patent_number=f"US{1000 + i}", figure_label="FIG. 1", source="user supplied",
                      retrieved_from=f"local upload {shape}.png")
    return idx


@pytest.mark.parametrize("shape", ["square", "circle", "cross", "triangle"])
def test_shifted_and_scaled_query_ranks_its_own_shape_first(tmp_path, shape):
    idx = build_index(tmp_path)
    q = drawing(tmp_path, "q.jpg", shape, size=300, offset=(30, -20), scale=0.7, fmt="JPEG")
    out = search_similar_drawings(q, idx)
    assert out["status"] == "ranked"
    assert out["candidates"][0]["patent_record_id"] == f"rec-{shape}"
    top = out["candidates"][0]
    assert top["label"] == "visual_similarity_candidate" and top["rank"] == 1
    assert set(top["components"]) == {"phash", "dhash", "edge_orientation", "ink_layout"}
    assert top["explanation"].startswith("Closest on")


def test_results_carry_caveat_and_never_a_match_verdict(tmp_path):
    idx = build_index(tmp_path)
    out = search_similar_drawings(drawing(tmp_path, "q.png", "square"), idx)
    assert out["caveat"] == LEGAL_CAVEAT
    text = json.dumps(out).lower()
    assert "match" not in text.replace("matched", "")
    assert "infring" in out["caveat"].lower() and "infring" not in json.dumps(out["candidates"]).lower()


def test_ranking_is_deterministic(tmp_path):
    idx = build_index(tmp_path)
    q = drawing(tmp_path, "q.png", "circle", offset=(10, 10))
    a = search_similar_drawings(q, idx)
    b = search_similar_drawings(q, idx)
    assert a["candidates"] == b["candidates"]


def test_index_round_trip_and_version_check(tmp_path):
    idx = build_index(tmp_path)
    again = PatentDrawingIndex.from_json(idx.to_json())
    assert [e.patent_number for e in again.entries] == [e.patent_number for e in idx.entries]
    bad = json.loads(idx.to_json())
    bad["version"] = "old"
    with pytest.raises(VisualInputError, match="another feature version"):
        PatentDrawingIndex.from_json(json.dumps(bad))


def test_entries_require_provenance_and_no_duplicates(tmp_path):
    with pytest.raises(VisualInputError, match="source"):
        DrawingEntry("r", "US1", "FIG. 1", "x", {}, {})
    with pytest.raises(VisualInputError, match="patent record id"):
        DrawingEntry("", "US1", "FIG. 1", "x", {"retrieved_from": "y"}, {})
    idx = build_index(tmp_path)
    with pytest.raises(VisualInputError, match="already in the index"):
        idx.add_image(tmp_path / "square.png", patent_record_id="rec-square", patent_number="US1000",
                      figure_label="FIG. 1", source="user supplied", retrieved_from="again")


def test_empty_index_is_reported_not_faked(tmp_path):
    out = search_similar_drawings(drawing(tmp_path, "q.png", "square"), PatentDrawingIndex())
    assert out["status"] == "empty_index" and out["candidates"] == []


def test_blank_tiny_bomb_and_non_images_refused(tmp_path):
    blank = tmp_path / "blank.png"
    Image.new("L", (100, 100), 255).save(blank)
    arr, _ = load_grayscale(blank)
    with pytest.raises(VisualInputError, match="blank"):
        compute_features(arr)
    tiny = tmp_path / "tiny.png"
    Image.new("L", (10, 10), 0).save(tiny)
    with pytest.raises(VisualInputError, match="smaller than"):
        load_grayscale(tiny)
    big = drawing(tmp_path, "big.png", "square", size=600)
    with pytest.raises(VisualInputError, match="pixel count"):
        load_grayscale(big, ImageLimits(max_pixels=100_000))
    fake = tmp_path / "fake.png"
    fake.write_bytes(b"not an image at all")
    with pytest.raises(VisualInputError, match="not a readable image"):
        load_grayscale(fake)
    with pytest.raises(VisualInputError, match="bytes"):
        load_grayscale(big, ImageLimits(max_bytes=10))


def test_metadata_is_not_kept(tmp_path):
    p = tmp_path / "meta.jpg"
    img = Image.new("L", (200, 200), 255)
    ImageDraw.Draw(img).rectangle([40, 40, 160, 160], outline=0, width=4)
    exif = Image.Exif()
    exif[0x010E] = "secret description"
    img.save(p, "JPEG", exif=exif)
    _, facts = load_grayscale(p)
    assert facts["metadata_kept"] is False and "secret" not in json.dumps(facts)


def test_photo_style_input_is_flagged(tmp_path):
    p = tmp_path / "grad.png"
    img = Image.linear_gradient("L").resize((256, 256))
    ImageDraw.Draw(img).rectangle([60, 60, 190, 190], outline=0, width=4)
    img.save(p)
    arr, _ = load_grayscale(p)
    f = compute_features(arr)
    assert f["style"] == "photo_or_shaded" and "not_line_art_patent_drawings_are_line_art" in f["quality_flags"]


def test_feature_version_mismatch_refused():
    with pytest.raises(VisualInputError):
        compare_features({"version": "x"}, {"version": "visual-features-v1"})
