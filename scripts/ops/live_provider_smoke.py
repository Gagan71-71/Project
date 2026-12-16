#!/usr/bin/env python3
"""Live scholarly-provider smoke check through the configured secure egress proxy.

Runs the application's real provider transport (no mocks) for a fixed query and
reports, per provider: whether a live request reached it, HTTP status, record
count, DOI/PMID coverage, abstract coverage and provenance fields.

Safety:
* Loads the repository ``.env`` the same way the CLI does; shell values win.
* Never prints the proxy value or any credential. Proxy status is reported as
  presence/validity only (see ``sycophancy_search.runtime_config``).
* Uses a fresh, empty provider cache, so a result cannot come from a cached
  response; ``cache_hits`` is reported and must be 0 for a live pass.
* Exits 2 without any network request when the proxy is missing or malformed.

Usage (from the repository root):
    python scripts/ops/live_provider_smoke.py --output live-provider-smoke.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from sycophancy_search.runtime_config import load_local_env, proxy_configuration_status  # noqa: E402

DEFAULT_QUERY = "hypertension AND stroke"
LIVE_PROVIDERS = ("Crossref", "Europe PMC")
PROVENANCE_FIELDS = ("source", "title", "url", "year", "venue", "authors")


def _has(row: dict, key: str) -> bool:
    value = row.get(key)
    return value not in (None, "", [], {})


def summarize_provider(name: str, rows: list[dict], diagnostic: dict) -> dict:
    statuses = list(diagnostic.get("http_statuses") or [])
    cache_hits = int(diagnostic.get("cache_hits") or 0)
    reached = bool(statuses) and cache_hits == 0
    n = len(rows)
    summary = {
        "provider": name,
        "reached_provider": reached,
        "http_statuses": statuses,
        "cache_hits": cache_hits,
        "status": diagnostic.get("status"),
        "error": diagnostic.get("error", ""),
        "records": n,
        "with_doi": sum(_has(r, "doi") for r in rows),
        "with_pmid": sum(_has(r, "pmid") for r in rows),
        "with_abstract": sum(_has(r, "abstract") for r in rows),
        "provenance_field_coverage": {f: sum(_has(r, f) for r in rows) for f in PROVENANCE_FIELDS},
        "source_label_consistent": all(r.get("source") == name for r in rows),
        "sample": [{k: r.get(k) for k in ("title", "doi", "pmid", "year", "source", "url")} for r in rows[:3]],
    }
    summary["live_pass"] = bool(reached and diagnostic.get("status") == "success" and n > 0
                                and summary["source_label_consistent"])
    return summary


def run(query: str, per_provider: int, *, search_all=None) -> dict:
    status = proxy_configuration_status()
    report = {"query": query, "per_provider": per_provider, "proxy": status, "providers": [],
              "pubmed": {"status": "NOT_IMPLEMENTED",
                         "detail": "providers.PROVIDERS has no PubMed (NCBI E-utilities) adapter. "
                                   "Europe PMC records carry PMIDs for MEDLINE-indexed papers, "
                                   "but that is not a PubMed integration."}}
    if not status["valid"]:
        report["result"] = "BLOCKED_PROXY_NOT_CONFIGURED"
        return report
    if search_all is None:
        from sycophancy_search.providers import search_all
    for name in LIVE_PROVIDERS:
        rows, _errors, diagnostics = search_all(query, per_provider=per_provider, providers=[name],
                                                return_diagnostics=True)
        report["providers"].append(summarize_provider(name, rows, diagnostics[0] if diagnostics else {}))
    report["result"] = "PASS" if all(p["live_pass"] for p in report["providers"]) else "FAIL"
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--query", default=DEFAULT_QUERY)
    ap.add_argument("--per-provider", type=int, default=25)
    ap.add_argument("--output", default="live-provider-smoke.json")
    args = ap.parse_args(argv)
    load_local_env()
    # A fresh cache file: CACHE_PATH is read when providers is imported, so set it first.
    cache_dir = tempfile.mkdtemp(prefix="live-provider-smoke-")
    os.environ["SYCO_SEARCH_CACHE"] = str(Path(cache_dir) / "http_cache.sqlite3")
    report = run(args.query, max(1, min(args.per_provider, 100)))
    Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"result": report["result"], "proxy_valid": report["proxy"]["valid"],
                      "proxy_hints": report["proxy"]["hints"],
                      "providers": [{k: p[k] for k in ("provider", "reached_provider", "http_statuses",
                                                         "records", "with_doi", "with_pmid", "with_abstract",
                                                         "error", "live_pass")} for p in report["providers"]],
                      "pubmed": report["pubmed"]["status"]}, indent=2))
    return {"PASS": 0, "BLOCKED_PROXY_NOT_CONFIGURED": 2}.get(report["result"], 1)


if __name__ == "__main__":
    raise SystemExit(main())
