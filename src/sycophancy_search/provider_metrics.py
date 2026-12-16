"""Offline provider metrics from recorded run results (roadmap RS-07 / RS-10).

Input is a scenario-runner report (``benchmark/provider_scenario_runner.py``,
schema ``provider-scenario-report/1``): its cells carry the status, latency and
the rank-ordered identity of every record (``ranked_records``). Nothing here
touches the network, and nothing is inferred about relevance.

Per provider: coverage, records, unique identities / DOIs / PMIDs, identifiers
found by no other provider, duplicate rate, DOI/PMID coverage, top-10 overlap
with the other providers, search latency, error rate, empty and abstention
rates and the status counts. Human-judged metrics (nDCG, precision, recall)
need two-reviewer relevance labels and are always reported as ``NOT_RUN``.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from itertools import combinations
from pathlib import Path
from typing import Any, Iterable, Mapping

from .provider_health import percentile, redact
from .providers import SUCCESS_STATUSES

SCHEMA = "provider-metrics/1"
NOT_RUN = "NOT_RUN"
HUMAN_REASON = ("DEFERRED: nDCG, precision and recall need two-reviewer 0/1/2 relevance labels with "
                "adjudication (docs/RESEARCH_ACCEPTANCE_BENCHMARK_25.md). No labels exist for these pools, and "
                "none are derived from machine signals.")
HUMAN_METRICS = ("ndcg@5", "ndcg@10", "precision@10", "recall@10")
TOP_K = 10


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def cells_from_document(document: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Cells and source description from a runner report (or a bare list of cells)."""
    if isinstance(document, list):
        return [c for c in document if isinstance(c, dict)], {"data_origin": "unknown", "mode": "unknown"}
    if not isinstance(document, dict):
        raise ValueError("Metrics input must be a scenario-runner report or a list of cells.")
    cells = (document.get("machine_diagnostics") or {}).get("cells")
    if not isinstance(cells, list):
        raise ValueError("Metrics input has no machine_diagnostics.cells (is it a scenario-runner report?).")
    manifest = document.get("manifest") or {}
    return ([c for c in cells if isinstance(c, dict)],
            {"data_origin": document.get("data_origin", "unknown"), "mode": document.get("mode", "unknown"),
             "run_id": manifest.get("run_id"), "commit": manifest.get("commit"),
             "schema": document.get("schema")})


def _ranked(cell: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [r for r in cell.get("ranked_records") or [] if isinstance(r, Mapping)]


def _top_ids(cell: Mapping[str, Any], k: int = TOP_K) -> set[str]:
    return {str(r.get("identity")) for r in _ranked(cell)[:k] if r.get("identity")}


def compute_provider_metrics(cells: Iterable[Mapping[str, Any]], *, pass_no: int | None = 1,
                             source: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Compute the metrics over one pass (default the first; ``None`` = every pass)."""
    cells = [c for c in cells if pass_no is None or c.get("pass", 1) == pass_no]
    has_identities = all("ranked_records" in c for c in cells) if cells else False
    providers = list(dict.fromkeys(str(c.get("provider")) for c in cells))
    by_provider = {p: [c for c in cells if str(c.get("provider")) == p] for p in providers}

    # Identifier sets per provider, for "found by no other provider".
    doi_sets = {p: {r["doi"] for c in rows for r in _ranked(c) if r.get("doi")} for p, rows in by_provider.items()}
    pmid_sets = {p: {r["pmid"] for c in rows for r in _ranked(c) if r.get("pmid")} for p, rows in by_provider.items()}

    # Top-10 overlap per provider pair, over queries where both returned records.
    keyed = {(str(c.get("provider")), str(c.get("scenario")), c.get("pass", 1)): c for c in cells}
    pairs = []
    for a, b in combinations(providers, 2):
        values, shared = [], []
        for (prov, scenario, pass_), cell in keyed.items():
            if prov != a:
                continue
            other = keyed.get((b, scenario, pass_))
            if other is None:
                continue
            top_a, top_b = _top_ids(cell), _top_ids(other)
            if not top_a or not top_b:
                continue
            values.append(len(top_a & top_b) / len(top_a | top_b))
            shared.append(len(top_a & top_b))
        pairs.append({"providers": [a, b], "queries_compared": len(values),
                      "mean_jaccard_top10": round(sum(values) / len(values), 4) if values else None,
                      "mean_shared_top10": round(sum(shared) / len(shared), 4) if shared else None})

    entries = []
    for name, rows in by_provider.items():
        statuses = Counter(str(c.get("status") or "error") for c in rows)
        answered = [c for c in rows if c.get("status") in SUCCESS_STATUSES]
        failed = [c for c in rows if c.get("status") not in SUCCESS_STATUSES]
        records = [r for c in rows for r in _ranked(c)]
        record_count = sum(int(c.get("records") or 0) for c in rows)
        identities = [r.get("identity") for r in records if r.get("identity")]
        duplicates = sum(int(c.get("duplicates") or 0) for c in rows)
        others_doi = set().union(*(s for p, s in doi_sets.items() if p != name)) if len(doi_sets) > 1 else set()
        others_pmid = set().union(*(s for p, s in pmid_sets.items() if p != name)) if len(pmid_sets) > 1 else set()
        latencies = [(c.get("latency_ms") or {}).get("search") for c in rows]
        overlaps = [p["mean_jaccard_top10"] for p in pairs if name in p["providers"] and
                    p["mean_jaccard_top10"] is not None]
        entries.append({
            "provider": name,
            "cells": len(rows),
            "status_counts": dict(sorted(statuses.items())),
            "coverage": _rate(sum(int(c.get("records") or 0) > 0 for c in rows), len(rows)),
            "records": record_count,
            "unique_identities": len(set(identities)) if has_identities else None,
            "unique_dois": len(doi_sets[name]) if has_identities else None,
            "unique_pmids": len(pmid_sets[name]) if has_identities else None,
            "dois_found_by_no_other_provider": len(doi_sets[name] - others_doi) if has_identities else None,
            "pmids_found_by_no_other_provider": len(pmid_sets[name] - others_pmid) if has_identities else None,
            "duplicate_rate": _rate(duplicates, record_count),
            "doi_coverage": _rate(sum(bool(r.get("doi")) for r in records), len(records)) if has_identities else None,
            "pmid_coverage": _rate(sum(bool(r.get("pmid")) for r in records), len(records)) if has_identities else None,
            "mean_top10_jaccard_with_other_providers": round(sum(overlaps) / len(overlaps), 4) if overlaps else None,
            "latency_ms": {"p50": percentile(latencies, 50), "p95": percentile(latencies, 95),
                           "max": percentile(latencies, 100)},
            "error_rate": _rate(len(failed), len(rows)),
            "error_classes": dict(sorted(Counter(str(c.get("error_class") or "unclassified") for c in failed).items())),
            "empty_rate": _rate(statuses.get("zero_results", 0), len(rows)),
            "abstention_rate": _rate(statuses.get("zero_results", 0), len(answered)),
        })
    pooled_ids = [r.get("identity") for c in cells for r in _ranked(c) if r.get("identity")]
    report = {
        "schema": SCHEMA,
        "source": dict(source or {}),
        "pass": pass_no if pass_no is not None else "all",
        "notice": ("Machine diagnostics from recorded results. Coverage is the share of provider x query cells "
                   "that returned at least one record; abstention is the share of answered cells the provider "
                   "answered with no records; error rate counts blocked, refused, rate-limited, unavailable, "
                   "timed-out and malformed cells. None of these numbers measures relevance."),
        "definitions": {
            "coverage": "cells with >= 1 record / cells",
            "duplicate_rate": "within-provider duplicate records (exact identifier) / records",
            "top10_overlap": "Jaccard of the two providers' top-10 identity sets, averaged over shared queries",
            "error_rate": "cells with a non-success status / cells",
            "empty_rate": "zero_results cells / cells",
            "abstention_rate": "zero_results cells / answered (success or zero_results) cells",
            "latency_ms": "search latency per cell (includes back-off and pacing)",
        },
        "providers": entries,
        "top10_overlap": pairs,
        "pooled": {"cells": len(cells), "records": sum(int(c.get("records") or 0) for c in cells),
                   "unique_identities": len(set(pooled_ids)) if has_identities else None,
                   "cross_provider_duplicate_rate": (_rate(len(pooled_ids) - len(set(pooled_ids)), len(pooled_ids))
                                                     if has_identities else None)},
        "identity_data": "present" if has_identities else "absent: cells carry no ranked_records (older report)",
        "human_evaluation": {"status": NOT_RUN, "reason": HUMAN_REASON,
                             "metrics": {m: NOT_RUN for m in HUMAN_METRICS}},
    }
    return redact(report)


def render_metrics_markdown(report: Mapping[str, Any]) -> str:
    def fmt(value: Any) -> str:
        if value is None:
            return "n/a"
        return f"{value:.4g}" if isinstance(value, float) else str(value)

    source = report.get("source") or {}
    lines = [f"# Provider metrics ({source.get('data_origin', 'unknown')})", "",
             report.get("notice", ""), "",
             "| Provider | Cells | Coverage | Records | Unique DOIs | Unique PMIDs | DOIs only here | Dup. rate | "
             "Top-10 Jaccard | p50 ms | p95 ms | Error rate | Abstention |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for e in report.get("providers") or []:
        lat = e.get("latency_ms") or {}
        lines.append("| " + " | ".join(fmt(v) for v in (
            e["provider"], e["cells"], e["coverage"], e["records"], e["unique_dois"], e["unique_pmids"],
            e["dois_found_by_no_other_provider"], e["duplicate_rate"], e["mean_top10_jaccard_with_other_providers"],
            lat.get("p50"), lat.get("p95"), e["error_rate"], e["abstention_rate"])) + " |")
    human = report.get("human_evaluation") or {}
    lines += ["", f"Human-judged metrics (nDCG, precision, recall): **{human.get('status', NOT_RUN)}** — "
              f"{human.get('reason', '')}", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline provider metrics from a scenario-runner report.")
    parser.add_argument("--input", type=Path, required=True, help="Scenario-runner report JSON")
    parser.add_argument("--out", type=Path, default=None, help="Write the metrics JSON here")
    parser.add_argument("--markdown", type=Path, default=None, help="Write a markdown table here")
    parser.add_argument("--all-passes", action="store_true", help="Use every pass instead of the first")
    args = parser.parse_args(argv)
    try:
        cells, source = cells_from_document(json.loads(args.input.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    report = compute_provider_metrics(cells, pass_no=None if args.all_passes else 1, source=source)
    text = json.dumps(report, indent=2, sort_keys=True)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(render_metrics_markdown(report), encoding="utf-8")
    print(text if not args.out else json.dumps({"metrics": str(args.out), "providers": len(report["providers"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
