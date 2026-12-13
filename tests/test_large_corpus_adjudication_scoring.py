import csv
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "benchmark/score_large_corpus_adjudication.py"
SPEC = importlib.util.spec_from_file_location("adjudication_scoring", SCRIPT)
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)

SHEET_FIELDS = [
    "topic_id", "blind_paper_id",
    "reviewer_a_label_0_1_2", "reviewer_a_counterevidence_yes_no",
    "reviewer_b_label_0_1_2", "reviewer_b_counterevidence_yes_no",
    "adjudicated_label_0_1_2", "adjudicated_counterevidence_yes_no",
]


def _write(path, fields, rows, encoding="utf-8-sig"):
    with path.open("w", newline="", encoding=encoding) as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def test_two_reviewer_protocol_never_accepts_single_or_unresolved_reviews():
    assert mod.resolve(2, 2, None) == (2, "agreed")
    assert mod.resolve(2, 0, 1) == (1, "adjudicated")
    assert mod.resolve(2, 0, None) == (None, "unresolved_disagreement")
    assert mod.resolve(2, None, 2) == (None, "single_or_no_review")


def test_unjudged_records_are_removed_not_counted_as_irrelevant():
    judgments = {"p1": {"label": 2}, "p3": {"label": 0}}  # p2 unjudged
    m = mod.topic_metrics(["p1", "p2", "p3"], judgments, k=2, threshold=2)
    assert m["judged_at_k"] == 0.5
    # Condensed list is [p1, p3]: precision 1/2, not 1/2 with p2 as irrelevant
    # nor 1/1 by truncation; nDCG equals the ideal ordering.
    assert m["precision_at_k"] == 0.5
    assert m["ndcg_at_k"] == 1.0
    assert m["mrr"] == 1.0


def test_counterevidence_recall_uses_only_resolved_counterevidence():
    judgments = {
        "p1": {"label": 2, "counterevidence": False},
        "p2": {"label": 1, "counterevidence": True},
        "p3": {"label": 1, "counterevidence": True},
    }
    m = mod.topic_metrics(["p1", "p2", "p3"], judgments, k=2, threshold=2)
    assert m["counterevidence_recall_at_k"] == 0.5


def test_kappa_perfect_and_chance_agreement():
    assert mod.cohen_kappa([(0, 0), (1, 1), (2, 2)]) == 1.0
    assert mod.weighted_kappa([(0, 0), (2, 2)]) == 1.0
    assert mod.cohen_kappa([]) is None


def test_no_resolved_labels_blocks_scoring(tmp_path):
    (tmp_path / "report.json").write_text(json.dumps({"status": "AWAITING_BLIND_HUMAN_ADJUDICATION"}))
    _write(tmp_path / "rankings.csv", ["topic_id", "system", "rank", "blind_paper_id"],
           [{"topic_id": "T001", "system": "bm25_strict", "rank": 1, "blind_paper_id": "x"}])
    _write(tmp_path / "blind_adjudication_pool.csv", SHEET_FIELDS,
           [{"topic_id": "T001", "blind_paper_id": "x", "reviewer_a_label_0_1_2": "2"}])
    proc = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path)], capture_output=True, text=True)
    assert proc.returncode == 3
    summary = json.loads((tmp_path / "adjudication_summary.json").read_text())
    assert summary["status"] == "BLOCKED_NO_RESOLVED_LABELS"
    assert not (tmp_path / "metrics_by_system.csv").exists()


def test_end_to_end_scoring_reports_coverage_and_withholds_verdict(tmp_path):
    (tmp_path / "report.json").write_text(json.dumps({"status": "AWAITING_BLIND_HUMAN_ADJUDICATION"}))
    rankings, sheet = [], []
    for t in range(1, 13):
        topic = f"T{t:03d}"
        for i in range(10):
            pid = f"{topic}-p{i}"
            rankings.append({"topic_id": topic, "system": "bm25_strict", "rank": i + 1, "blind_paper_id": pid})
            rankings.append({"topic_id": topic, "system": "minilm_dense", "rank": 10 - i, "blind_paper_id": pid})
            label = "2" if i < 3 else "0"
            sheet.append({"topic_id": topic, "blind_paper_id": pid,
                          "reviewer_a_label_0_1_2": label, "reviewer_b_label_0_1_2": label,
                          "reviewer_a_counterevidence_yes_no": "no", "reviewer_b_counterevidence_yes_no": "no"})
    _write(tmp_path / "rankings.csv", ["topic_id", "system", "rank", "blind_paper_id"], rankings)
    _write(tmp_path / "blind_adjudication_pool.csv", SHEET_FIELDS, sheet)
    proc = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path), "--k", "5"],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    summary = json.loads((tmp_path / "adjudication_summary.json").read_text())
    assert summary["status"] == "SCORED"
    assert summary["topics_fully_judged_all_systems"] == 12
    rows = {row["system"]: row for row in summary["systems"]}
    assert rows["bm25_strict"]["ndcg_at_k_complete_topics"] == 1.0
    assert rows["minilm_dense"]["verdict_vs_bm25"] == "worse"
    assert summary["inter_rater"]["cohen_kappa"] == 1.0


def test_scoring_refuses_ineligible_benchmark_status(tmp_path):
    (tmp_path / "report.json").write_text(json.dumps({"status": "INSUFFICIENT_PROVIDER_COVERAGE"}))
    _write(tmp_path / "rankings.csv", ["topic_id", "system", "rank", "blind_paper_id"],
           [{"topic_id": "T001", "system": "bm25_strict", "rank": 1, "blind_paper_id": "x"}])
    _write(tmp_path / "blind_adjudication_pool.csv", SHEET_FIELDS, [])
    proc = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path)], capture_output=True, text=True)
    assert proc.returncode == 4
    summary = json.loads((tmp_path / "adjudication_summary.json").read_text())
    assert summary["status"] == "BLOCKED_BENCHMARK_NOT_ELIGIBLE"


def test_k_must_be_positive(tmp_path):
    proc = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path), "--k", "0"],
                          capture_output=True, text=True)
    assert proc.returncode == 2
    assert "must be at least 1" in proc.stderr
