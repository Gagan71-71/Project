"""PT-05: an index records its corpus and configuration digests, and a rebuild from the same inputs reproduces it."""
import json

import pytest

from visual_synth import shape_bytes, write_corpus
from sycophancy_search.visual_index import (build_index_from_directory, config_digest, corpus_digest, load_index,
                                            summarise_manifest, verify_rebuild)
from sycophancy_search.visual_patent import VisualInputError


def _build(root, created_at="2026-01-01T00:00:00Z"):
    drawings, manifest = write_corpus(root)
    index, rejected = build_index_from_directory(drawings, manifest, corpus_name="synthetic shapes",
                                                 approved_by="test owner", created_at=created_at)
    assert rejected == []
    return index, drawings, manifest


def test_manifest_records_corpus_config_and_manifest_file_digests(tmp_path):
    index, _, manifest = _build(tmp_path)
    m = index.manifest
    assert m["corpus_sha256"] == corpus_digest(index.items)
    assert m["config_sha256"] == config_digest(m)
    assert len(m["corpus"]["manifest_file_sha256"]) == 64
    assert m["feature_extractor_version"] and m["score_weights"] and m["preprocessing"]
    s = summarise_manifest(m)
    assert s["corpus_sha256"] == m["corpus_sha256"] and s["config_sha256"] == m["config_sha256"]


def test_two_builds_of_same_inputs_are_byte_identical(tmp_path):
    a, _, _ = _build(tmp_path / "a")
    b, _, _ = _build(tmp_path / "b")
    assert a.to_json() == b.to_json()


def test_corpus_digest_is_order_independent_and_feature_independent(tmp_path):
    index, _, _ = _build(tmp_path)
    items = list(reversed(index.items))
    assert corpus_digest(items) == corpus_digest(index.items)
    stripped = [dict(it, features={}) for it in index.items]
    assert corpus_digest(stripped) == corpus_digest(index.items)


def test_verify_rebuild_reports_reproducible_for_same_inputs(tmp_path):
    index, drawings, manifest = _build(tmp_path)
    path = index.save(tmp_path / "index.json")
    report = verify_rebuild(load_index(path), drawings, manifest)
    assert report["reproducible"] is True
    assert report["differences"] == [] and report["not_recorded_in_index"] == [] and report["rejected_rows"] == []


def test_verify_rebuild_detects_changed_drawing(tmp_path):
    index, drawings, manifest = _build(tmp_path)
    (drawings / "circle.png").write_bytes(shape_bytes("circle", offset=(30, 0)))
    report = verify_rebuild(index, drawings, manifest)
    assert report["reproducible"] is False
    assert "items_sha256" in report["differences"] and "corpus_sha256" in report["differences"]


def test_verify_rebuild_detects_changed_provenance_in_manifest(tmp_path):
    index, drawings, manifest = _build(tmp_path)
    manifest.write_text(manifest.read_text().replace("example.invalid/synthetic/cross", "example.invalid/other"))
    report = verify_rebuild(index, drawings, manifest)
    assert report["reproducible"] is False
    assert {"corpus_sha256", "corpus_manifest_file_sha256"} <= set(report["differences"])


def test_verify_rebuild_reports_missing_drawing_as_not_reproducible(tmp_path):
    index, drawings, manifest = _build(tmp_path)
    (drawings / "square.png").unlink()
    report = verify_rebuild(index, drawings, manifest)
    assert report["reproducible"] is False and report["rejected_rows"]


def test_old_index_without_digests_is_reported_not_recorded(tmp_path):
    index, drawings, manifest = _build(tmp_path)
    data = json.loads(index.to_json())
    for key in ("corpus_sha256", "config_sha256"):
        data["manifest"].pop(key)
    data["manifest"]["corpus"].pop("manifest_file_sha256")
    p = tmp_path / "old.json"
    p.write_text(json.dumps(data))
    old = load_index(p)
    report = verify_rebuild(old, drawings, manifest)
    assert report["not_recorded_in_index"] == ["corpus_manifest_file_sha256"]
    assert report["reproducible"] is True


@pytest.mark.parametrize("key", ["corpus_sha256", "config_sha256"])
def test_tampered_digest_is_refused_on_load(tmp_path, key):
    index, _, _ = _build(tmp_path)
    data = json.loads(index.to_json())
    data["manifest"][key] = "0" * 64
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(data))
    with pytest.raises(VisualInputError):
        load_index(p)


def test_changed_score_weights_change_config_digest(tmp_path):
    index, _, _ = _build(tmp_path)
    m = dict(index.manifest)
    weights = dict(m["score_weights"])
    first = next(iter(weights))
    weights[first] = weights[first] + 0.01
    m["score_weights"] = weights
    assert config_digest(m) != index.manifest["config_sha256"]
