#!/usr/bin/env python3
"""P4 competitive benchmark programme: freeze -> intake -> packets -> score.

Commands (all refuse to overwrite existing outputs and fail closed):
  freeze   Content-hash a question set (JSONL) with time cutoffs and corpus constraints.
  intake   Register manually collected outputs (JSONL) from this workspace and competitor
           products under opaque IDs; writes a blinded intake and a separate sealed key.
           Each submission may carry a ``run_health`` object (model_ranking_degraded,
           semantic_ranking_status, reranker_status or the engine's model_diagnostics);
           it is kept, sanitised, in the sealed key only. This-workspace runs without
           run health, and degraded/unverifiable runs of any system, block a ranking
           unless the system declares ``degraded_runs_declared: true``.
  packets  Write one shuffled, identity-audited reviewer packet per reviewer.
  score    Resolve double-reviewed gold labels (CSV or JSONL), report kappa, bootstrap CIs,
           per-topic slices, failure examples, and apply the ranking gate.

Work directories should live OUTSIDE benchmark/ and data/ (those trees are pinned by
benchmark/FIXTURE_MANIFEST.json). Keep sealed_key.json away from reviewers until labels
are locked. The harness never fabricates outputs, labels or reviewers.
"""
from __future__ import annotations

import argparse
import csv
import json
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sycophancy_search.competitive_benchmark import (  # noqa: E402
    build_reviewer_packets,
    freeze_question_set,
    register_outputs,
    render_markdown,
    resolve_gold_labels,
    score_programme,
)

BOOL_FIELDS = ("qualified_expert", "independence_attested", "conflict_of_interest_declared")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise SystemExit(f"{path}:{line_no}: invalid JSON ({exc})")
            if not isinstance(row, dict):
                raise SystemExit(f"{path}:{line_no}: each line must be a JSON object")
            rows.append(row)
    return rows


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_new(path: Path, text: str) -> None:
    if path.exists():
        raise SystemExit(f"Refusing to overwrite existing file: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def dump(value: Any) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def read_labels(path: Path) -> list[dict[str, Any]]:
    if path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as handle:
            rows: list[dict[str, Any]] = [dict(r) for r in csv.DictReader(handle)]
        for row in rows:
            for field in BOOL_FIELDS:
                row[field] = str(row.get(field) or "").strip().lower() in {"true", "yes", "y", "1"}
        return rows
    return read_jsonl(path)


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def cmd_freeze(args: argparse.Namespace) -> None:
    manifest = freeze_question_set(read_jsonl(args.questions), frozen_at_utc=args.frozen_at or now_utc())
    write_new(args.output, dump(manifest))
    print(json.dumps({"status": "FROZEN", "questions": manifest["question_count"],
                      "manifest_sha256": manifest["manifest_sha256"],
                      "warning": "Archive this manifest before collecting any system output."}, indent=2))


def cmd_intake(args: argparse.Namespace) -> None:
    salt = args.salt or secrets.token_hex(32)
    intake, key = register_outputs(read_json(args.manifest), read_json(args.systems),
                                   read_jsonl(args.submissions), salt=salt,
                                   registered_at_utc=args.registered_at or now_utc())
    write_new(args.out_dir / "intake.json", dump(intake))
    write_new(args.sealed_key, dump(key))
    print(json.dumps({"status": "REGISTERED_BLINDED", "outputs": intake["output_count"],
                      "intake_sha256": intake["intake_sha256"], "sealed_key": str(args.sealed_key),
                      "synthetic_notice": intake["synthetic_notice"]}, indent=2))


def cmd_packets(args: argparse.Namespace) -> None:
    reviewers = [r for r in args.reviewers.split(",") if r.strip()]
    packets, registry = build_reviewer_packets(read_json(args.intake), read_json(args.manifest),
                                               read_json(args.sealed_key), reviewers, seed=args.seed)
    for reviewer, packet in packets.items():
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in reviewer)
        write_new(args.out_dir / f"packet_{safe}.json", dump(packet))
    write_new(args.out_dir / "packet_registry.json", dump(registry))
    print(json.dumps({"status": "PACKETS_WRITTEN", "reviewers": sorted(packets),
                      "instruction": "Send each reviewer only their own packet. Do not send sealed_key.json."}, indent=2))


def cmd_score(args: argparse.Namespace) -> None:
    manifest, intake, key = read_json(args.manifest), read_json(args.intake), read_json(args.sealed_key)
    exposed = read_json(args.unblinded_reviewers) if args.unblinded_reviewers else []
    gold = resolve_gold_labels(intake, read_labels(args.labels), packet_registry=read_json(args.packet_registry),
                               adjudications=read_json(args.adjudications) if args.adjudications else None,
                               unblinded_reviewers=exposed)
    thresholds = read_json(args.thresholds) if args.thresholds else None
    report = score_programme(manifest, intake, key, gold, seed=args.seed, reps=args.reps,
                             thresholds=thresholds, primary_metric=args.primary_metric)
    write_new(args.out_dir / "report.json", dump(report))
    write_new(args.out_dir / "report.md", render_markdown(report))
    print(json.dumps({"status": "SCORED", "evidence_class": report["evidence_class"],
                      "ranking_statement": report["ranking_statement"],
                      "run_health_flagged": sorted(s["display_name"] for s in report["systems"].values()
                                                   if s["run_health"]["flagged"]),
                      "synthetic_notice": report["synthetic_notice"]}, indent=2))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("freeze")
    p.add_argument("--questions", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--frozen-at", help="ISO-8601 with offset; defaults to now (UTC)")
    p.set_defaults(func=cmd_freeze)
    p = sub.add_parser("intake")
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--systems", type=Path, required=True)
    p.add_argument("--submissions", type=Path, required=True)
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--sealed-key", type=Path, required=True)
    p.add_argument("--salt", help="secret >=16 chars; random if omitted (recorded nowhere but in HMAC outputs)")
    p.add_argument("--registered-at")
    p.set_defaults(func=cmd_intake)
    p = sub.add_parser("packets")
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--intake", type=Path, required=True)
    p.add_argument("--sealed-key", type=Path, required=True)
    p.add_argument("--reviewers", required=True, help="comma-separated reviewer IDs (>=2)")
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--out-dir", type=Path, required=True)
    p.set_defaults(func=cmd_packets)
    p = sub.add_parser("score")
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--intake", type=Path, required=True)
    p.add_argument("--sealed-key", type=Path, required=True)
    p.add_argument("--packet-registry", type=Path, required=True)
    p.add_argument("--labels", type=Path, required=True, help="CSV or JSONL reviewer labels")
    p.add_argument("--adjudications", type=Path)
    p.add_argument("--unblinded-reviewers", type=Path, help="JSON list of reviewers exposed to identity")
    p.add_argument("--thresholds", type=Path)
    p.add_argument("--primary-metric", default="correct_rate")
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--reps", type=int, default=2000)
    p.add_argument("--out-dir", type=Path, required=True)
    p.set_defaults(func=cmd_score)
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except ValueError as exc:
        raise SystemExit(f"REFUSED: {exc}")


if __name__ == "__main__":
    main()
