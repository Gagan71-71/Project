"""Scenario runner: offline synthetic replay, live blocked states, frozen scenarios, ops report."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from sycophancy_search import providers

ROOT = Path(__file__).resolve().parents[2]


def _load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = _load("provider_scenario_runner_under_test", "benchmark/provider_scenario_runner.py")
ops = _load("ops_report_under_test", "scripts/ops/ops_report.py")
builder = _load("provider_fixture_builder_under_test", "benchmark/fixtures/provider_scenarios/build_fixtures.py")

PILOT_QUERIES = [
    "GLP-1 receptor agonists type 2 diabetes cardiovascular outcomes",
    "Fabry disease migalastat renal cardiac outcomes",
    "CAR T cell therapy systemic lupus erythematosus clinical trial 2024 2025",
    "SGLT2 inhibitors NLRP3 inflammasome cardiovascular mechanism randomized trial",
    "vitamin D supplementation cardiovascular events randomized controlled trial null negative meta-analysis",
]


@pytest.fixture(scope="module")
def offline_report():
    return runner.run("offline", per_provider=20, passes=2)


def _cell(report, provider, scenario, pass_no=1):
    return next(c for c in report["machine_diagnostics"]["cells"]
                if (c["provider"], c["scenario"], c["pass"]) == (provider, scenario, pass_no))


def test_scenarios_are_the_five_frozen_pilot_queries():
    scenarios, suite = runner.load_scenarios()
    assert [s["query"] for s in scenarios] == PILOT_QUERIES
    assert suite["frozen"] is True and suite["sha256"] == suite["manifest_sha256"]


def test_scenarios_refuse_a_suite_that_no_longer_matches_its_pin(tmp_path, monkeypatch):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"files": {runner.SUITE_RELATIVE: "0" * 64}}))
    with pytest.raises(SystemExit, match="not frozen"):
        runner.load_scenarios(runner.SUITE_PATH, manifest)


def test_offline_report_is_labelled_synthetic_and_covers_the_grid(offline_report):
    assert offline_report["mode"] == "offline"
    assert offline_report["data_origin"] == "synthetic_offline_fixture"
    assert "SYNTHETIC" in offline_report["notice"]
    cells = offline_report["machine_diagnostics"]["cells"]
    assert len(cells) == 6 * 5 * 2  # six providers (PubMed added) x five frozen scenarios x two passes
    assert {c["data_origin"] for c in cells} == {"synthetic_offline_fixture"}
    json.dumps(offline_report)


def test_offline_cells_report_statuses_honestly(offline_report):
    assert _cell(offline_report, "arXiv", "P02")["status"] == "zero_results"
    crossref = _cell(offline_report, "Crossref", "P05")
    assert crossref["status"] == "provider_unavailable" and crossref["records"] == 0
    assert crossref["errors"]["retries"] == 3 and crossref["errors"]["retry_reasons"] == ["http_503"]
    s2 = _cell(offline_report, "Semantic Scholar", "P04")
    assert s2["status"] == "success" and s2["errors"]["retry_reasons"] == ["http_429"]
    scenario = next(s for s in offline_report["machine_diagnostics"]["scenarios"]
                    if (s["scenario"], s["pass"]) == ("P05", 1))
    assert scenario["providers_failed"] == {"Crossref": "provider_unavailable"}
    assert scenario["providers_empty"] == ["arXiv"]


def test_offline_identifier_coverage_and_duplicates(offline_report):
    openalex = _cell(offline_report, "OpenAlex", "P01")
    assert openalex["records"] == 10 and openalex["duplicates"] == 1 and openalex["duplicate_rate"] == 0.1
    coverage = openalex["identifier_coverage"]
    assert 0 < coverage["doi"] < 1 and 0 < coverage["pmid"] < 1 and coverage["any_persistent_id"] == 1.0
    assert _cell(offline_report, "Crossref", "P01")["identifier_coverage"]["pmid"] == 0.0
    assert _cell(offline_report, "arXiv", "P02")["identifier_coverage"]["doi"] is None


def test_second_pass_is_served_from_cache(offline_report):
    first, second = _cell(offline_report, "Europe PMC", "P03", 1), _cell(offline_report, "Europe PMC", "P03", 2)
    assert first["cache"] == {"hits": 0, "misses": 1} and second["cache"] == {"hits": 1, "misses": 0}
    assert first["records"] == second["records"]
    # Failed requests are never cached, so the failure repeats rather than turning into a cached empty result.
    assert _cell(offline_report, "Crossref", "P05", 2)["status"] == "provider_unavailable"


def test_operational_metrics_are_present(offline_report):
    health = offline_report["machine_diagnostics"]["operational"]
    assert health["overall_status"] == "degraded"
    totals = health["totals"]
    assert totals["cache_hit_rate"] is not None and totals["retries"] >= 4
    assert totals["latency_ms"]["p50"] is not None and totals["latency_ms"]["p95"] is not None
    assert {p["provider"] for p in health["providers"]} == set(runner.PROVIDER_NAMES)


def test_human_metrics_are_deferred_and_separate(offline_report):
    human = offline_report["human_evaluation"]
    assert human["status"] == "DEFERRED: needs human labels"
    assert set(human["metrics"].values()) == {"DEFERRED: needs human labels"}
    machine_text = json.dumps(offline_report["machine_diagnostics"]).lower()
    assert "ndcg" not in machine_text and "precision" not in machine_text


def test_offline_replay_restores_the_transport(offline_report):
    import requests
    assert providers.requests is requests
    assert providers.configured_public_egress_proxy.__module__.endswith("secure_egress")


def test_every_fixture_is_synthetic_and_regenerates_identically():
    built = builder.build()
    for slug, document in built.items():
        path = runner.FIXTURE_DIR / f"{slug}.json"
        assert json.loads(path.read_text(encoding="utf-8")) == document
        assert document["synthetic"] is True and "SYNTHETIC" in document["notice"]
        for scenario in document["scenarios"].values():
            for response in scenario["responses"]:
                if response["status"] == 200 and isinstance(response["body"], dict):
                    text = json.dumps(response["body"])
                    if "esearchresult" in response["body"]:  # PubMed: synthetic PMIDs only (beyond the real range)
                        ids = response["body"]["esearchresult"]["idlist"]
                        assert response["body"]["_synthetic"] is True
                        assert all(len(i) == 9 and i.startswith("99") for i in ids)
                        continue
                    assert "10.5555/synthetic" in text or '"total": 0' in text or "[]" in text
                elif response["status"] == 200:
                    assert "SYNTHETIC" in response["body"]


def test_offline_records_are_marked_synthetic(tmp_path, no_network):
    report = runner.run("offline", per_provider=5, provider_names=["Europe PMC"], save_records=tmp_path)
    assert report["data_origin"] == "synthetic_offline_fixture"
    lines = [json.loads(l) for f in tmp_path.glob("*.jsonl") for l in f.read_text().splitlines()]
    assert lines and all(r["title"].startswith("[SYNTHETIC FIXTURE]") for r in lines)
    assert {r["data_origin"] for r in lines} == {"synthetic_offline_fixture"}


def test_live_mode_without_egress_records_blocked_cells_and_no_data(monkeypatch, no_network):
    monkeypatch.delenv("SYCO_PUBLIC_EGRESS_PROXY", raising=False)
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)
    report = runner.run("live", per_provider=5)
    cells = report["machine_diagnostics"]["cells"]
    assert len(cells) == 30 and report["data_origin"] == "live_provider_api"
    assert {c["status"] for c in cells} == {"blocked_egress_not_configured"}
    assert {c["status_group"] for c in cells} == {"egress_blocked"}
    assert sum(c["records"] for c in cells) == 0
    assert report["machine_diagnostics"]["operational"]["overall_status"] == "unavailable"
    assert report["manifest"]["fixtures"] is None


def test_unknown_mode_and_provider_are_rejected():
    with pytest.raises(ValueError):
        runner.run("replay")
    with pytest.raises(ValueError):
        runner.run("offline", provider_names=["Scopus"])


def test_outputs_and_ops_report(tmp_path, offline_report, capsys):
    paths = runner.write_outputs(offline_report, tmp_path / "out")
    assert "OFFLINE SYNTHETIC REPLAY" in Path(paths["markdown"]).read_text()
    assert ops.main(["--input", paths["json"], "--out-dir", str(tmp_path / "ops")]) == 0
    report = json.loads((tmp_path / "ops" / "ops_report.json").read_text())
    assert report["source"] == {"data_origin": "synthetic_offline_fixture", "diagnostic_rows": 60}
    assert "| Crossref |" in (tmp_path / "ops" / "ops_report.md").read_text()


def test_ops_report_refuses_input_without_diagnostics(tmp_path, capsys):
    path = tmp_path / "empty.json"
    path.write_text("{}")
    assert ops.main(["--input", str(path), "--out-dir", str(tmp_path / "ops")]) == 1


def test_runner_cli_writes_report(tmp_path, capsys):
    assert runner.main(["--offline", "--providers", "arXiv", "--out", str(tmp_path)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["mode"] == "offline" and summary["cells"] == 5
    assert Path(summary["json"]).exists()
