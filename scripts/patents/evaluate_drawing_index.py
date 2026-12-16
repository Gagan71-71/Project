#!/usr/bin/env python3
"""Score a drawing index against a relevance label set (roadmap PT-06). Offline; opens no network connection.

  python scripts/patents/evaluate_drawing_index.py --index data/drawing_index.json \\
      --labels labels/drawing_labels.json --output reports/visual_eval.json [--require-real]

The label set must name its label source (see src/sycophancy_search/visual_eval.py). With synthetic
labels or a synthetic corpus the report is marked "synthetic_smoke_test_not_real_evaluation".
--require-real makes such a run fail (exit 3) instead of writing a report.

Exit status: 0 written, 2 inputs refused, 3 not reportable as a real evaluation with --require-real.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from sycophancy_search.visual_eval import (LabelSetError, NotRealEvaluationError, assert_reportable_as_real,  # noqa: E402
                                           evaluate_index, format_report, load_label_set)
from sycophancy_search.visual_index import load_index  # noqa: E402
from sycophancy_search.visual_patent import VisualInputError  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--index", required=True, type=Path)
    parser.add_argument("--labels", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="Report path (.json); a .md summary is written beside it")
    parser.add_argument("--require-real", action="store_true")
    parser.add_argument("--evaluated-at", default=None)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    if args.output.exists() and not args.overwrite:
        print(f"Refusing to overwrite {args.output}; pass --overwrite.", file=sys.stderr)
        return 2
    try:
        index = load_index(args.index)
        labels, label_sha = load_label_set(args.labels)
        report = evaluate_index(index, labels, label_set_sha256=label_sha, base_dir=args.labels.parent,
                                evaluated_at=args.evaluated_at)
    except (VisualInputError, LabelSetError) as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 2
    if args.require_real:
        try:
            assert_reportable_as_real(report)
        except NotRealEvaluationError as exc:
            print(str(exc), file=sys.stderr)
            return 3
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    args.output.with_suffix(".md").write_text(format_report(report), encoding="utf-8")
    print(json.dumps({"output": str(args.output), "evidence_class": report["evidence_class"],
                      "queries": report["queries"], "metrics": report["metrics"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
