"""RS-07 / RS-10: offline metrics harness over recorded scenario-runner results."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from sycophancy_search import provider_metrics as pm

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("runner_for_metrics", ROOT / "benchmark/provider_scenario_runner.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def _cell(provider, scenario, ids, status="success", latency=10.0, error_class="", duplicates=0):
    ranked = [{"identity": f"doi:{i}" if i.startswith("10.") else f"pmid:{i}",
               "doi": i if i.startswith("10.") else None, "pmid": None if i.startswith("10.") else i} for i in ids]
    return {"pass": 1, "provider": provider, "scenario": scenario, "status": status, "records": len(ids),
            "duplicates": duplicates, "error_class": error_class, "latency_ms": {"search": latency},
            "ranked_records": ranked}


CELLS = [
    _cell("A", "P1", ["10.1/a", "10.1/b", "10.1/c", "10.1/c"], duplicates=1, latency=10),
    _cell("B", "P1", ["10.1/b", "10.1/c", "900"], latency=30),
    _cell("A", "P2", [], status="zero_results", latency=5),
    _cell("B", "P2", [], status="provider_timeout", error_class="timeout", latency=100),
    _cell("A", "P1", ["10.1/z"], latency=1) | {"pass": 2},  # second pass is ignored by default
]


def _entry(report, name):
    return next(e for e in report["providers"] if e["provider"] == name)


def test_per_provider_metrics_from_recorded_cells():
    report = pm.compute_provider_metrics(CELLS, source={"data_origin": "unit"})
    a, b = _entry(report, "A"), _entry(report, "B")
    assert (a["cells"], a["coverage"], a["records"]) == (2, 0.5, 4)
    assert (a["unique_identities"], a["unique_dois"], a["unique_pmids"]) == (3, 3, 0)
    assert a["duplicate_rate"] == 0.25
    assert a["dois_found_by_no_other_provider"] == 1 and b["pmids_found_by_no_other_provider"] == 1
    assert (a["error_rate"], a["empty_rate"], a["abstention_rate"]) == (0.0, 0.5, 0.5)
    assert (b["error_rate"], b["error_classes"], b["abstention_rate"]) == (0.5, {"timeout": 1}, 0.0)
    assert a["latency_ms"] == {"p50": 7.5, "p95": 9.8, "max": 10.0}
    assert b["doi_coverage"] == round(2 / 3, 4) and b["pmid_coverage"] == round(1 / 3, 4)


def test_top10_overlap_is_jaccard_over_shared_queries():
    report = pm.compute_provider_metrics(CELLS)
    (pair,) = report["top10_overlap"]
    # A top-10 {a,b,c}, B top-10 {b,c,900}: 2 shared of 4 distinct.
    assert pair == {"providers": ["A", "B"], "queries_compared": 1, "mean_jaccard_top10": 0.5,
                    "mean_shared_top10": 2.0}
    assert _entry(report, "A")["mean_top10_jaccard_with_other_providers"] == 0.5


def test_all_passes_option_includes_later_passes():
    assert pm.compute_provider_metrics(CELLS, pass_no=None)["pooled"]["cells"] == 5
    assert pm.compute_provider_metrics(CELLS)["pooled"]["cells"] == 4


def test_human_metrics_are_explicitly_not_run():
    human = pm.compute_provider_metrics(CELLS)["human_evaluation"]
    assert human["status"] == "NOT_RUN" and human["reason"].startswith("DEFERRED")
    assert human["metrics"] == {"ndcg@5": "NOT_RUN", "ndcg@10": "NOT_RUN", "precision@10": "NOT_RUN",
                                "recall@10": "NOT_RUN"}


def test_reports_without_identities_say_so_instead_of_guessing():
    cells = [{k: v for k, v in c.items() if k != "ranked_records"} for c in CELLS[:2]]
    report = pm.compute_provider_metrics(cells)
    assert report["identity_data"].startswith("absent")
    assert _entry(report, "A")["unique_dois"] is None and _entry(report, "A")["coverage"] == 1.0


def test_metrics_from_an_offline_runner_report_and_cli(tmp_path, no_network, capsys):
    report = runner.run("offline", per_provider=20, passes=2)
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report))
    assert pm.main(["--input", str(path), "--out", str(tmp_path / "m.json"), "--markdown", str(tmp_path / "m.md")]) == 0
    metrics = json.loads((tmp_path / "m.json").read_text())
    assert metrics["source"]["data_origin"] == "synthetic_offline_fixture" and metrics["pass"] == 1
    assert {e["provider"] for e in metrics["providers"]} == set(runner.PROVIDER_NAMES)
    crossref = next(e for e in metrics["providers"] if e["provider"] == "Crossref")
    assert crossref["error_rate"] == 0.2 and crossref["error_classes"] == {"http_5xx": 1}
    arxiv = next(e for e in metrics["providers"] if e["provider"] == "arXiv")
    assert arxiv["abstention_rate"] == 0.4
    assert len(metrics["top10_overlap"]) == 15  # six providers, every pair
    assert "NOT_RUN" in (tmp_path / "m.md").read_text()


def test_cli_refuses_input_that_is_not_a_runner_report(tmp_path, capsys):
    path = tmp_path / "x.json"
    path.write_text("{}")
    assert pm.main(["--input", str(path)]) == 1
    with pytest.raises(ValueError):
        pm.cells_from_document("nope")
