import numpy as np
import pytest

from visual_synth import draw_shape
from sycophancy_search.visual_patent import FEATURE_VERSION, VisualInputError
from sycophancy_search.visual_preprocess import (CANVAS, EXTRACTOR_VERSION, PREPROCESS_VERSION, THRESHOLD_MAX,
                                                 THRESHOLD_MIN, extract_features, preprocess)


def arr_of(img):
    return np.asarray(img, dtype=np.float64) / 255.0


def test_output_is_fixed_canvas_and_bit_for_bit_deterministic():
    a = preprocess(arr_of(draw_shape("triangle", size=400)))
    b = preprocess(arr_of(draw_shape("triangle", size=400)))
    assert a.array.shape == (CANVAS, CANVAS)
    assert np.array_equal(a.array, b.array) and a.threshold == b.threshold and a.crop_box == b.crop_box


def test_crop_removes_position_and_margin():
    centred = preprocess(arr_of(draw_shape("square", size=300)))
    shifted = preprocess(arr_of(draw_shape("square", size=300, offset=(50, -40))))
    assert np.abs(centred.array - shifted.array).mean() < 0.01
    assert centred.crop_box != shifted.crop_box


def test_contrast_normalised_and_binarised_before_resize():
    faint = arr_of(draw_shape("circle")) * 0.3 + 0.6  # light-gray lines on a light-gray page
    out = preprocess(faint)
    dark = preprocess(arr_of(draw_shape("circle")))
    assert THRESHOLD_MIN <= out.threshold <= THRESHOLD_MAX
    assert np.abs(out.array - dark.array).mean() < 0.01


def test_thin_lines_survive_large_reduction():
    out = preprocess(arr_of(draw_shape("cross", size=2400, width=2)))
    assert (out.array < 0.6).mean() > 0.01


@pytest.mark.parametrize("value", [1.0, 0.0, 0.5])
def test_blank_or_flat_image_refused(value):
    with pytest.raises(VisualInputError, match="blank"):
        preprocess(np.full((200, 200), value))


def test_bad_shape_refused():
    with pytest.raises(VisualInputError):
        preprocess(np.zeros((3, 3, 3)))


def test_quality_flags_come_from_the_original_not_the_binarised_image():
    from PIL import Image, ImageDraw

    photo = Image.linear_gradient("L").resize((256, 256))
    ImageDraw.Draw(photo).rectangle([60, 60, 190, 190], outline=0, width=4)
    feats = extract_features(arr_of(photo))
    assert feats["style"] == "photo_or_shaded"
    assert "not_line_art_patent_drawings_are_line_art" in feats["quality_flags"]
    assert "low_resolution" in extract_features(arr_of(draw_shape("square", size=100)))["quality_flags"]


def test_features_carry_extractor_version():
    feats = extract_features(arr_of(draw_shape("square")))
    assert feats["version"] == FEATURE_VERSION
    assert feats["extractor_version"] == EXTRACTOR_VERSION == f"{PREPROCESS_VERSION}+{FEATURE_VERSION}"
