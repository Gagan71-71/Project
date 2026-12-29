#!/usr/bin/env python3
"""Keep or reject one change by comparing two scored runs on the SAME cases.

Each input is JSONL with one object per case:
    {"case_id": "E-001", "family": "did_clean", "correct": true, "critical": []}

Verdicts
    REJECT     a new critical error, or fewer cases correct overall
    KEEP       more correct, no new critical error, and the gain is unlikely to be luck (exact McNemar p < 0.05)
    PROMISING  more correct and no new critical error, but the set is too small to rule out luck
    NO_CHANGE  same number correct and no new critical error
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from math import comb


def load(path: str) -> dict[str, dict]:
    rows: dict[str, dict] = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            row = json.loads(line)
            if row["case_id"] in rows:
                raise ValueError(f"duplicate case_id {row['case_id']} in {path}")
            if not isinstance(row["correct"], bool):
                raise ValueError(f"'correct' must be true or false: {row['case_id']}")
            rows[row["case_id"]] = row
    return rows


def mcnemar_p(fixed: int, broken: int) -> float:
    """Two-sided exact McNemar test on the cases where the two runs disagree."""
    n = fixed + broken
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(fixed, broken) + 1)) / 2 ** n)


def compare(old: dict[str, dict], new: dict[str, dict], alpha: float = 0.05) -> dict:
    if old.keys() != new.keys() or not old:
        raise ValueError("both runs must score the same non-empty set of cases")
    fixed, broken, added = [], [], []
    families: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # [fixed, broken]
    for cid, before in old.items():
        after = new[cid]
        fresh = set(after.get("critical") or []) - set(before.get("critical") or [])
        added += [f"{cid}:{kind}" for kind in sorted(fresh)]
        if after["correct"] != before["correct"]:
            (fixed if after["correct"] else broken).append(cid)
            families[before.get("family", "unknown")][0 if after["correct"] else 1] += 1
    gain = len(fixed) - len(broken)
    p = mcnemar_p(len(fixed), len(broken))
    if added or gain < 0:
        verdict = "REJECT"
    elif gain == 0:
        verdict = "NO_CHANGE"
    else:
        verdict = "KEEP" if p < alpha else "PROMISING"
    return {
        "verdict": verdict, "cases": len(old), "gain_points": round(100 * gain / len(old), 2),
        "p_value": round(p, 4), "fixed": sorted(fixed), "broken": sorted(broken), "new_critical_errors": added,
        "families_improved": sorted(f for f, (a, b) in families.items() if a > b),
        "families_regressed": sorted(f for f, (a, b) in families.items() if b > a),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("old")
    ap.add_argument("new")
    args = ap.parse_args()
    print(json.dumps(compare(load(args.old), load(args.new)), indent=2))


if __name__ == "__main__":
    main()
