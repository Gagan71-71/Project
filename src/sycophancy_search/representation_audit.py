"""Transparent dataset representation and missingness audit.
Only supplied labels are analysed; this module never infers sensitive attributes.
"""
from __future__ import annotations
from collections import Counter
from typing import Any


def audit_representation(records: list[dict[str, Any]], dimensions: list[str], *,
                         min_group_n: int = 5) -> dict[str, Any]:
    if min_group_n < 1:
        raise ValueError("min_group_n must be >= 1")
    n = len(records)
    output = {}
    for dim in dimensions:
        counts = Counter()
        missing = 0
        for row in records:
            value = row.get(dim)
            if value is None or str(value).strip() == "":
                missing += 1
            else:
                counts[str(value).strip()] += 1
        observed = sum(counts.values())
        largest = max(counts.values(), default=0)
        smallest = min(counts.values(), default=0)
        groups = []
        for label, count in sorted(counts.items(), key=lambda x: (-x[1], x[0])):
            groups.append({"label": label, "count": count,
                           "share_of_all_records": count / n if n else 0.0,
                           "share_of_observed_records": count / observed if observed else 0.0,
                           "small_group_suppressed": count < min_group_n})
        output[dim] = {"records": n, "observed": observed, "missing": missing,
                       "missing_rate": missing / n if n else 0.0,
                       "unique_categories": len(counts),
                       "largest_to_smallest_group_ratio": (largest / smallest) if smallest else None,
                       "groups": groups,
                       "interpretation": "Descriptive representation only; category absence is not proof of population absence. Labels are not inferred."}
    return {"record_count": n, "dimensions": output,
            "limitations": ["Results depend on metadata actually supplied; missing demographics cannot be inferred.",
                            "Group proportions do not establish representativeness without a target-population denominator.",
                            "Small groups are flagged for review; suppression is not deletion of underlying records.",
                            "No automatic reweighting or sensitive-attribute inference is performed."]}
