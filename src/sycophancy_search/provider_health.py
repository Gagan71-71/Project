"""Provider health report built from search diagnostics and transport request events.

Input is what the transport already records: ``search_all(...,
return_diagnostics=True)`` diagnostics (each carries its ``requests`` events) and,
optionally, raw ``providers._REQUEST_EVENTS``. Output is a JSON-serialisable
report per provider: status, last error class, request/retry counts, cache
hits/misses, p50/p95 latency and error rates. Every string is redacted, and the
values of credential environment variables are scrubbed wherever they appear.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import math
import os
from typing import Any, Iterable, Mapping

from .providers import PROVIDER_HOSTS, STATUS_GROUPS, SUCCESS_STATUSES, _redact_text, _redact_url

HEALTH_SCHEMA_VERSION = "provider-health/1"
# Environment variables whose values must never appear in a report.
SECRET_ENV_VARS = ("SEMANTIC_SCHOLAR_API_KEY", "OPENALEX_API_KEY", "OPENALEX_MAILTO", "CROSSREF_MAILTO",
                   "SYCO_PUBLIC_EGRESS_PROXY", "PATENTSVIEW_API_KEY", "COURTLISTENER_API_TOKEN",
                   "NCBI_API_KEY", "NCBI_EMAIL", "USPTO_ODP_API_KEY")
_HOST_PROVIDER = {host: name for name, host in PROVIDER_HOSTS.items()}


def percentile(values: Iterable[float], q: float) -> float | None:
    """Linear-interpolated percentile (``q`` in 0..100); None for no finite values."""
    data = sorted(float(v) for v in values if isinstance(v, (int, float)) and math.isfinite(v))
    if not data:
        return None
    rank = (len(data) - 1) * min(100.0, max(0.0, q)) / 100.0
    low, high = math.floor(rank), math.ceil(rank)
    value = data[low] + (data[high] - data[low]) * (rank - low)
    return round(value, 1)


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def redact(value: Any) -> Any:
    """Return a copy with query secrets and configured credential values removed."""
    secrets = [os.environ[name] for name in SECRET_ENV_VARS if len(os.environ.get(name, "")) >= 4]

    def scrub(item: Any) -> Any:
        if isinstance(item, str):
            text = _redact_text(_redact_url(item) if item.startswith("https://") else item)
            for secret in secrets:
                text = text.replace(secret, "[REDACTED]")
            return text
        if isinstance(item, Mapping):
            return {str(k): scrub(v) for k, v in item.items()}
        if isinstance(item, (list, tuple)):
            return [scrub(v) for v in item]
        if isinstance(item, float) and not math.isfinite(item):
            return None
        return item

    return scrub(value)


def summarize_events(events: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Aggregate transport request events (one per provider request)."""
    events = [e for e in events if isinstance(e, Mapping)]
    network = [e for e in events if not e.get("cache_hit") and int(e.get("attempts") or 0) > 0]
    cache_hits = sum(bool(e.get("cache_hit")) for e in events)
    cache_misses = sum(bool(e.get("cache_enabled", True)) and not e.get("cache_hit") for e in events)
    failed = [e for e in events if e.get("error")]
    error_classes = Counter(str(e.get("error_class") or "unclassified") for e in failed)
    retry_reasons = Counter(r for e in events for r in (e.get("retry_reasons") or []))
    network_latency = [e.get("elapsed_ms") for e in network]
    return {
        "request_count": len(events),
        "network_requests": len(network),
        "attempts": sum(int(e.get("attempts") or 0) for e in network),
        "retries": sum(int(e.get("retries") or max(0, int(e.get("attempts") or 0) - 1)) for e in network),
        "retry_reasons": dict(sorted(retry_reasons.items())),
        "backoff_s": round(sum(float(e.get("backoff_s") or 0.0) for e in events), 3),
        "cache_hits": cache_hits,
        "cache_misses": cache_misses,
        "cache_hit_rate": _rate(cache_hits, cache_hits + cache_misses),
        "latency_ms": {"p50": percentile(network_latency, 50), "p95": percentile(network_latency, 95),
                       "max": percentile(network_latency, 100), "samples": len([v for v in network_latency
                                                                                if isinstance(v, (int, float))])},
        "request_errors": len(failed),
        "request_error_rate": _rate(len(failed), len(events)),
        "error_classes": dict(sorted(error_classes.items())),
        "http_statuses": dict(sorted(Counter(str(e["http_status"]) for e in events
                                             if e.get("http_status") is not None).items())),
        "last_error_class": str(failed[-1].get("error_class") or "unclassified") if failed else "",
    }


def _provider_entry(name: str, rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    statuses = [str(r.get("status") or "error") for r in rows]
    latest = statuses[-1] if statuses else "not_run"
    failures = [r for r in rows if str(r.get("status")) not in SUCCESS_STATUSES]
    events = [e for r in rows for e in (r.get("requests") or [])]
    entry = {
        "provider": name,
        "status": latest,
        "status_group": STATUS_GROUPS.get(latest, "not_run" if latest == "not_run" else "error"),
        "available": any(s in SUCCESS_STATUSES for s in statuses),
        "searches": len(rows),
        "status_counts": dict(sorted(Counter(statuses).items())),
        "records_returned": sum(int(r.get("records_returned") or 0) for r in rows),
        "search_error_rate": _rate(len(failures), len(rows)),
        "search_latency_ms": {"p50": percentile([r.get("elapsed_ms") for r in rows], 50),
                              "p95": percentile([r.get("elapsed_ms") for r in rows], 95)},
        "last_error_class": str(failures[-1].get("error_class") or "unclassified") if failures else "",
        "last_error": str(failures[-1].get("error") or "") if failures else "",
    }
    entry.update({"transport": summarize_events(events)})
    return entry


def _overall(entries: list[Mapping[str, Any]]) -> str:
    if not entries:
        return "no_data"
    healthy = [e for e in entries if e["status"] in SUCCESS_STATUSES]
    if len(healthy) == len(entries):
        return "healthy"
    return "degraded" if healthy else "unavailable"


def build_provider_health(diagnostics: Iterable[Mapping[str, Any]] = (),
                          events: Iterable[Mapping[str, Any]] | None = None,
                          *, generated_at: str | None = None) -> dict[str, Any]:
    """Build the health report. ``events`` adds a per-host view of raw transport events."""
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for row in diagnostics or ():
        if isinstance(row, Mapping):
            grouped.setdefault(str(row.get("provider") or "unknown"), []).append(row)
    entries = [_provider_entry(name, rows) for name, rows in grouped.items()]
    report: dict[str, Any] = {
        "schema": HEALTH_SCHEMA_VERSION,
        "generated_at": generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "overall_status": _overall(entries),
        "providers": entries,
        "totals": summarize_events(e for rows in grouped.values() for r in rows for e in (r.get("requests") or [])),
        "status_vocabulary": dict(STATUS_GROUPS),
    }
    if events is not None:
        by_host: dict[str, list[Mapping[str, Any]]] = {}
        for event in events:
            if isinstance(event, Mapping):
                by_host.setdefault(str(event.get("host") or "unknown"), []).append(event)
        report["transport_hosts"] = [
            dict(host=host, provider=_HOST_PROVIDER.get(host, ""), **summarize_events(rows))
            for host, rows in sorted(by_host.items())]
    return redact(report)


def diagnostics_from_document(document: Any) -> list[dict[str, Any]]:
    """Pull provider diagnostics out of a list, an engine result or a scenario-runner report."""
    if isinstance(document, list):
        return [d for d in document if isinstance(d, dict)]
    if not isinstance(document, dict):
        return []
    if isinstance(document.get("machine_diagnostics"), dict):
        document = document["machine_diagnostics"]
    for key in ("provider_diagnostics", "diagnostics"):
        if isinstance(document.get(key), list):
            return [d for d in document[key] if isinstance(d, dict)]
    cells = document.get("cells")
    if isinstance(cells, list):
        return [c["diagnostics"] for c in cells if isinstance(c, dict) and isinstance(c.get("diagnostics"), dict)]
    return []


def provider_health_cli(input_path: str | None, query: str | None, per_provider: int = 5,
                        output: str | None = None) -> int:
    """``sycophancy-search provider-health``: print (and optionally write) a health report.

    With ``--input`` the report is built from saved diagnostics (no network). With
    ``--query`` a live ``search_all`` probe runs through the secure transport; when
    egress is not configured every provider is reported as blocked, not empty.
    """
    import json
    from pathlib import Path

    if bool(input_path) == bool(query):
        print(json.dumps({"error": "Give exactly one of --input or --query."}))
        return 2
    if input_path:
        document = json.loads(Path(input_path).read_text(encoding="utf-8"))
        report = build_provider_health(diagnostics_from_document(document))
    else:
        from .providers import search_all
        _, _, diagnostics = search_all(query, per_provider=per_provider, return_diagnostics=True)
        report = build_provider_health(diagnostics)
    text = json.dumps(report, indent=2, sort_keys=True)
    if output:
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        Path(output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


def render_health_markdown(report: Mapping[str, Any], *, title: str = "Provider operational report") -> str:
    """Short markdown table of the operational metrics in a health report."""
    def fmt(value: Any) -> str:
        if value is None:
            return "n/a"
        if isinstance(value, float):
            return f"{value:.4g}"
        return str(value)

    lines = [f"# {title}", "", f"Generated: {report.get('generated_at', '')}  ",
             f"Overall status: **{report.get('overall_status', 'no_data')}**", "",
             "| Provider | Status | Searches | Requests | Retries | Cache hit rate | p50 ms | p95 ms | "
             "Search error rate | Request error rate | Last error class |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for entry in report.get("providers") or []:
        t = entry.get("transport") or {}
        lat = t.get("latency_ms") or {}
        lines.append("| " + " | ".join(fmt(v) for v in (
            entry.get("provider"), f"{entry.get('status')} ({entry.get('status_group')})", entry.get("searches"),
            t.get("request_count"), t.get("retries"), t.get("cache_hit_rate"), lat.get("p50"), lat.get("p95"),
            entry.get("search_error_rate"), t.get("request_error_rate"), entry.get("last_error_class") or "-")) + " |")
    totals = report.get("totals") or {}
    lat = totals.get("latency_ms") or {}
    lines += ["", f"Totals: {fmt(totals.get('request_count'))} requests, {fmt(totals.get('retries'))} retries, "
              f"cache hit rate {fmt(totals.get('cache_hit_rate'))}, p50 {fmt(lat.get('p50'))} ms, "
              f"p95 {fmt(lat.get('p95'))} ms, request error rate {fmt(totals.get('request_error_rate'))}.", "",
              "Latency covers network requests only (cache hits excluded). These are machine diagnostics; "
              "they say nothing about result relevance.", ""]
    return "\n".join(lines)
