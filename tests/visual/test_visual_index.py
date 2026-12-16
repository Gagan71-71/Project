import hashlib
import json

import pytest

from visual_synth import SHAPES, shape_bytes, write_corpus
from sycophancy_search import visual_index
from sycophancy_search.visual_index import (INDEX_SCHEMA_VERSION, SIMILARITY_CAVEAT, DrawingIndex, IndexLimits,
                                            build_index_from_directory, load_index, make_manifest, query_index)
from sycophancy_search.visual_patent import VisualInputError
from sycophancy_search.visual_preprocess import EXTRACTOR_VERSION


def saved(tmp_path, index, name="index.json"):
    return index.save(tmp_path / name)


def rewrite(path, mutate, rehash=True):
    data = json.loads(path.read_text())
    mutate(data)
    if rehash:
        data["manifest"]["items_sha256"] = visual_index._canonical_items_sha(data["items"])
        data["manifest"]["item_count"] = len(data["items"])
    path.write_text(json.dumps(data))
    return path


def test_manifest_records_versions_time_count_corpus_and_hashes(tmp_path, synthetic_index):
    m = synthetic_index.manifest
    assert m["schema_version"] == INDEX_SCHEMA_VERSION
    assert m["feature_extractor_version"] == EXTRACTOR_VERSION
    assert m["created_at"] == "2026-01-01T00:00:00Z"
    assert m["item_count"] == len(SHAPES) == len(synthetic_index.items)
    assert m["corpus"]["name"] == "synthetic shapes" and m["corpus"]["approved_by"] == "test owner"
    assert m["preprocessing"]["canvas"] == 256 and set(m["score_weights"]) == {"phash", "dhash", "edge_orientation",
                                                                              "ink_layout"}
    drawings = tmp_path / "corpus" / "drawings"
    for item in synthetic_index.items:
        assert item["licence"] and item["source_url"].startswith("https://example.invalid/")
        assert item["sha256"] == hashlib.sha256((drawings / item["file"]).read_bytes()).hexdigest()
        assert item["features"]["extractor_version"] == EXTRACTOR_VERSION


def test_save_and_load_round_trip(tmp_path, synthetic_index):
    loaded = load_index(saved(tmp_path, synthetic_index))
    assert loaded.manifest == synthetic_index.manifest and loaded.items == synthetic_index.items


def test_feature_extractor_version_mismatch_is_refused(tmp_path, synthetic_index):
    p = rewrite(saved(tmp_path, synthetic_index),
                lambda d: d["manifest"].update(feature_extractor_version="drawing-preprocess-v0+visual-features-v1"))
    with pytest.raises(VisualInputError, match="feature extractor.*rebuild the index"):
        load_index(p)
    stale = DrawingIndex(dict(synthetic_index.manifest, feature_extractor_version="old"), synthetic_index.items)
    with pytest.raises(VisualInputError, match="feature version differs"):
        query_index(stale, shape_bytes("square"))


def test_schema_version_mismatch_is_refused(tmp_path, synthetic_index):
    p = rewrite(saved(tmp_path, synthetic_index), lambda d: d["manifest"].update(schema_version="drawing-index-v0"))
    with pytest.raises(VisualInputError, match="schema"):
        load_index(p)


def test_item_level_feature_version_mismatch_is_refused(tmp_path, synthetic_index):
    p = rewrite(saved(tmp_path, synthetic_index), lambda d: d["items"][0]["features"].update(extractor_version="x"))
    with pytest.raises(VisualInputError, match="another extractor"):
        load_index(p)


def test_tampered_content_and_count_are_refused(tmp_path, synthetic_index):
    p = saved(tmp_path, synthetic_index)
    rewrite(p, lambda d: d["items"][0].update(licence="changed after build"), rehash=False)
    with pytest.raises(VisualInputError, match="altered or damaged"):
        load_index(p)
    p = saved(tmp_path, synthetic_index, "b.json")
    rewrite(p, lambda d: d["manifest"].update(item_count=99), rehash=False)
    with pytest.raises(VisualInputError, match="item count"):
        load_index(p)


@pytest.mark.parametrize("field", ["licence", "source_url", "patent_number", "figure_id"])
def test_missing_provenance_refused(tmp_path, synthetic_index, field):
    p = rewrite(saved(tmp_path, synthetic_index), lambda d: d["items"][1].update({field: ""}))
    with pytest.raises(VisualInputError, match=field):
        load_index(p)


def test_bad_sha_unsafe_url_and_duplicates_refused(tmp_path, synthetic_index):
    p = rewrite(saved(tmp_path, synthetic_index), lambda d: d["items"][0].update(sha256="abc"))
    with pytest.raises(VisualInputError, match="sha256"):
        load_index(p)
    p = rewrite(saved(tmp_path, synthetic_index, "u.json"), lambda d: d["items"][0].update(source_url="javascript://x"))
    with pytest.raises(VisualInputError, match="http"):
        load_index(p)
    p = rewrite(saved(tmp_path, synthetic_index, "d.json"), lambda d: d["items"].append(dict(d["items"][0])))
    with pytest.raises(VisualInputError, match="duplicate"):
        load_index(p)


def test_resource_limits_enforced(tmp_path, synthetic_index):
    p = saved(tmp_path, synthetic_index)
    with pytest.raises(VisualInputError, match="items; the limit is 2"):
        load_index(p, IndexLimits(max_items=2))
    with pytest.raises(VisualInputError, match="memory limit"):
        load_index(p, IndexLimits(max_memory_bytes=10_000))
    with pytest.raises(VisualInputError, match="bytes; the limit"):
        load_index(p, IndexLimits(max_file_bytes=100))
    drawings, manifest = write_corpus(tmp_path / "c2")
    with pytest.raises(VisualInputError, match="limit is 3"):
        build_index_from_directory(drawings, manifest, corpus_name="c", approved_by="o", limits=IndexLimits(max_items=3))
    assert synthetic_index.manifest["limits"]["estimated_memory_bytes"] > 0


def test_non_index_files_refused(tmp_path):
    bad = tmp_path / "x.json"
    bad.write_text("{not json")
    with pytest.raises(VisualInputError, match="not valid JSON"):
        load_index(bad)
    bad.write_text("[]")
    with pytest.raises(VisualInputError, match="manifest and an items list"):
        load_index(bad)
    with pytest.raises(VisualInputError, match="regular file"):
        load_index(tmp_path / "missing.json")


@pytest.mark.parametrize("shape", SHAPES)
def test_query_returns_ranked_candidates_with_provenance_breakdown_and_caveat(synthetic_index, shape):
    out = query_index(synthetic_index, shape_bytes(shape, "JPEG", size=320, offset=(25, -15), scale=0.7))
    assert out["status"] == "ranked" and out["caveat"] == SIMILARITY_CAVEAT
    top = out["candidates"][0]
    assert top["provenance"]["source_url"].endswith("/" + shape) and top["rank"] == 1
    assert top["patent_number"].startswith("US") and top["figure_id"] == "FIG. 1"
    assert set(top["provenance"]) >= {"source_url", "licence", "drawing_sha256", "corpus", "corpus_approved_by"}
    br = top["score_breakdown"]
    assert set(br["components"]) == set(br["weights"]) == set(br["weighted_contributions"])
    assert abs(sum(br["weighted_contributions"].values()) - top["score"]) < 0.002
    assert out["query"]["metadata_stripped"] is True


def test_caveat_wording_and_no_match_verdicts(synthetic_index):
    for word in ("novelty", "infringement", "patentability"):
        assert word in SIMILARITY_CAVEAT
    out = query_index(synthetic_index, shape_bytes("circle"))
    text = json.dumps(out["candidates"]).lower()
    assert "match" not in text and "infring" not in text
    assert all(c["label"] == "visual_similarity_candidate" for c in out["candidates"])


def test_query_validation_applies(synthetic_index):
    with pytest.raises(VisualInputError, match="not recognised"):
        query_index(synthetic_index, b"hello")


def test_empty_index_is_reported_not_faked(synthetic_index):
    empty = DrawingIndex(make_manifest([], corpus={"name": "none", "approved_by": "o"}), [])
    out = query_index(empty, shape_bytes("square"))
    assert out["status"] == "empty_index" and out["candidates"] == [] and out["note"]


def test_top_k_bounds(synthetic_index):
    assert len(query_index(synthetic_index, shape_bytes("square"), top_k=2)["candidates"]) == 2
    assert len(query_index(synthetic_index, shape_bytes("square"), top_k=0)["candidates"]) == 1


def test_source_date_epoch_makes_created_at_reproducible(monkeypatch):
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1767225600")
    assert make_manifest([], corpus={})["created_at"] == "2026-01-01T00:00:00Z"
