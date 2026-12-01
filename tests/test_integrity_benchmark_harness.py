"""Deterministic CLI and fixture coverage for the three-way integrity benchmark."""
import importlib.util
from pathlib import Path

import pandas as pd
import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "benchmark" / "integrity_benchmark.py"
SPEC = importlib.util.spec_from_file_location("integrity_benchmark_under_test", SCRIPT)
BENCHMARK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BENCHMARK)


def _fixture_exports(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{
        "title": "Engine fixture paper",
        "doi": "10.1234/engine.fixture",
        "url": "https://example.org/engine",
        "arxiv_id": "",
        "pmid": "",
        "pmcid": "",
        "openalex_id": "W1234567890",
        "semantic_scholar_id": "",
    }]).to_csv(directory / "engine_results_57.csv", index=False)
    pd.DataFrame([{
        "Paper": "Consensus fixture paper",
        "DOI": "10.1234/consensus.fixture",
        "Consensus URL": "https://example.org/consensus",
        "PMID": "",
        "PMCID": "",
        "OpenAlex ID": "",
    }]).to_csv(directory / "consensus_50_enriched.csv", index=False)
    pd.DataFrame([{
        "Title": "Scopus fixture paper",
        "DOI": "10.1234/scopus.fixture",
        "Link": "https://example.org/scopus",
    }]).to_csv(directory / "scopus_133_screened.csv", index=False)


def test_benchmark_default_mode_is_offline_and_outputs_are_reproducible(tmp_path, monkeypatch, capsys):
    input_dir = tmp_path / "fixtures"
    output_dir = tmp_path / "generated"
    _fixture_exports(input_dir)
    original_inputs = {path.name: path.read_bytes() for path in input_dir.iterdir()}

    def reject_live_call(*args, **kwargs):
        pytest.fail("Offline benchmark mode must never call audit_record")

    monkeypatch.setattr(BENCHMARK, "audit_record", reject_live_call)
    result = BENCHMARK.main([
        "--input-dir", str(input_dir),
        "--output-dir", str(output_dir),
    ])

    assert result == 0
    audit = pd.read_csv(output_dir / "three_way_integrity_audit.csv", dtype="string").fillna("")
    summary = pd.read_csv(output_dir / "three_way_integrity_summary.csv")

    assert len(audit) == 3
    assert set(audit["platform"]) == {"Engine", "Consensus", "Scopus"}
    assert set(audit["publication_decision"]) == {"not_tested"}
    assert set(audit["integrity_status"]) == {"not_tested"}
    assert set(audit["link_status"]) == {"not_tested"}
    assert dict(zip(summary["platform"], summary["records"])) == {
        "Consensus": 1, "Engine": 1, "Scopus": 1,
    }
    assert dict(zip(summary["platform"], summary["not_tested"])) == {
        "Consensus": 1, "Engine": 1, "Scopus": 1,
    }
    assert {path.name: path.read_bytes() for path in input_dir.iterdir()} == original_inputs
    assert "Live registry and HTTP checks: False" in capsys.readouterr().out


def test_live_benchmark_mode_is_explicit_and_forwards_timeout(tmp_path, monkeypatch):
    input_dir = tmp_path / "fixtures"
    output_dir = tmp_path / "live-output"
    _fixture_exports(input_dir)
    calls = []

    def fake_audit(record, timeout, require_reachable):
        calls.append((record, timeout, require_reachable))
        return {
            "publication_decision": "quarantine",
            "integrity_status": "inconclusive",
            "identifier_checks": {},
            "link_check": {"status": "not_checked"},
            "link_checks": [],
            "verified_identifier_types": [],
            "mismatched_identifier_types": [],
        }

    monkeypatch.setattr(BENCHMARK, "audit_record", fake_audit)
    assert BENCHMARK.main([
        "--input-dir", str(input_dir),
        "--output-dir", str(output_dir),
        "--live",
        "--timeout", "3",
    ]) == 0

    assert len(calls) == 3
    assert all(timeout == 3 and require_reachable is True for _, timeout, require_reachable in calls)


def test_benchmark_fails_clearly_when_an_input_export_is_missing(tmp_path):
    with pytest.raises(SystemExit) as error:
        BENCHMARK.main([
            "--input-dir", str(tmp_path / "missing"),
            "--output-dir", str(tmp_path / "output"),
        ])
    assert error.value.code == 2


@pytest.mark.parametrize(
    ("filename", "drop_columns", "platform", "missing_group"),
    [
        ("engine_results_57.csv", ("title",), "Engine", "title"),
        ("consensus_50_enriched.csv", ("Paper",), "Consensus", "title"),
        ("scopus_133_screened.csv", ("Title",), "Scopus", "title"),
        (
            "engine_results_57.csv",
            ("doi", "url", "arxiv_id", "pmid", "pmcid", "openalex_id", "semantic_scholar_id"),
            "Engine",
            "identifier",
        ),
        (
            "consensus_50_enriched.csv",
            (
                "DOI", "doi", "Consensus URL", "URL", "url", "arxiv_id",
                "PMID", "pmid", "PMCID", "pmcid", "OpenAlex ID", "openalex_id",
            ),
            "Consensus",
            "identifier",
        ),
        ("scopus_133_screened.csv", ("DOI", "doi", "Link", "URL", "url"), "Scopus", "identifier"),
    ],
)
def test_benchmark_rejects_missing_title_or_identifier_column_group(
    tmp_path, filename, drop_columns, platform, missing_group
):
    input_dir = tmp_path / "fixtures"
    _fixture_exports(input_dir)
    export_path = input_dir / filename
    frame = pd.read_csv(export_path, dtype="string")
    frame = frame.drop(columns=[column for column in drop_columns if column in frame.columns])
    frame.to_csv(export_path, index=False)

    with pytest.raises(ValueError, match=rf"{platform} export.*{missing_group} column"):
        BENCHMARK.records(input_dir)


def test_benchmark_cli_reports_schema_drift_without_writing_outputs(tmp_path, capsys):
    input_dir = tmp_path / "fixtures"
    output_dir = tmp_path / "generated"
    _fixture_exports(input_dir)
    export_path = input_dir / "engine_results_57.csv"
    missing_identifier_columns = [
        "doi", "url", "arxiv_id", "pmid", "pmcid",
        "openalex_id", "semantic_scholar_id",
    ]
    frame = pd.read_csv(export_path, dtype="string").drop(columns=missing_identifier_columns)
    frame.to_csv(export_path, index=False)

    with pytest.raises(SystemExit) as error:
        BENCHMARK.main([
            "--input-dir", str(input_dir),
            "--output-dir", str(output_dir),
        ])

    assert error.value.code == 2
    assert "Engine export engine_results_57.csv" in capsys.readouterr().err
    assert not output_dir.exists()

def test_benchmark_csv_exports_are_byte_reproducible_across_runs(tmp_path, monkeypatch):
    input_dir = tmp_path / "fixtures"
    first_output = tmp_path / "first-output"
    second_output = tmp_path / "second-output"
    _fixture_exports(input_dir)
    original_inputs = {path.name: path.read_bytes() for path in input_dir.iterdir()}

    def reject_live_call(*args, **kwargs):
        pytest.fail("Reproducible offline exports must never call audit_record")

    monkeypatch.setattr(BENCHMARK, "audit_record", reject_live_call)

    for output_dir in (first_output, second_output):
        assert BENCHMARK.main([
            "--input-dir", str(input_dir),
            "--output-dir", str(output_dir),
        ]) == 0

    artifact_names = (
        "three_way_integrity_audit.csv",
        "three_way_integrity_summary.csv",
    )
    for name in artifact_names:
        first_bytes = (first_output / name).read_bytes()
        second_bytes = (second_output / name).read_bytes()
        assert first_bytes == second_bytes
        assert first_bytes.endswith(b"\\n")
        assert b"\\r" not in first_bytes

    assert {path.name: path.read_bytes() for path in input_dir.iterdir()} == original_inputs
\n