#!/usr/bin/env python3
"""Build blinded multi-LLM judge packets and aggregate independent scores.

This is an evaluation harness, not a model caller. Candidate outputs are produced by
each system against the same frozen cases, then ChatGPT, Claude and Gemini judge
blindly. A model must not judge its own candidate output. All judge responses are
imported as JSONL; no API credentials or paid calls are introduced here.

Input JSONL schema per row:
{"case_id":"...","task":"causal_evidence|contradiction","source_bundle":{...},
 "proposition":{...},"candidates":{"formidable":{...},"chatgpt":{...},"claude":{...},"gemini":{...}}}
Judge response JSONL schema:
{"case_id":"...","judge":"chatgpt|claude|gemini","candidate_alias":"system_A",
 "scores":{"evidence_alignment":1,"direction_correctness":1,"context_handling":1,
 "contradiction_reasoning":1,"provenance":1,"calibration":1},
 "critical_errors":[],"strengths":[],"failure_modes":[],"pairing_hypotheses":[],"rationale":"..."}

Commands:
  packets --submissions candidate_outputs.jsonl --out-dir work/packets --seed 20261217
  score --manifest work/packets/manifest.json --key work/packets/sealed_key.json
        --judgements work/judgements.jsonl --out work/report.json

The sealed key must not be provided to judges. Candidate labels are randomised per case
and judge. Self-judging is excluded. Reports label these results LLM-JUDGED, never
human gold or expert adjudication.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

JUDGES = ("chatgpt", "claude", "gemini")
SCORE_FIELDS = ("evidence_alignment", "direction_correctness", "context_handling",
                "contradiction_reasoning", "provenance", "calibration", "contradiction_reasoning")
REQUIRED = ("evidence_alignment", "direction_correctness", "context_handling", "contradiction_reasoning", "provenance", "calibration")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{n}: invalid JSON: {exc}") from exc
        if not isinstance(row, dict):
            raise ValueError(f"{path}:{n}: expected object")
        rows.append(row)
    return rows


def write_new(path: Path, value: Any) -> None:
    if path.exists():
        raise FileExistsError(f"refusing to overwrite {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


def canonical_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def validate_submissions(rows: list[dict[str, Any]]) -> None:
    ids = [str(r.get("case_id", "")) for r in rows]
    if not ids or any(not x for x in ids) or len(ids) != len(set(ids)):
        raise ValueError("case_id values must be non-empty and unique")
    for row in rows:
        if row.get("task") not in {"causal_evidence", "contradiction"}:
            raise ValueError(f"{row['case_id']}: unsupported task")
        candidates = row.get("candidates")
        if not isinstance(candidates, dict) or "formidable" not in candidates:
            raise ValueError(f"{row['case_id']}: candidates must include formidable")
        if len(candidates) < 2:
            raise ValueError(f"{row['case_id']}: at least two candidate systems required")
        if not row.get("source_bundle") or not row.get("proposition"):
            raise ValueError(f"{row['case_id']}: source_bundle and proposition are required")


def build_packets(rows: list[dict[str, Any]], seed: int) -> tuple[dict[str, Any], dict[str, Any], dict[str, list[dict[str, Any]]]]:
    validate_submissions(rows)
    rng = random.Random(seed)
    manifest_cases, sealed, packets = [], {}, {j: [] for j in JUDGES}
    for row in rows:
        case_id = str(row["case_id"])
        candidates = row["candidates"]
        manifest_cases.append({"case_id": case_id, "task": row["task"]})
        sealed[case_id] = {}
        for judge in JUDGES:
            eligible = [(name, output) for name, output in candidates.items() if name.lower() != judge]
            rng.shuffle(eligible)
            alias_map = {}
            judge_candidates = {}
            for idx, (name, output) in enumerate(eligible):
                alias = f"system_{chr(65 + idx)}"
                alias_map[alias] = name
                judge_candidates[alias] = output
            sealed[case_id][judge] = alias_map
            packets[judge].append({
                "case_id": case_id,
                "task": row["task"],
                "proposition": row["proposition"],
                "source_bundle": row["source_bundle"],
                "candidates": judge_candidates,
                "judge_instructions": (
                    "Evaluate each anonymised candidate independently against the source bundle and proposition. "
                    "Do not reward eloquence. Penalise unsupported causal upgrades, wrong direction, missed true "
                    "contradictions, false contradictions, cohort double counting, fabricated citations and failure "
                    "to abstain. Return one JSON object per candidate using the supplied rubric schema."
                )
            })
    manifest = {"schema": "formidable.llm-judge-manifest.v1", "evidence_class": "LLM_JUDGED",
                "created_at_utc": datetime.now(timezone.utc).isoformat(), "seed": seed,
                "judge_models": list(JUDGES), "candidate_names": sorted({k for r in rows for k in r["candidates"]}),
                "case_count": len(rows), "cases": manifest_cases,
                "submissions_sha256": canonical_hash(rows),
                "self_judging": "excluded: each judge never scores the candidate with its own provider name",
                "warning": "Not human gold, not expert adjudication, and not a claim of clinical/scientific truth."}
    return manifest, {"schema": "formidable.llm-judge-sealed-key.v1", "mapping": sealed}, packets


def validate_judgement(row: dict[str, Any], key: dict[str, Any]) -> tuple[str, str]:
    case_id, judge, alias = str(row.get("case_id", "")), str(row.get("judge", "")).lower(), str(row.get("candidate_alias", ""))
    if judge not in JUDGES or case_id not in key["mapping"]:
        raise ValueError(f"unknown judge or case: {case_id}/{judge}")
    target = key["mapping"][case_id].get(judge, {}).get(alias)
    if not target:
        raise ValueError(f"{case_id}/{judge}: unknown alias or attempted self-judging")
    scores = row.get("scores")
    if not isinstance(scores, dict):
        raise ValueError(f"{case_id}/{alias}: scores must be an object")
    for field in REQUIRED:
        value = scores.get(field)
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 5:
            raise ValueError(f"{case_id}/{alias}: {field} must be integer 1..5")
    if "contradiction_reasoning" in scores:
        value = scores["contradiction_reasoning"]
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 5:
            raise ValueError("contradiction_reasoning must be integer 1..5")
    for field in ("critical_errors", "strengths", "failure_modes", "pairing_hypotheses"):
        if not isinstance(row.get(field, []), list):
            raise ValueError(f"{field} must be a list")
    return target, judge


def score_report(manifest: dict[str, Any], key: dict[str, Any], judgements: list[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    seen = set()
    for row in judgements:
        target, judge = validate_judgement(row, key)
        token = (row["case_id"], target, judge)
        if token in seen:
            raise ValueError(f"duplicate judgement: {token}")
        seen.add(token)
        grouped[(row["case_id"], target)].append(row)
    candidate_names = manifest["candidate_names"]
    by_candidate: dict[str, list[dict[str, Any]]] = defaultdict(list)
    failure_counts, strength_counts, pairing_counts = Counter(), Counter(), Counter()
    missing = []
    for case in manifest["cases"]:
        for candidate in candidate_names:
            rows = grouped.get((case["case_id"], candidate), [])
            if len(rows) < 2:
                missing.append({"case_id": case["case_id"], "candidate": candidate, "judges_received": len(rows)})
                continue
            dims = {}
            for field in SCORE_FIELDS:
                vals = [r["scores"][field] for r in rows if field in r.get("scores", {})]
                if vals:
                    dims[field] = round(sum(vals) / len(vals), 3)
            critical = [x for r in rows for x in r.get("critical_errors", [])]
            strengths = [x for r in rows for x in r.get("strengths", [])]
            failures = [x for r in rows for x in r.get("failure_modes", [])]
            pairings = [x for r in rows for x in r.get("pairing_hypotheses", [])]
            for x in critical: failure_counts[str(x)] += 1
            for x in strengths: strength_counts[str(x)] += 1
            for x in pairings: pairing_counts[str(x)] += 1
            composite_fields = [x for x in REQUIRED if x in dims]
            composite = round(sum(dims[x] for x in composite_fields) / len(composite_fields), 3) if composite_fields else None
            by_candidate[candidate].append({"case_id": case["case_id"], "task": case["task"], "scores": dims,
                                            "composite_1_to_5": composite, "judge_count": len(rows),
                                            "critical_errors": critical, "strengths": strengths,
                                            "failure_modes": failures, "pairing_hypotheses": pairings})
    summary = {}
    for candidate, rows in by_candidate.items():
        complete = [r for r in rows if r["composite_1_to_5"] is not None]
        summary[candidate] = {
            "cases_scored": len(complete),
            "mean_composite_1_to_5": round(sum(r["composite_1_to_5"] for r in complete) / len(complete), 3) if complete else None,
            "mean_by_task": {task: round(sum(r["composite_1_to_5"] for r in complete if r["task"] == task) /
                                         max(1, sum(r["task"] == task for r in complete)), 3)
                             for task in ("causal_evidence", "contradiction")},
            "dimension_means": {field: round(sum(r["scores"][field] for r in complete if field in r["scores"]) /
                                               max(1, sum(field in r["scores"] for r in complete)), 3)
                                for field in SCORE_FIELDS},
            "critical_error_count": sum(len(r["critical_errors"]) for r in complete)}
    return {"schema": "formidable.llm-judge-report.v1", "evidence_class": "LLM_JUDGED",
            "manifest_sha256": canonical_hash(manifest), "judgements_received": len(judgements),
            "summary": summary, "failure_taxonomy": failure_counts.most_common(),
            "strength_taxonomy": strength_counts.most_common(), "pairing_hypotheses": pairing_counts.most_common(),
            "case_results": {k: v for k, v in by_candidate.items()}, "incomplete_candidate_cases": missing,
            "limitations": ["LLM judges can share correlated biases and may prefer fluent explanations.",
                            "Candidate systems are blinded but may be inferable from output style.",
                            "At least two non-self judges are required per candidate; three are preferred.",
                            "Scores are comparative evaluation signals, not expert gold or scientific truth.",
                            "Do not compare across different case manifests or source cutoffs."]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("packets")
    p.add_argument("--submissions", type=Path, required=True)
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--seed", type=int, default=20261217)
    s = sub.add_parser("score")
    s.add_argument("--manifest", type=Path, required=True)
    s.add_argument("--key", type=Path, required=True)
    s.add_argument("--judgements", type=Path, required=True)
    s.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "packets":
        rows = read_jsonl(args.submissions)
        manifest, key, packets = build_packets(rows, args.seed)
        args.out_dir.mkdir(parents=True, exist_ok=True)
        write_new(args.out_dir / "manifest.json", manifest)
        write_new(args.out_dir / "sealed_key.json", key)
        for judge, packet in packets.items():
            write_new(args.out_dir / f"{judge}_packet.json", packet)
        print(json.dumps({"status": "PACKETS_BUILT", "cases": len(rows), "judges": list(JUDGES),
                          "manifest_sha256": canonical_hash(manifest),
                          "warning": "Keep sealed_key.json private; send only the relevant judge packet."}, indent=2))
    else:
        manifest, key = json.loads(args.manifest.read_text()), json.loads(args.key.read_text())
        report = score_report(manifest, key, read_jsonl(args.judgements))
        write_new(args.out, report)
        print(json.dumps({"status": "SCORED", "judgements": report["judgements_received"],
                          "summary": report["summary"], "incomplete": len(report["incomplete_candidate_cases"])}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
