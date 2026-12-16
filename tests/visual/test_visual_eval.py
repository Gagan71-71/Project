"""PT-06 harness: label source required, synthetic runs never reportable as real. No real drawings or labels here."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from visual_synth import shape_bytes
from sycophancy_search.visual_eval import (EVIDENCE_REAL, EVIDENCE_SYNTHETIC, LabelSetError, NotRealEvaluationError,
                                           assert_reportable_as_real, corpus_looks_synthetic, evaluate_index,
                                           format_report, load_label_set, validate_label_set)
from sycophancy_search.visual_index import DrawingIndex

ROOT = Path(__file__).resolve().parents[2]


def _labels(index, kind="synthetic", **over):
    data = {"label_set_name": "shape smoke test",
            "label_source": {"kind": kind, "labelled_by": "test generator", "description": "shape identity"},
            "corpus_sha256": index.manifest["corpus_sha256"],
            "queries": [
                {"query_id": "q-tri", "query_file": "queries/triangle.png",
                 "relevant": [{"patent_number": "US9000003", "figure_id": "FIG. 1"}]},
                {"query_id": "q-circle", "query_file": "queries/circle.png",
                 "relevant": [{"patent_number": "US9000001", "figure_id": "FIG. 1"}]},
                {"query_id": "q-item", "query_index_item": "US9000000 · FIG. 1",
                 "relevant": [{"patent_number": "US9000002", "figure_id": "FIG. 1"}]},
            ]}
    data.update(over)
    return data


def _write(tmp_path, data):
    (tmp_path / "queries").mkdir(exist_ok=True)
    (tmp_path / "queries" / "triangle.png").write_bytes(shape_bytes("triangle", offset=(12, 6)))
    (tmp_path / "queries" / "circle.png").write_bytes(shape_bytes("circle", scale=0.9))
    p = tmp_path / "labels.json"
    p.write_text(json.dumps(data))
    return p


def _real_looking(index):
    """Same features, but provenance that does not look like test material (to exercise the real path)."""
    items = [dict(it, source_url=f"https://patents.uspto.gov/{it['patent_number']}", licence="Public domain (US)")
             for it in index.items]
    manifest = dict(index.manifest, corpus=dict(index.manifest["corpus"], name="owner-approved sample"))
    from sycophancy_search.visual_index import corpus_digest
    manifest["corpus_sha256"] = corpus_digest(items)
    return DrawingIndex(manifest, items)


@pytest.mark.parametrize("mutate, message", [
    (lambda d: d.pop("label_source"), "no label_source"),
    (lambda d: d["label_source"].update(kind=""), "kind must be one of"),
    (lambda d: d["label_source"].update(kind="crowd_guess"), "kind must be one of"),
    (lambda d: d["label_source"].update(labelled_by=" "), "labelled_by is required"),
    (lambda d: d.pop("corpus_sha256"), "corpus_sha256 is required"),
    (lambda d: d.update(queries=[]), "no queries"),
    (lambda d: d["queries"][0].update(relevant=[]), "no relevance labels"),
    (lambda d: d["queries"][0].pop("relevant"), "no relevance labels"),
    (lambda d: d["queries"][1].update(query_id="q-tri"), "unique query_id"),
    (lambda d: d["queries"][0].update(query_index_item="US9000000 · FIG. 1"), "exactly one of"),
    (lambda d: d["queries"][0]["relevant"].append({"patent_number": "US1"}), "patent_number and figure_id"),
])
def test_label_set_refusals(synthetic_index, mutate, message):
    data = _labels(synthetic_index)
    mutate(data)
    with pytest.raises(LabelSetError, match=message):
        validate_label_set(data)


def test_synthetic_run_is_marked_and_cannot_be_reported_as_real(tmp_path, synthetic_index):
    labels, sha = load_label_set(_write(tmp_path, _labels(synthetic_index)))
    report = evaluate_index(synthetic_index, labels, label_set_sha256=sha, base_dir=tmp_path,
                            evaluated_at="2026-01-01T00:00:00Z")
    assert report["evidence_class"] == EVIDENCE_SYNTHETIC and report["reportable_as_real"] is False
    assert "the labels are synthetic" in report["not_real_because"]
    assert report["queries"] == 3 and set(report["metrics"]) == {"recall@1", "recall@5", "recall@10", "mrr",
                                                                 "hit_rate@10"}
    assert report["metrics"]["recall@10"] == 1.0  # four drawings, so every label is within the top ten
    assert format_report(report).startswith("# SYNTHETIC SMOKE TEST - NOT A REAL EVALUATION")
    with pytest.raises(NotRealEvaluationError, match="synthetic"):
        assert_reportable_as_real(report)


def test_human_labels_on_a_synthetic_corpus_are_still_not_real(tmp_path, synthetic_index):
    assert corpus_looks_synthetic(synthetic_index)
    labels, _ = load_label_set(_write(tmp_path, _labels(synthetic_index, kind="human_expert")))
    report = evaluate_index(synthetic_index, labels, base_dir=tmp_path)
    assert report["evidence_class"] == EVIDENCE_SYNTHETIC
    assert report["not_real_because"] == ["the indexed corpus is synthetic test material"]
    with pytest.raises(NotRealEvaluationError):
        assert_reportable_as_real(report)


def test_human_labels_on_a_non_synthetic_corpus_are_reportable(tmp_path, synthetic_index):
    index = _real_looking(synthetic_index)
    assert not corpus_looks_synthetic(index)
    labels, _ = load_label_set(_write(tmp_path, _labels(index, kind="examiner_citations")))
    report = evaluate_index(index, labels, base_dir=tmp_path)
    assert report["evidence_class"] == EVIDENCE_REAL
    assert_reportable_as_real(report)
    assert any("Only 3 labelled queries" in w for w in report["warnings"])


def test_index_item_query_excludes_itself_and_metrics_are_computed_from_ranks(tmp_path, synthetic_index):
    labels, _ = load_label_set(_write(tmp_path, _labels(synthetic_index)))
    report = evaluate_index(synthetic_index, labels, base_dir=tmp_path)
    row = next(r for r in report["per_query"] if r["query_id"] == "q-item")
    assert row["found_ranks"] and max(row["found_ranks"]) <= 3
    assert row["reciprocal_rank"] == round(1 / row["found_ranks"][0], 6)
    tri = next(r for r in report["per_query"] if r["query_id"] == "q-tri")
    assert tri["found_ranks"] == [1] and tri["recall@1"] == 1.0


def test_labels_for_another_corpus_are_refused(tmp_path, synthetic_index):
    labels, _ = load_label_set(_write(tmp_path, _labels(synthetic_index, corpus_sha256="a" * 64)))
    with pytest.raises(LabelSetError, match="different corpus"):
        evaluate_index(synthetic_index, labels, base_dir=tmp_path)


def test_label_missing_from_index_counts_as_miss(tmp_path, synthetic_index):
    data = _labels(synthetic_index)
    data["queries"][0]["relevant"].append({"patent_number": "US1234567", "figure_id": "FIG. 3"})
    labels, _ = load_label_set(_write(tmp_path, data))
    report = evaluate_index(synthetic_index, labels, base_dir=tmp_path)
    assert report["labels_missing_from_index"] == [{"query_id": "q-tri", "label": "US1234567 · FIG. 3"}]
    row = next(r for r in report["per_query"] if r["query_id"] == "q-tri")
    assert row["recall@10"] == 0.5


def test_query_file_outside_label_folder_is_refused(tmp_path, synthetic_index):
    data = _labels(synthetic_index)
    data["queries"][0]["query_file"] = "../escape.png"
    (tmp_path.parent / "escape.png").write_bytes(shape_bytes("square"))
    labels, _ = load_label_set(_write(tmp_path, data))
    with pytest.raises(LabelSetError, match="inside the label set"):
        evaluate_index(synthetic_index, labels, base_dir=tmp_path)


def test_query_that_is_its_only_label_is_refused(tmp_path, synthetic_index):
    data = _labels(synthetic_index)
    data["queries"][2]["relevant"] = [{"patent_number": "US9000000", "figure_id": "FIG. 1"}]
    labels, _ = load_label_set(_write(tmp_path, data))
    with pytest.raises(LabelSetError, match="query drawing itself"):
        evaluate_index(synthetic_index, labels, base_dir=tmp_path)


def test_cli_writes_marked_report_and_require_real_refuses(tmp_path, synthetic_index):
    index_path = synthetic_index.save(tmp_path / "index.json")
    labels = _write(tmp_path, _labels(synthetic_index))
    script = ROOT / "scripts" / "patents" / "evaluate_drawing_index.py"
    out = tmp_path / "out" / "eval.json"
    run = subprocess.run([sys.executable, str(script), "--index", str(index_path), "--labels", str(labels),
                          "--output", str(out), "--evaluated-at", "2026-01-01T00:00:00Z"],
                         capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    assert json.loads(out.read_text())["evidence_class"] == EVIDENCE_SYNTHETIC
    assert out.with_suffix(".md").read_text().startswith("# SYNTHETIC SMOKE TEST")
    strict = subprocess.run([sys.executable, str(script), "--index", str(index_path), "--labels", str(labels),
                             "--output", str(tmp_path / "strict.json"), "--require-real"],
                            capture_output=True, text=True, timeout=120)
    assert strict.returncode == 3 and not (tmp_path / "strict.json").exists()
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"queries": []}))
    refused = subprocess.run([sys.executable, str(script), "--index", str(index_path), "--labels", str(bad),
                              "--output", str(tmp_path / "x.json")], capture_output=True, text=True, timeout=120)
    assert refused.returncode == 2 and "label_source" in refused.stderr
