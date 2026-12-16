#!/usr/bin/env python3
"""Merge sharded large-corpus ablation runs into one run directory.

Each shard is a run directory written by run_large_corpus_retrieval_ablation.py
for a disjoint slice of the frozen 100-topic suite (--topic-offset/--limit).
Every topic is still retrieved once and that one candidate pool is shared by
all rankers, so sharding does not change the paired design.

The merge refuses to combine shards that disagree on the topic suite hash,
ranking variants, requested models, loaded model revisions or per-provider
depth, or that overlap on topics. Missing topics are reported, never filled.

Usage: python benchmark/merge_large_corpus_shards.py SHARDS_DIR OUT_DIR [--expected-topics 100]
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
from pathlib import Path
from typing import Any

CSV_FILES = ("rankings.csv", "blind_adjudication_pool.csv", "topic_manifest.csv")
SUM_FIELDS = ("topic_count", "topics_with_candidates", "provider_errors_total",
              "raw_provider_candidate_records", "unique_topic_candidate_records",
              "blind_pooled_candidate_count", "ranking_rows")


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def model_fingerprint(report: dict[str, Any]) -> dict[str, Any]:
    models = report.get("models", {})
    return {group: {key: (value.get("model"), value.get("status"), value.get("revision"))
                    for key, value in sorted(models.get(group, {}).items())}
            for group in ("embeddings", "rerankers")}


def merge(shards_dir: Path, out: Path, expected_topics: int,
          topic_suite: Path | None = None) -> dict[str, Any]:
    if expected_topics < 1:
        raise SystemExit("--expected-topics must be at least 1")
    reports = sorted(shards_dir.rglob("report.json"))
    if not reports:
        raise SystemExit(f"No shard report.json found under {shards_dir}")
    shards = [(path.parent, json.loads(path.read_text(encoding="utf-8"))) for path in reports]

    # A shard is merge-eligible only after its own provider-coverage gate.
    # In particular, INSUFFICIENT_PROVIDER_COVERAGE must never be upgraded to
    # AWAITING_BLIND_HUMAN_ADJUDICATION by the aggregate step.
    invalid_status = [
        {"directory": str(d), "status": r.get("status", "MISSING_STATUS")}
        for d, r in shards
        if r.get("status") != "AWAITING_BLIND_HUMAN_ADJUDICATION"
    ]
    reference = shards[0][1]
    coverage_errors: list[dict[str, Any]] = []
    suite_ids: list[str] | None = None
    if topic_suite is not None:
        with topic_suite.open(newline="", encoding="utf-8-sig") as handle:
            suite_ids = [row["topic_id"].strip() for row in csv.DictReader(handle)]
        if not suite_ids or len(suite_ids) != len(set(suite_ids)):
            raise SystemExit(f"Topic suite is empty or contains duplicate topic IDs: {topic_suite}")
        if expected_topics > len(suite_ids):
            raise SystemExit(f"Expected topic count {expected_topics} exceeds frozen suite size {len(suite_ids)}")
    checks = {
        "frozen_topic_suite_sha256": lambda r: r.get("retrieval_design", {}).get("frozen_topic_suite_sha256"),
        "ranking_variants": lambda r: r.get("retrieval_design", {}).get("ranking_variants"),
        "per_provider_requested": lambda r: r.get("per_provider_requested"),
        "pool_per_system": lambda r: r.get("pool_per_system"),
        # Never mix shards ranked from a live fetch with shards ranked from stored candidates.
        "retrieval_source": lambda r: r.get("retrieval_source", "live_providers"),
        "models": model_fingerprint,
    }
    mismatches = {name: [str(d) for d, r in shards if get(r) != get(reference)]
                  for name, get in checks.items()}
    mismatches = {k: v for k, v in mismatches.items() if v}

    seen: dict[str, str] = {}
    overlaps: list[str] = []
    for directory, report in shards:
        topic_ids = report.get("topic_ids", [])
        if not isinstance(topic_ids, list) or len(topic_ids) != int(report.get("topic_count", -1)):
            coverage_errors.append({"directory": str(directory), "error": "topic_count does not match topic_ids length"})
            continue
        if len(topic_ids) != len(set(topic_ids)):
            coverage_errors.append({"directory": str(directory), "error": "duplicate topic IDs inside shard"})
        offset = report.get("topic_offset")
        if suite_ids is not None:
            if not isinstance(offset, int) or offset < 0 or offset + len(topic_ids) > expected_topics:
                coverage_errors.append({"directory": str(directory), "error": "invalid topic_offset/topic_count range",
                                        "topic_offset": offset, "topic_count": len(topic_ids)})
            elif topic_ids != suite_ids[offset:offset + len(topic_ids)]:
                coverage_errors.append({"directory": str(directory), "error": "topic IDs do not match frozen suite slice",
                                        "topic_offset": offset, "topic_ids": topic_ids})
        for topic_id in topic_ids:
            if topic_id in seen:
                overlaps.append(topic_id)
            seen[topic_id] = str(directory)
    expected_ids = set(suite_ids[:expected_topics]) if suite_ids is not None else None
    missing_ids = sorted(expected_ids - set(seen)) if expected_ids is not None else []
    unexpected_ids = sorted(set(seen) - expected_ids) if expected_ids is not None else []
    if invalid_status or mismatches or overlaps or coverage_errors or unexpected_ids:
        raise SystemExit(json.dumps({
            "status": "MERGE_REFUSED", "invalid_shard_statuses": invalid_status,
            "mismatches": mismatches, "overlapping_topics": overlaps,
            "coverage_errors": coverage_errors, "missing_topic_ids": missing_ids,
            "unexpected_topic_ids": unexpected_ids,
        }, indent=2))

    out.mkdir(parents=True, exist_ok=True)
    for name in CSV_FILES:
        rows = [row for directory, _ in shards for row in read_csv(directory / name)]
        if name == "blind_adjudication_pool.csv":  # keep identity-neutral order
            rows.sort(key=lambda row: (row["topic_id"], row["blind_paper_id"]))
        write_csv(out / name, rows)

    systems: dict[str, dict[str, Any]] = {}
    for name in reference.get("systems", {}):
        per = [(r["systems"][name]["topics_ranked"], r["systems"][name]) for _, r in shards if name in r.get("systems", {})]
        n = sum(count for count, _ in per)
        systems[name] = {
            "topics_ranked": n,
            "mean_ranking_latency_seconds": round(sum(c * s["mean_ranking_latency_seconds"] for c, s in per) / n, 3) if n else None,
            "mean_top10_jaccard_vs_bm25": round(sum(c * s["mean_top10_jaccard_vs_bm25"] for c, s in per) / n, 4) if n else None,
            "shard_median_latency_seconds": [s.get("median_ranking_latency_seconds") for _, s in per],
            "note": "Unsupervised rank movement only; not a relevance-quality metric.",
        }

    missing = expected_topics - len(seen)
    if missing < 0:
        raise SystemExit(json.dumps({"status": "MERGE_REFUSED", "error": "more unique topics than expected",
                                     "expected_topics": expected_topics, "actual_topics": len(seen)}, indent=2))
    if suite_ids is not None and missing_ids:
        raise SystemExit(json.dumps({"status": "MERGE_REFUSED", "missing_topic_ids": missing_ids}, indent=2))
    merged = {key: value for key, value in reference.items()
              if key not in SUM_FIELDS + ("run_id", "topic_ids", "topic_offset", "systems", "runtime_seconds",
                                          "stored_candidates")}
    merged.update({key: sum(int(r.get(key, 0) or 0) for _, r in shards) for key in SUM_FIELDS})
    merged.update({
        "status": "AWAITING_BLIND_HUMAN_ADJUDICATION" if missing == 0 else "INCOMPLETE_TOPIC_COVERAGE",
        "missing_topic_count": missing,
        "systems": systems,
        "shards": [{"run_id": r.get("run_id"), "topic_offset": r.get("topic_offset"),
                    "topic_count": r.get("topic_count"), "runtime_seconds": r.get("runtime_seconds"),
                    "provider_errors_total": r.get("provider_errors_total"),
                    "stored_candidates": r.get("stored_candidates")} for _, r in shards],
        "max_shard_runtime_seconds": max(float(r.get("runtime_seconds", 0) or 0) for _, r in shards),
        "median_shard_runtime_seconds": statistics.median(float(r.get("runtime_seconds", 0) or 0) for _, r in shards),
    })
    (out / "report.json").write_text(json.dumps(merged, indent=2), encoding="utf-8")
    return merged


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("shards_dir", type=Path)
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--expected-topics", type=int, default=100)
    parser.add_argument("--topic-suite", type=Path,
                        help="Frozen topic-suite CSV used to validate each shard's exact offset and topic IDs")
    args = parser.parse_args()
    merged = merge(args.shards_dir, args.out_dir, args.expected_topics, args.topic_suite)
    print(json.dumps({k: merged[k] for k in ("status", "topic_count", "missing_topic_count",
                                              "topics_with_candidates", "provider_errors_total",
                                              "raw_provider_candidate_records",
                                              "unique_topic_candidate_records",
                                              "blind_pooled_candidate_count")}, indent=2))


if __name__ == "__main__":
    main()
