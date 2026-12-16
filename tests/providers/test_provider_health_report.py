"""Provider health report: aggregation, percentiles, redaction, document extraction and CLI."""
from __future__ import annotations

import json

import pytest

from sycophancy_search import provider_health
from sycophancy_search.provider_health import (
    build_provider_health, diagnostics_from_document, percentile, provider_health_cli,
    render_health_markdown, summarize_events,
)


def _event(ms, *, hit=False, attempts=1, error="", error_class="", status=200, reasons=()):
    return {"host": "api.openalex.org", "url": "https://api.openalex.org/works?search=x",
            "cache_hit": hit, "cache_enabled": True, "http_status": None if hit else status,
            "attempts": 0 if hit else attempts, "retries": 0 if hit else attempts - 1,
            "retry_reasons": list(reasons), "backoff_s": float(len(reasons)), "elapsed_ms": ms,
            "error": error, "error_class": error_class}


def _diag(provider, status, events, records=0, error="", error_class=""):
    return {"provider": provider, "status": status, "records_returned": records, "elapsed_ms": 10.0,
            "error": error, "error_class": error_class, "requests": events}


def test_percentile_interpolates_and_ignores_non_numbers():
    assert percentile([10, 20, 30, 40], 50) == 25.0
    assert percentile([0, 100], 95) == 95.0 and percentile([7], 95) == 7.0
    assert percentile([None, float("nan")], 50) is None
    assert percentile([], 95) is None


def test_event_summary_counts_retries_cache_and_latency():
    summary = summarize_events([_event(100), _event(300, attempts=3, reasons=["http_429", "http_429"]),
                                _event(1, hit=True), _event(500, error="Timeout", error_class="timeout", status=None)])
    assert summary["request_count"] == 4 and summary["network_requests"] == 3
    assert summary["retries"] == 2 and summary["retry_reasons"] == {"http_429": 2}
    assert (summary["cache_hits"], summary["cache_misses"], summary["cache_hit_rate"]) == (1, 3, 0.25)
    assert summary["latency_ms"]["p50"] == 300.0 and summary["latency_ms"]["samples"] == 3
    assert summary["request_error_rate"] == 0.25 and summary["error_classes"] == {"timeout": 1}
    assert summary["last_error_class"] == "timeout"


def test_report_per_provider_status_and_overall_degraded():
    report = build_provider_health([
        _diag("OpenAlex", "success", [_event(120)], records=5),
        _diag("OpenAlex", "zero_results", [_event(80)]),
        _diag("Crossref", "provider_unavailable", [_event(900, attempts=4, error="HTTPError", error_class="http_5xx",
                                                          status=503)], error="HTTPError HTTP 503",
              error_class="http_5xx"),
    ], generated_at="2026-12-16T00:00:00Z")
    json.dumps(report)  # serialisable
    openalex, crossref = report["providers"]
    assert openalex["status"] == "zero_results" and openalex["available"] and openalex["search_error_rate"] == 0.0
    assert openalex["records_returned"] == 5 and openalex["transport"]["latency_ms"]["p95"] == 118.0
    assert crossref["status"] == "provider_unavailable" and crossref["status_group"] == "unavailable"
    assert crossref["last_error_class"] == "http_5xx" and crossref["search_error_rate"] == 1.0
    assert crossref["transport"]["retries"] == 3
    assert report["overall_status"] == "degraded"
    assert report["totals"]["request_count"] == 3


@pytest.mark.parametrize("statuses, overall", [([], "no_data"), (["success", "zero_results"], "healthy"),
                                               (["blocked_egress_not_configured", "rate_limited"], "unavailable")])
def test_overall_status(statuses, overall):
    diags = [_diag(f"P{i}", s, []) for i, s in enumerate(statuses)]
    assert build_provider_health(diags)["overall_status"] == overall


def test_report_redacts_query_secrets_and_configured_credentials(monkeypatch):
    monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", "s2-secret-value")
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://user-proxy.internal:3128")
    event = _event(10, error="boom", error_class="unexpected_error")
    event["url"] = "https://api.openalex.org/works?api_key=abc123&mailto=me@example.org"
    report = build_provider_health(
        [_diag("Semantic Scholar", "error", [event], error="failed with s2-secret-value via http://user-proxy.internal:3128")],
        events=[event])
    text = json.dumps(report)
    for secret in ("s2-secret-value", "user-proxy.internal", "abc123", "me@example.org"):
        assert secret not in text
    assert report["transport_hosts"][0]["provider"] == "OpenAlex"


def test_diagnostics_extraction_from_each_document_shape():
    diag = _diag("OpenAlex", "success", [])
    assert diagnostics_from_document([diag, "junk"]) == [diag]
    assert diagnostics_from_document({"provider_diagnostics": [diag]}) == [diag]
    assert diagnostics_from_document({"machine_diagnostics": {"cells": [{"diagnostics": diag}]}}) == [diag]
    assert diagnostics_from_document("nope") == []


def test_markdown_lists_each_provider_and_metrics():
    report = build_provider_health([_diag("arXiv", "zero_results", [_event(42)])])
    text = render_health_markdown(report, title="Ops")
    assert text.startswith("# Ops") and "| arXiv | zero_results (success_empty)" in text and "p95" in text


def test_cli_from_saved_input(tmp_path, capsys):
    path = tmp_path / "diag.json"
    path.write_text(json.dumps({"provider_diagnostics": [_diag("OpenAlex", "success", [_event(5)], records=2)]}))
    out = tmp_path / "health.json"
    assert provider_health_cli(str(path), None, output=str(out)) == 0
    assert json.loads(out.read_text())["providers"][0]["records_returned"] == 2


def test_cli_requires_exactly_one_source(capsys):
    assert provider_health_cli(None, None) == 2
    assert provider_health_cli("a.json", "query") == 2


def test_cli_live_probe_reports_blocked_egress_without_network(monkeypatch, capsys, no_network):
    from sycophancy_search import providers
    monkeypatch.delenv("SYCO_PUBLIC_EGRESS_PROXY", raising=False)
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)
    monkeypatch.setattr(providers, "_cache_get", lambda *a, **k: None)
    assert provider_health_cli(None, "vitamin D", per_provider=2) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["overall_status"] == "unavailable"
    assert {p["status"] for p in report["providers"]} == {"blocked_egress_not_configured"}


def test_cli_subcommand_is_registered(monkeypatch, tmp_path, capsys):
    from sycophancy_search import cli
    path = tmp_path / "d.json"
    path.write_text("[]")
    monkeypatch.setattr("sys.argv", ["sycophancy-search", "provider-health", "--input", str(path)])
    with pytest.raises(SystemExit) as exited:
        cli.main()
    assert exited.value.code == 0
    assert json.loads(capsys.readouterr().out)["overall_status"] == "no_data"


def test_secret_env_var_list_covers_transport_credentials():
    assert {"SEMANTIC_SCHOLAR_API_KEY", "OPENALEX_API_KEY", "SYCO_PUBLIC_EGRESS_PROXY"} <= set(
        provider_health.SECRET_ENV_VARS)
