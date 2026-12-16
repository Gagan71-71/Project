#!/usr/bin/env python3
"""Scholarly provider live acceptance: one command, one execution record per provider per frozen query.

Runs every scholarly provider (OpenAlex, Crossref, Semantic Scholar, arXiv,
Europe PMC, PubMed) against the five frozen pilot queries through the
application path (``providers.search_all`` -> secure transport), via the
scenario runner. Writes to ``--out-dir``:

  execution_records.jsonl     one line per provider x query (request id, provider,
                              query, elapsed, status, sanitised error, ...)
  provider_scenarios_<mode>.json / _ops.md   the full scenario report
  provider_metrics.json / .md coverage, unique DOI/PMID, duplicates, top-10
                              overlap, latency, errors, abstention (human metrics NOT_RUN)
  acceptance_summary.json / .md  the verdict and what blocks it

Verdicts (exit code):
  PASS (0)              live run; every provider answered every query and each
                        returned records for at least one query
  FAIL (1)              live run; a provider timed out, was unavailable, rate
                        limited, refused or answered malformed data, or never
                        returned a record
  BLOCKED_EXTERNAL (3)  live run could not reach providers: the egress proxy is
                        not configured, the proxy does not allow a host, DNS
                        validation failed, or a key is missing / rejected
  OFFLINE_REPLAY_ONLY (0)  --offline replay of synthetic fixtures; never a PASS

No secret value is printed or written: credentials are reported as "set" or
"not set", and every output passes the provider-health redactor.

  python scripts/providers/scholarly_live_acceptance.py --live --out-dir outputs/scholarly_acceptance
  python scripts/providers/scholarly_live_acceptance.py --offline --out-dir /tmp/acceptance
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from sycophancy_search.provider_health import redact  # noqa: E402
from sycophancy_search.provider_metrics import compute_provider_metrics, render_metrics_markdown  # noqa: E402

SUMMARY_SCHEMA = "scholarly-provider-acceptance/1"
EXIT_CODES = {"PASS": 0, "FAIL": 1, "BLOCKED_EXTERNAL": 3, "OFFLINE_REPLAY_ONLY": 0}
BLOCKING_GROUPS = {"egress_blocked", "credentials_missing", "credentials_invalid"}
# Environment the live run can use. Only presence is ever reported.
OPTIONAL_ENV = ("SEMANTIC_SCHOLAR_API_KEY", "OPENALEX_API_KEY", "OPENALEX_MAILTO", "CROSSREF_MAILTO",
                "NCBI_API_KEY", "NCBI_EMAIL")


def _load_runner():
    spec = importlib.util.spec_from_file_location("provider_scenario_runner",
                                                  ROOT / "benchmark/provider_scenario_runner.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _needs(cell: dict[str, Any]) -> str:
    status = cell.get("status")
    provider = cell.get("provider")
    if status == "blocked_egress_not_configured":
        return "Set SYCO_PUBLIC_EGRESS_PROXY (repository secret) to the Squid proxy on the egress host."
    if status == "blocked_egress_host_not_allowed":
        return f"Add the {provider} API host to the Squid allowlist on the egress host."
    if status == "blocked_egress_dns_failed":
        return f"The {provider} API host failed public-DNS validation from the runner; check DNS on the egress path."
    if status == "blocked_missing_credential":
        return f"Configure the API key {provider} requires."
    if status == "blocked_invalid_credential":
        return f"{provider} rejected the configured API key; replace the key."
    return ""


def verdict(report: dict[str, Any]) -> dict[str, Any]:
    """PASS / FAIL / BLOCKED_EXTERNAL / OFFLINE_REPLAY_ONLY with the reasons."""
    cells = report["machine_diagnostics"]["cells"]
    if report.get("mode") != "live":
        return {"verdict": "OFFLINE_REPLAY_ONLY",
                "reasons": ["Synthetic fixtures replayed offline; this is not provider acceptance evidence."],
                "needs": []}
    blocked = [c for c in cells if c.get("status_group") in BLOCKING_GROUPS]
    if blocked:
        needs = list(dict.fromkeys(n for n in (_needs(c) for c in blocked) if n))
        return {"verdict": "BLOCKED_EXTERNAL",
                "reasons": sorted({f"{c['provider']}: {c['status']}" for c in blocked}), "needs": needs}
    failed = [c for c in cells if c.get("status") not in {"success", "zero_results"}]
    silent = [p for p in dict.fromkeys(c["provider"] for c in cells)
              if not any(c["provider"] == p and c.get("records", 0) > 0 for c in cells)]
    if failed or silent:
        reasons = sorted({f"{c['provider']} x {c['scenario']}: {c['status']} ({c.get('error_class') or '-'})"
                          for c in failed})
        reasons += [f"{p}: no records for any frozen query" for p in silent]
        return {"verdict": "FAIL", "reasons": reasons, "needs": []}
    return {"verdict": "PASS", "reasons": ["Every provider answered every frozen query through the secure transport."],
            "needs": []}


def _summary_markdown(summary: dict[str, Any]) -> str:
    lines = [f"# Scholarly provider acceptance: {summary['verdict']}", "",
             f"Mode: {summary['mode']} ({summary['data_origin']}); run {summary['run_id']}; commit {summary['commit']}",
             f"Execution records: {summary['execution_records']} "
             f"({summary['providers_count']} providers x {summary['scenarios_count']} frozen queries x "
             f"{summary['passes']} pass(es))", ""]
    lines += ["## Reasons", ""] + [f"- {r}" for r in summary["reasons"]] + [""]
    if summary["needs"]:
        lines += ["## Needed before this can pass", ""] + [f"- {n}" for n in summary["needs"]] + [""]
    lines += ["## Status per provider", "", "| Provider | Statuses |", "|---|---|"]
    for provider, counts in summary["status_counts"].items():
        lines.append(f"| {provider} | " + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) + " |")
    lines += ["", "Credentials (presence only): " + ", ".join(f"{k} {v}" for k, v in summary["environment"].items()),
              "", "Human relevance metrics: NOT_RUN (DEFERRED: needs two-reviewer labels).", ""]
    return "\n".join(lines)


def run_acceptance(mode: str, out_dir: Path, *, per_provider: int = 20, passes: int = 1,
                   provider_names: list[str] | None = None, cache_path: str | None = None) -> dict[str, Any]:
    runner = _load_runner()
    report = runner.run(mode, per_provider=per_provider, passes=passes, provider_names=provider_names,
                        cache_path=cache_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = runner.write_outputs(report, out_dir)
    paths["execution_records"] = runner.write_execution_records(report, out_dir / "execution_records.jsonl")
    cells = report["machine_diagnostics"]["cells"]
    metrics = compute_provider_metrics(cells, pass_no=1, source={
        "data_origin": report["data_origin"], "mode": report["mode"],
        "run_id": report["manifest"].get("run_id"), "commit": report["manifest"].get("commit")})
    (out_dir / "provider_metrics.json").write_text(json.dumps(metrics, indent=2, sort_keys=True) + "\n",
                                                   encoding="utf-8")
    (out_dir / "provider_metrics.md").write_text(render_metrics_markdown(metrics), encoding="utf-8")
    decided = verdict(report)
    status_counts: dict[str, dict[str, int]] = {}
    for cell in cells:
        counts = status_counts.setdefault(cell["provider"], {})
        counts[cell["status"]] = counts.get(cell["status"], 0) + 1
    summary = redact({
        "schema": SUMMARY_SCHEMA, **decided, "mode": report["mode"], "data_origin": report["data_origin"],
        "run_id": report["manifest"].get("run_id"), "commit": report["manifest"].get("commit"),
        "providers": report["manifest"]["providers"], "providers_count": len(report["manifest"]["providers"]),
        "scenarios_count": len(report["manifest"]["scenarios"]), "passes": report["manifest"]["passes"],
        "execution_records": len(cells), "status_counts": status_counts,
        "egress_proxy_configured": bool(os.getenv("SYCO_PUBLIC_EGRESS_PROXY")),
        "environment": {name: ("set" if os.getenv(name) else "not set") for name in OPTIONAL_ENV},
        "outputs": {k: Path(v).name for k, v in paths.items()} | {"metrics": "provider_metrics.json"},
        "human_evaluation": metrics["human_evaluation"],
    })
    (out_dir / "acceptance_summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n",
                                                     encoding="utf-8")
    markdown = _summary_markdown(summary)
    (out_dir / "acceptance_summary.md").write_text(markdown, encoding="utf-8")
    step_summary = os.getenv("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as handle:
            handle.write(markdown + "\n")
    return summary


def main(argv: list[str] | None = None) -> int:
    runner = _load_runner()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", dest="mode", action="store_const", const="live")
    mode.add_argument("--offline", dest="mode", action="store_const", const="offline")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "outputs/scholarly_acceptance")
    parser.add_argument("--per-provider", type=int, default=20)
    parser.add_argument("--passes", type=int, default=1)
    parser.add_argument("--providers", nargs="+", default=None, choices=runner.PROVIDER_NAMES)
    parser.add_argument("--cache-path", default=None)
    args = parser.parse_args(argv)
    if not 1 <= args.per_provider <= 100 or not 1 <= args.passes <= 3:
        parser.error("--per-provider must be 1-100 and --passes 1-3")
    summary = run_acceptance(args.mode, args.out_dir, per_provider=args.per_provider, passes=args.passes,
                             provider_names=args.providers, cache_path=args.cache_path)
    print(json.dumps({"verdict": summary["verdict"], "execution_records": summary["execution_records"],
                      "out_dir": str(args.out_dir), "needs": summary["needs"]}, indent=2))
    return EXIT_CODES[summary["verdict"]]


if __name__ == "__main__":
    raise SystemExit(main())
