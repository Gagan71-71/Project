"""Skew, class imbalance and missing values for one table, computed here (never by the model)."""
from __future__ import annotations

import math
from collections import Counter
from statistics import median
from typing import Any

MAX_CLASSES = 20
_NULLS = {"", "na", "n/a", "nan", "null", "none", "-"}


def _number(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return out if math.isfinite(out) else None


def _skewness(xs: list[float]) -> float | None:
    """Adjusted Fisher-Pearson sample skewness (what pandas ``Series.skew`` reports)."""
    n = len(xs)
    if n < 3:
        return None
    mean = math.fsum(xs) / n
    m2 = math.fsum((x - mean) ** 2 for x in xs) / n
    if m2 <= 0:
        return None
    m3 = math.fsum((x - mean) ** 3 for x in xs) / n
    return math.sqrt(n * (n - 1)) / (n - 2) * m3 / m2 ** 1.5


def profile_skew(columns: list[str], rows: list[list[Any]]) -> list[dict[str, Any]]:
    """One record per column: numeric skewness, or class shares for few-valued columns."""
    report = []
    for i, name in enumerate(columns):
        raw = [r[i] if i < len(r) else None for r in rows]
        values = [v for v in raw if v is not None and str(v).strip().casefold() not in _NULLS]
        row: dict[str, Any] = {"column": name, "n": len(values),
                               "missing_percent": round(100 * (len(raw) - len(values)) / len(raw), 1) if raw else 0.0}
        counts = Counter(str(v).strip() for v in values)
        numbers = [_number(v) for v in values]
        numeric = bool(values) and all(x is not None for x in numbers)
        if not values:
            row.update(kind="empty", level="not assessed")
        elif len(counts) == 1:
            row.update(kind="constant", level="not assessed")
        elif (len(counts) <= 10 and len(counts) * 2 <= len(values)) if numeric else (
                len(counts) <= MAX_CLASSES and len(counts) < len(values)):
            top, bottom = counts.most_common(1)[0], counts.most_common()[-1]
            ratio = top[1] / bottom[1]
            row.update(kind="categorical", largest_class=top[0], largest_share_percent=round(100 * top[1] / len(values), 1),
                       smallest_class=bottom[0], smallest_share_percent=round(100 * bottom[1] / len(values), 1),
                       imbalance_ratio=round(ratio, 1),
                       level="high" if ratio >= 10 else "moderate" if ratio >= 3 else "low")
        elif numeric and len(counts) == len(values) and all(b - a == 1 for a, b in zip(numbers, numbers[1:])):
            row.update(kind="row identifier", level="not assessed")
        elif numeric and (skew := _skewness(numbers)) is not None:
            row.update(kind="numeric", skewness=round(skew, 2), mean=round(math.fsum(numbers) / len(numbers), 4),
                       median=round(median(numbers), 4),
                       level="high" if abs(skew) > 1 else "moderate" if abs(skew) >= 0.5 else "low")
        else:
            row.update(kind="text", level="not assessed")
        report.append(row)
    return report
