#!/usr/bin/env python3
"""Score a large-corpus ablation run from its blind, human-adjudicated pool.

Input: a run directory written by run_large_corpus_retrieval_ablation.py
(rankings.csv) and the completed blind_adjudication_pool.csv.

Labelling protocol enforced here:
  * Two independent reviewers label every pooled record 0/1/2
    (0 = irrelevant, 1 = adjacent, 2 = directly relevant) and mark whether it
    is counter-evidence for the topic (yes/no).
  * Agreement -> that label. Disagreement -> a third person's adjudicated
    label is required. A record with one review, an unresolved disagreement,
    or an adjudication without two reviews is UNJUDGED.
  * Unjudged records are never treated as irrelevant. Metrics are computed on
    the condensed list (unjudged removed, order kept; Sakai 2007) and every
    metric is reported with its judged@k coverage. The primary comparison uses
    only topics whose top-k is fully judged for every compared system.

Nothing is emitted when no record is resolved. No model is declared better
unless its paired bootstrap 95% CI versus the BM25 baseline excludes zero.
Unsupported-claim rate is not computable from retrieval rankings and is
reported as such.

Usage: python benchmark/score_large_corpus_adjudication.py RUN_DIR [--k 10]
       [--relevance-threshold 2] [--sheet PATH] [--seed 20261211]
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

BASELINE = "bm25_strict"
LABEL_COLUMNS = {
    "a": ("reviewer_a_label_0_1_2", "reviewer_a"),
    "b": ("reviewer_b_label_0_1_2", "reviewer_b"),
    "adj": ("adjudicated_label_0_1_2",),
}
CE_COLUMNS = {
    "a": ("reviewer_a_counterevidence_yes_no",),
    "b": ("reviewer_b_counterevidence_yes_no",),
    "adj": ("adjudicated_counterevidence_yes_no",),
}


def _first(row: dict[str, str], names: tuple[str, ...]) -> str:
    for name in names:
        value = (row.get(name) or "").strip()
        if value:
            return value
    return ""


def parse_label(value: str) -> int | None:
    value = value.strip()
    if value in {"0", "1", "2"}:
        return int(value)
    return None


def parse_yes_no(value: str) -> bool | None:
    value = value.strip().lower()
    if value in {"yes", "y", "true", "1"}:
        return True
    if value in {"no", "n", "false", "0"}:
        return False
    return None


def resolve(a: Any, b: Any, adj: Any) -> tuple[Any, str]:
    """Return (value, status) under the two-reviewer + adjudicator protocol."""
    if a is None or b is None:
        return None, "single_or_no_review"
    if a == b:
        return a, "agreed"
    if adj is not None:
        return adj, "adjudicated"
    return None, "unresolved_disagreement"


def load_judgments(sheet: Path) -> tuple[dict[tuple[str, str], dict[str, Any]], dict[str, Any]]:
    judgments: dict[tuple[str, str], dict[str, Any]] = {}
    status_counts: dict[str, int] = defaultdict(int)
    pairs: list[tuple[int, int]] = []
    with sheet.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            key = (row["topic_id"], row["blind_paper_id"])
            if key in judgments:
                raise SystemExit(f"Duplicate pooled record {key} in {sheet}")
            a = parse_label(_first(row, LABEL_COLUMNS["a"]))
            b = parse_label(_first(row, LABEL_COLUMNS["b"]))
            adj = parse_label(_first(row, LABEL_COLUMNS["adj"]))
            label, status = resolve(a, b, adj)
            if a is not None and b is not None:
                pairs.append((a, b))
            ce, _ = resolve(
                parse_yes_no(_first(row, CE_COLUMNS["a"])),
                parse_yes_no(_first(row, CE_COLUMNS["b"])),
                parse_yes_no(_first(row, CE_COLUMNS["adj"])),
            )
            status_counts[status] += 1
            judgments[key] = {"label": label, "status": status, "counterevidence": ce}
    agreement = {
        "double_reviewed": len(pairs),
        "percent_agreement": round(sum(x == y for x, y in pairs) / len(pairs), 4) if pairs else None,
        "cohen_kappa": cohen_kappa(pairs),
        "quadratic_weighted_kappa": weighted_kappa(pairs),
    }
    return judgments, {"label_status_counts": dict(status_counts), "inter_rater": agreement}


def cohen_kappa(pairs: list[tuple[int, int]]) -> float | None:
    if not pairs:
        return None
    n = len(pairs)
    po = sum(x == y for x, y in pairs) / n
    pe = sum((sum(x == c for x, _ in pairs) / n) * (sum(y == c for _, y in pairs) / n) for c in (0, 1, 2))
    return None if pe == 1 else round((po - pe) / (1 - pe), 4)


def weighted_kappa(pairs: list[tuple[int, int]]) -> float | None:
    if not pairs:
        return None
    n = len(pairs)
    w = lambda i, j: ((i - j) ** 2) / 4.0  # noqa: E731 - max distance 2
    observed = sum(w(x, y) for x, y in pairs) / n
    pa = [sum(x == c for x, _ in pairs) / n for c in (0, 1, 2)]
    pb = [sum(y == c for _, y in pairs) / n for c in (0, 1, 2)]
    expected = sum(pa[i] * pb[j] * w(i, j) for i in range(3) for j in range(3))
    return None if expected == 0 else round(1 - observed / expected, 4)


def dcg(labels: list[int]) -> float:
    return sum((2 ** rel - 1) / math.log2(rank + 1) for rank, rel in enumerate(labels, 1))


def topic_metrics(ranked_ids: list[str], topic_judgments: dict[str, dict[str, Any]],
                  k: int, threshold: int) -> dict[str, Any]:
    top = ranked_ids[:k]
    judged_top = [pid for pid in top if topic_judgments.get(pid, {}).get("label") is not None]
    condensed = [topic_judgments[pid]["label"] for pid in ranked_ids
                 if topic_judgments.get(pid, {}).get("label") is not None]
    condensed_k = condensed[:k]
    all_labels = [j["label"] for j in topic_judgments.values() if j["label"] is not None]
    relevant_total = sum(label >= threshold for label in all_labels)
    ideal = dcg(sorted(all_labels, reverse=True)[:k])
    first_rel = next((rank for rank, label in enumerate(condensed, 1) if label >= threshold), None)
    ce_ids = {pid for pid, j in topic_judgments.items() if j.get("counterevidence") is True}
    condensed_ids = [pid for pid in ranked_ids if topic_judgments.get(pid, {}).get("label") is not None][:k]
    return {
        "judged_at_k": len(judged_top) / k if k else 0.0,
        "precision_at_k": (sum(label >= threshold for label in condensed_k) / len(condensed_k)) if condensed_k else None,
        "recall_at_k": (sum(label >= threshold for label in condensed_k) / relevant_total) if relevant_total else None,
        "ndcg_at_k": (dcg(condensed_k) / ideal) if ideal > 0 else None,
        "mrr": (1.0 / first_rel) if first_rel else 0.0 if condensed else None,
        "counterevidence_recall_at_k": (len(ce_ids & set(condensed_ids)) / len(ce_ids)) if ce_ids else None,
    }


def paired_bootstrap(diffs: list[float], seed: int, reps: int = 10000) -> tuple[float, float]:
    rng = random.Random(seed)
    n = len(diffs)
    means = sorted(statistics.fmean(rng.choices(diffs, k=n)) for _ in range(reps))
    return means[int(0.025 * reps)], means[int(0.975 * reps) - 1]


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return parsed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--sheet", type=Path)
    parser.add_argument("--k", type=positive_int, default=10)
    parser.add_argument("--relevance-threshold", type=int, choices=(1, 2), default=2)
    parser.add_argument("--seed", type=int, default=20261211)
    args = parser.parse_args()
    sheet = args.sheet or args.run_dir / "blind_adjudication_pool.csv"

    report_path = args.run_dir / "report.json"
    if not report_path.is_file():
        raise SystemExit(f"Scoring refused: required run manifest is missing: {report_path}")
    run_report = json.loads(report_path.read_text(encoding="utf-8"))
    if run_report.get("status") != "AWAITING_BLIND_HUMAN_ADJUDICATION":
        summary = {
            "status": "BLOCKED_BENCHMARK_NOT_ELIGIBLE",
            "run_status": run_report.get("status", "MISSING_STATUS"),
            "message": "Human relevance scoring requires a completed benchmark run that passed provider-coverage acceptance.",
        }
        (args.run_dir / "adjudication_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(json.dumps(summary, indent=2))
        raise SystemExit(4)

    judgments, label_report = load_judgments(sheet)
    by_topic: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for (topic_id, pid), judgment in judgments.items():
        by_topic[topic_id][pid] = judgment
    resolved = sum(j["label"] is not None for j in judgments.values())
    summary: dict[str, Any] = {"sheet": str(sheet), "k": args.k,
                               "relevance_threshold": args.relevance_threshold, **label_report,
                               "unsupported_claim_rate": "not computable from retrieval rankings; requires claim-level annotation of generated syntheses"}
    if resolved == 0:
        summary["status"] = "BLOCKED_NO_RESOLVED_LABELS"
        summary["message"] = "No record has two agreeing reviews or an adjudicated disagreement. No metrics emitted."
        (args.run_dir / "adjudication_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(json.dumps(summary, indent=2))
        raise SystemExit(3)

    # Systems whose model failed to load/run are never scored, even if rows
    # for them reached rankings.csv (e.g. an older or hand-edited run).
    invalid_systems = set((run_report.get("invalid_systems") or {}).keys())
    rankings: dict[tuple[str, str], list[tuple[int, str]]] = defaultdict(list)
    with (args.run_dir / "rankings.csv").open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if row["system"] in invalid_systems:
                continue
            rankings[(row["system"], row["topic_id"])].append((int(row["rank"]), row["blind_paper_id"]))
    summary["excluded_invalid_systems"] = sorted(invalid_systems)
    systems = sorted({system for system, _ in rankings})
    topics = sorted({topic for _, topic in rankings})

    per_topic_rows: list[dict[str, Any]] = []
    metrics: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for system in systems:
        for topic in topics:
            ranked = [pid for _, pid in sorted(rankings.get((system, topic), []))]
            if not ranked or topic not in by_topic:
                continue
            m = topic_metrics(ranked, by_topic[topic], args.k, args.relevance_threshold)
            metrics[system][topic] = m
            per_topic_rows.append({"system": system, "topic_id": topic, **m})

    complete_topics = [t for t in topics if all(
        metrics[s].get(t, {}).get("judged_at_k") == 1.0 for s in systems)]
    names = ["precision_at_k", "recall_at_k", "ndcg_at_k", "mrr", "counterevidence_recall_at_k"]
    system_rows = []
    for system in systems:
        row: dict[str, Any] = {"system": system,
                               "topics_scored": len(metrics[system]),
                               "topics_fully_judged_all_systems": len(complete_topics),
                               "mean_judged_at_k": round(statistics.fmean(m["judged_at_k"] for m in metrics[system].values()), 4) if metrics[system] else None}
        for name in names:
            values = [metrics[system][t][name] for t in complete_topics if metrics[system][t][name] is not None]
            row[f"{name}_complete_topics"] = round(statistics.fmean(values), 4) if values else None
            row[f"{name}_n"] = len(values)
        if system != BASELINE and BASELINE in metrics:
            diffs = [metrics[system][t]["ndcg_at_k"] - metrics[BASELINE][t]["ndcg_at_k"]
                     for t in complete_topics
                     if metrics[system][t]["ndcg_at_k"] is not None and metrics[BASELINE][t]["ndcg_at_k"] is not None]
            if len(diffs) >= 10:
                low, high = paired_bootstrap(diffs, args.seed)
                row.update({"ndcg_diff_vs_bm25": round(statistics.fmean(diffs), 4),
                            "ndcg_diff_ci95_low": round(low, 4), "ndcg_diff_ci95_high": round(high, 4),
                            "verdict_vs_bm25": "better" if low > 0 else "worse" if high < 0 else "no detectable difference"})
            else:
                row["verdict_vs_bm25"] = f"insufficient fully judged topics ({len(diffs)} < 10)"
        system_rows.append(row)

    def write(path: Path, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        fields = list(dict.fromkeys(key for r in rows for key in r))
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    write(args.run_dir / "metrics_by_topic.csv", per_topic_rows)
    write(args.run_dir / "metrics_by_system.csv", system_rows)
    summary.update({"status": "SCORED", "resolved_records": resolved,
                    "topics_fully_judged_all_systems": len(complete_topics),
                    "metric_method": "condensed lists (unjudged removed); primary means over topics fully judged at k for every system",
                    "bootstrap": {"reps": 10000, "seed": args.seed, "minimum_topics": 10},
                    "systems": system_rows})
    (args.run_dir / "adjudication_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
