#!/usr/bin/env python3
"""Operational report (p50/p95 latency, error rates, cache hit rate, retries) as JSON + markdown.

Reads provider diagnostics from a saved document — a scenario-runner report, an
engine run result (``provider_diagnostics``) or a bare list — and never touches
the network.

  python scripts/ops/ops_report.py --input outputs/provider_scenarios/provider_scenarios_offline.json
  python scripts/ops/ops_report.py --input outputs/run/result.json --out-dir outputs/ops
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from sycophancy_search.provider_health import (  # noqa: E402
    build_provider_health, diagnostics_from_document, render_health_markdown,
)


def build_ops_report(document: object) -> dict:
    """Health report plus where the diagnostics came from (synthetic replay vs live)."""
    diagnostics = diagnostics_from_document(document)
    report = build_provider_health(diagnostics)
    origin = document.get("data_origin", "unspecified") if isinstance(document, dict) else "unspecified"
    report["source"] = {"data_origin": origin, "diagnostic_rows": len(diagnostics)}
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "outputs/ops")
    args = parser.parse_args(argv)
    document = json.loads(args.input.read_text(encoding="utf-8"))
    report = build_ops_report(document)
    if not report["source"]["diagnostic_rows"]:
        print(json.dumps({"error": "No provider diagnostics found in the input."}))
        return 1
    args.out_dir.mkdir(parents=True, exist_ok=True)
    json_path, md_path = args.out_dir / "ops_report.json", args.out_dir / "ops_report.md"
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    origin = report["source"]["data_origin"]
    title = ("Provider operational report (OFFLINE SYNTHETIC REPLAY)" if origin == "synthetic_offline_fixture"
             else "Provider operational report")
    md_path.write_text(render_health_markdown(report, title=title), encoding="utf-8")
    print(json.dumps({"overall_status": report["overall_status"], "json": str(json_path),
                      "markdown": str(md_path)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
