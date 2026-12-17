"""Score proposition-level evidence labels and cross-study comparison on synthetic cases (issue #215).

All cases are synthetic, each with its expected answer written before the first run. They
check behaviour on known failure modes. They do not measure accuracy on real papers: that
needs the expert adjudication in docs/CAUSAL_EVIDENCE_BENCHMARK_PROTOCOL.md.

    python benchmark/causal_evidence_benchmark.py --output causal_results.json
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

from sycophancy_search.proposition_evidence import (CONTRADICTION, DIRECT_SUPPORT, GENUINE_CONTRADICTION,  # noqa: E402
                                                    INSUFFICIENT, LABELS, PARTIAL_SUPPORT, Proposition,
                                                    evidence_graph, synthesise_proposition, verify_synthesis_links)
from sycophancy_search.scientific_context import paper_identity, verify_locator  # noqa: E402

CASES = ROOT / "benchmark" / "causal" / "proposition_cases.v1.jsonl"


def load_cases(path: Path = CASES) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _ratio(n: int, d: int) -> dict[str, Any]:
    return {"numerator": n, "denominator": d, "value": round(n / d, 4) if d else None}


def leakage_report(cases: list[dict[str, Any]]) -> dict[str, Any]:
    sides = {s: {paper_identity(i["record"]) for c in cases if c["split"] == s for i in c["items"]}
             for s in ("development", "holdout")}
    overlap = sorted(sides["development"] & sides["holdout"])
    return {"paper_overlap": overlap, "leak_free": not overlap}


def score(cases: list[dict[str, Any]]) -> dict[str, Any]:
    failed, confusion = [], Counter()
    direction, locator, identity, counting, relation = ([0, 0] for _ in range(5))
    upgrades, false_contra, insufficient, contra_vs_het, links = ([0, 0] for _ in range(5))

    def tally(slot: list[int], ok: bool) -> None:
        slot[0] += bool(ok)
        slot[1] += 1

    for case in cases:
        out = synthesise_proposition(Proposition.from_dict(case["proposition"]),
                                     [(i["record"], i["quote"]) for i in case["items"]])
        evidence_graph(out)
        expect, wrong = case["expect"], {}
        tally(links, verify_synthesis_links(out)["valid"])
        for item in case["items"]:
            tally(identity, any(e["paper_id"] == paper_identity(item["record"]) for e in out["evidence"]))
        records = {paper_identity(i["record"]): i["record"] for i in case["items"]}
        for row in out["evidence"]:
            if row["locator"]:
                tally(locator, verify_locator(row["locator"], records[row["paper_id"]]))
        if case["task"] == "label":
            row = out["evidence"][0]
            confusion[(expect["label"], row["label"])] += 1
            if row["label"] != expect["label"]:
                wrong["label"] = {"expected": expect["label"], "got": row["label"], "reasons": row["reasons"]}
            if "direction" in expect:
                tally(direction, row["evidence_direction"] == expect["direction"])
            if expect["label"] != DIRECT_SUPPORT:
                tally(upgrades, row["label"] == DIRECT_SUPPORT or (
                    row["label"] == PARTIAL_SUPPORT and expect["label"] != PARTIAL_SUPPORT))
            if expect["label"] != CONTRADICTION:
                tally(false_contra, row["label"] == CONTRADICTION)
            if expect["label"] == INSUFFICIENT:
                tally(insufficient, row["label"] == INSUFFICIENT)
        else:
            got = out["comparisons"][0]["relation"] if out["comparisons"] else None
            if expect["relation"] is not None:
                tally(relation, got == expect["relation"])
                if expect["relation"] in {GENUINE_CONTRADICTION, "heterogeneity"}:
                    tally(contra_vs_het, got == expect["relation"])
                if got != expect["relation"]:
                    wrong["relation"] = {"expected": expect["relation"], "got": got}
            if "primary_study_count" in expect:
                tally(counting, out["primary_study_count"] == expect["primary_study_count"])
                if out["primary_study_count"] != expect["primary_study_count"]:
                    wrong["primary_study_count"] = {"expected": expect["primary_study_count"], "got": out["primary_study_count"]}
        if wrong:
            failed.append({"id": case["id"], "family": case["family"], "mismatches": wrong})
    per_class = {}
    for label in LABELS:
        tp = confusion[(label, label)]
        predicted = sum(n for (_, g), n in confusion.items() if g == label)
        actual = sum(n for (e, _), n in confusion.items() if e == label)
        p, r = tp / predicted if predicted else 0.0, tp / actual if actual else 0.0
        per_class[label] = {"support": actual, "precision": round(p, 4), "recall": round(r, 4),
                            "f1": round(2 * p * r / (p + r), 4) if p + r else 0.0}
    return {"attempted": len(cases), "completed": len(cases), "skipped": 0, "failed_cases": failed,
            "case_accuracy": _ratio(len(cases) - len(failed), len(cases)), "per_class": per_class,
            "macro_f1": round(sum(v["f1"] for v in per_class.values()) / len(per_class), 4),
            "direction_accuracy": _ratio(*direction), "false_support_upgrade_rate": _ratio(*upgrades),
            "false_contradiction_rate": _ratio(*false_contra), "insufficient_evidence_accuracy": _ratio(*insufficient),
            "comparison_accuracy": _ratio(*relation), "contradiction_vs_heterogeneity_accuracy": _ratio(*contra_vs_het),
            "locator_validity": _ratio(*locator), "study_identity_accuracy": _ratio(*identity),
            "overlap_counting_accuracy": _ratio(*counting), "statement_link_validity": _ratio(*links),
            "calibration": "not_reported: confidence levels are rules, not probabilities",
            "confusion": [{"expected": e, "got": g, "count": n} for (e, g), n in sorted(confusion.items())]}


def run(path: Path = CASES) -> dict[str, Any]:
    cases = load_cases(path)
    return {"benchmark": "proposition-evidence-synthetic", "version": "v1", "evidence_class": "synthetic_counterfactual",
            "dataset": {"name": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "cases": len(cases)},
            "leakage": leakage_report(cases),
            "results": {s: score([c for c in cases if c["split"] == s]) for s in ("development", "holdout")},
            "limitations": ["Synthetic text written by the implementer; not expert-adjudicated.",
                            "Holdout shares an author with development, so it is easier than real papers.",
                            "Do not report these numbers as scientific accuracy."]}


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
