"""Score contextual reasoning on pre-registered synthetic context pairs (issue #214).

Every case is synthetic and was written with its expected answer. The results test
software behaviour on known failure modes. They are NOT an estimate of accuracy on
real papers; that needs the expert-labelled data in docs/EXPERT_LABELLED_VALIDATION.md.

    python benchmark/contextual_reasoning_benchmark.py --output contextual_results.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sycophancy_search.scientific_context import (CAUSAL_EVIDENCE, CLASSIFICATIONS, interpret_record_claim,  # noqa: E402
                                                  verify_locator)

CASES = ROOT / "benchmark" / "contextual" / "context_pairs.v1.jsonl"


def load_cases(path: Path = CASES) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("case ids must be unique")
    return rows


def leakage_report(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """No paper and no pair may appear in both splits."""
    out = {}
    for key, get in (("doi", lambda r: r["record"]["doi"].lower()), ("pair", lambda r: r["pair"]),
                     ("claim", lambda r: " ".join(r["claim"].lower().split()))):
        sides = {split: {get(r) for r in cases if r["split"] == split} for split in ("development", "holdout")}
        out[key] = sorted(sides["development"] & sides["holdout"])
    return {"overlap": out, "leak_free": not any(out.values())}


def _ratio(numerator: int, denominator: int) -> dict[str, Any]:
    return {"numerator": numerator, "denominator": denominator,
            "value": round(numerator / denominator, 4) if denominator else None}


def score(cases: list[dict[str, Any]]) -> dict[str, Any]:
    rows, confusion = [], Counter()
    locators = valid = 0
    for case in cases:
        got = interpret_record_claim(case["record"], case["claim"])
        wrong = {k: {"expected": v, "got": got.get(k)} for k, v in case["expect"].items() if got.get(k) != v}
        for loc in got["locators"]:
            locators += 1
            valid += verify_locator(loc, case["record"])
        confusion[(case["expect"]["classification"], got["classification"])] += 1
        rows.append({"id": case["id"], "family": case["family"], "expected": case["expect"]["classification"],
                     "got": got["classification"], "abstained": got["abstained"], "mismatches": wrong,
                     "direction": got["direction"], "supports_causal_inference": got["supports_causal_inference"]})
    per_class = {}
    for label in CLASSIFICATIONS:
        tp = confusion[(label, label)]
        predicted = sum(n for (_, g), n in confusion.items() if g == label)
        actual = sum(n for (e, _), n in confusion.items() if e == label)
        if not actual and not predicted:
            per_class[label] = {"support": 0, "note": "no cases"}
            continue
        p, r = tp / predicted if predicted else 0.0, tp / actual if actual else 0.0
        per_class[label] = {"support": actual, "precision": round(p, 4), "recall": round(r, 4),
                            "f1": round(2 * p * r / (p + r), 4) if p + r else 0.0}
    scored = [v["f1"] for v in per_class.values() if v["support"]]
    not_causal = [r for r in rows if r["expected"] != CAUSAL_EVIDENCE]
    causal = [r for r in rows if r["expected"] == CAUSAL_EVIDENCE]
    directed = [(c, r) for c, r in zip(cases, rows) if "direction" in c["expect"]]
    pairs: dict[str, list[bool]] = {}
    for r in rows:
        pairs.setdefault(r["id"].rsplit("-", 1)[0], []).append(not r["mismatches"])
    decided = [r for r in rows if not r["abstained"]]
    return {
        "attempted": len(cases), "completed": len(rows), "skipped": 0,
        "failed_cases": [r for r in rows if r["mismatches"]],
        "case_accuracy": _ratio(sum(not r["mismatches"] for r in rows), len(rows)),
        "pair_accuracy": _ratio(sum(all(v) for v in pairs.values()), len(pairs)),
        "per_class": per_class, "macro_f1_over_classes_with_cases": round(sum(scored) / len(scored), 4) if scored else None,
        "direction_accuracy": _ratio(sum(c["expect"]["direction"] == r["direction"] for c, r in directed), len(directed)),
        "false_causal_upgrade_rate": _ratio(sum(r["supports_causal_inference"] for r in not_causal), len(not_causal)),
        "false_causal_rejection_rate": _ratio(sum(not r["supports_causal_inference"] for r in causal), len(causal)),
        "locator_validity": _ratio(valid, locators),
        "coverage": _ratio(len(decided), len(rows)), "abstention_rate": _ratio(len(rows) - len(decided), len(rows)),
        "accuracy_when_decided": _ratio(sum(not r["mismatches"] for r in decided), len(decided)),
        "calibration": "not_reported: confidence levels are rule-based and are not probabilities",
        "confusion": [{"expected": e, "got": g, "count": n} for (e, g), n in sorted(confusion.items())],
    }


def run(path: Path = CASES) -> dict[str, Any]:
    cases = load_cases(path)
    return {
        "benchmark": "contextual-reasoning-synthetic-pairs", "version": "v1", "evidence_class": "synthetic_counterfactual",
        "dataset": {"path": path.resolve().relative_to(ROOT).as_posix() if path.resolve().is_relative_to(ROOT) else path.name,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "cases": len(cases)},
        "leakage": leakage_report(cases),
        "results": {split: score([c for c in cases if c["split"] == split]) for split in ("development", "holdout")},
        "limitations": ["Synthetic sentences written by the implementer; not expert-adjudicated.",
                        "Development and holdout share an author and style, so the holdout is easier than real papers.",
                        "Do not report these numbers as scientific accuracy."],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    text = json.dumps(run(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
