#!/usr/bin/env python3
"""End-to-end runner for the LLM-adjudication benchmark. No model API is called from here.

  freeze        cases -> frozen manifest
  run-local     Formidable and the keyword baseline on every runnable case
  export        identical prompts for an external candidate (chatgpt, claude, gemini) to answer
  import        an external candidate's raw answers; cases without an answer are BLOCKED_EXTERNAL_ACCESS
  packets       blinded judge packets from all captured answers (#241 harness)
  report        answer-key scores, LLM-panel scores (if judgements exist), coverage and gates

Every stage writes new files and refuses to overwrite, so a run directory is an immutable record.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import adjudication_cases as ac  # noqa: E402
import llm_judge_causal_contradiction as judge  # noqa: E402

EXTERNAL = ("chatgpt", "claude", "gemini")


def _commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ac.ROOT, check=True).stdout.strip()
    except Exception:
        return "unknown"


def _write(path: Path, value: Any) -> None:
    if path.exists():
        raise FileExistsError(f"refusing to overwrite {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".jsonl":
        path.write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in value), encoding="utf-8")
    elif isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def load(args) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    cases = ac.load_cases(args.cases)
    manifest = json.loads(args.manifest.read_text()) if getattr(args, "manifest", None) and args.manifest.exists() else None
    if manifest:
        changed = ac.check_frozen(manifest, cases)
        if changed:
            raise SystemExit(f"cases changed since the manifest was frozen: {changed[:10]}")
    return cases, manifest


def cmd_freeze(args) -> None:
    cases = ac.load_cases(args.cases)
    _write(args.manifest, ac.freeze_manifest(cases, name=args.name))
    print(f"frozen {len(cases)} cases -> {args.manifest}")


def cmd_run_local(args) -> None:
    import formidable_candidate as fc
    cases, _ = load(args)
    for name in args.candidates:
        recs = fc.run_candidate(name, cases, commit=_commit())
        _write(args.run / "candidates" / f"{name}.jsonl", recs)
        print(name, sum(r["status"] == "ok" for r in recs), "ok of", len(recs))


def cmd_export(args) -> None:
    cases, manifest = load(args)
    rows = [{"case_id": c["case_id"], "prompt": ac.candidate_prompt(c), "prompt_version": ac.PROMPT_VERSION}
            for c in cases if ac.runnable(c)[0]]
    _write(args.run / "external" / f"{args.candidate}_prompts.jsonl", rows)
    _write(args.run / "external" / f"{args.candidate}_HOWTO.md",
           f"# Candidate prompts for {args.candidate}\n\nPaste each `prompt` into a NEW conversation (no memory, no other cases, "
           "no browsing), copy the full reply unchanged, and save one JSON line per case:\n\n"
           '`{"case_id": "...", "raw_output": "<the whole reply>", "model": "<product name>", "model_version": "<as shown>", '
           '"started_utc": "<time>"}`\n\nThen run `python benchmark/adjudication_run.py import --candidate '
           f"{args.candidate} --answers <file>`. Cases without a line are recorded as BLOCKED_EXTERNAL_ACCESS.\n")
    print(f"{len(rows)} prompts for {args.candidate}")


def cmd_import(args) -> None:
    cases, _ = load(args)
    answers = {r["case_id"]: r for r in ac.read_jsonl(args.answers)} if args.answers else {}
    recs = []
    for c in cases:
        if not ac.runnable(c)[0]:
            continue
        a = answers.get(c["case_id"])
        if a is None:
            recs.append(ac.capture_record(c, args.candidate, "", model=args.candidate, status="BLOCKED_EXTERNAL_ACCESS",
                                          error="no answer supplied"))
        else:
            recs.append(ac.capture_record(c, args.candidate, a["raw_output"], model=a.get("model", args.candidate),
                                          model_version=a.get("model_version", "unknown"), started_utc=a.get("started_utc", ""),
                                          environment=a.get("environment", "subscription interface")))
    _write(args.run / "candidates" / f"{args.candidate}.jsonl", recs)
    print(args.candidate, sum(r["status"] == "ok" for r in recs), "answered,",
          sum(r["status"] != "ok" for r in recs), "blocked")


def _records(run: Path) -> list[dict[str, Any]]:
    return [r for p in sorted((run / "candidates").glob("*.jsonl")) for r in ac.read_jsonl(p)]


def cmd_packets(args) -> None:
    cases, _ = load(args)
    by_case = {c["case_id"]: c for c in cases}
    grouped: dict[str, dict[str, Any]] = {}
    for r in _records(args.run):
        if r["status"] != "ok" or r["candidate"] == "keyword_baseline" and not args.include_baseline:
            continue
        out = r["structured_output"] if r["structured_output"] is not None else {"unparsed_answer": r["raw_output"]}
        grouped.setdefault(r["case_id"], {})[r["candidate"]] = out
    subs = []
    for cid, cands in sorted(grouped.items()):
        if "formidable" not in cands or len(cands) < 2:
            continue
        ci = ac.candidate_input(by_case[cid])
        subs.append({"case_id": cid, "task": "causal_evidence" if ci["track"] == "causal" else "contradiction",
                     "proposition": ci["proposition"], "source_bundle": {"question": ci["question"], "sources": ci["sources"]},
                     "candidates": cands})
    manifest, key, packets = judge.build_packets(subs, args.seed)
    out = args.run / "judging"
    _write(out / "manifest.json", manifest)
    _write(out / "SEALED_KEY_DO_NOT_SEND.json", key)
    for j, p in packets.items():
        _write(out / f"{j}_packet.json", p)
    print(f"{len(subs)} cases packed for {list(packets)}")


def cmd_report(args) -> None:
    cases, manifest = load(args)
    recs = _records(args.run)
    constructed = ac.score_constructed(cases, [r for r in recs if r["status"] == "ok"])
    status = {}
    for r in recs:
        status.setdefault(r["candidate"], {}).setdefault(r["status"], 0)
        status[r["candidate"]][r["status"]] += 1
    panel = None
    jdir = args.run / "judging"
    if (jdir / "judgements.jsonl").exists():
        panel = judge.score_report(json.loads((jdir / "manifest.json").read_text()),
                                   json.loads((jdir / "SEALED_KEY_DO_NOT_SEND.json").read_text()),
                                   judge.read_jsonl(jdir / "judgements.jsonl"))
    report = {"schema": "formidable.adjudication-report.v1", "commit": _commit(),
              "manifest_sha256": (manifest or {}).get("manifest_sha256"), "candidate_run_status": status,
              "constructed_key": constructed,
              "gates_measurable_from_key": {c: ac.gates(constructed, c) for c in constructed["candidates"]},
              "llm_panel": panel or {"status": "NOT_RUN", "reason": "no judgements.jsonl in the run directory"},
              "tracks_kept_separate": "CONSTRUCTED_KEY and LLM_JUDGED scores are reported separately and never combined."}
    _write(args.run / "report.json", report)
    print(json.dumps({"candidate_run_status": status,
                      "constructed": {c: {k: v["rate"] for k, v in m["metrics"].items() if "|" not in k}
                                      for c, m in constructed["candidates"].items()},
                      "panel": (panel or {}).get("status", "NOT_RUN")}, indent=1))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", type=Path, nargs="+", default=[ac.CASES_DIR / "synthetic_cases.v1.jsonl", ac.CASES_DIR / "real_literature_pairs.v1.jsonl"])
    ap.add_argument("--manifest", type=Path, default=ac.CASES_DIR / "manifest.v1.json")
    ap.add_argument("--run", type=Path, default=Path("benchmark_runs/adjudication"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze"); f.add_argument("--name", default="adjudication-v1")
    r = sub.add_parser("run-local"); r.add_argument("--candidates", nargs="+", default=["formidable", "keyword_baseline"])
    e = sub.add_parser("export"); e.add_argument("--candidate", choices=EXTERNAL, required=True)
    i = sub.add_parser("import"); i.add_argument("--candidate", choices=EXTERNAL, required=True); i.add_argument("--answers", type=Path)
    p = sub.add_parser("packets"); p.add_argument("--seed", type=int, default=20261217); p.add_argument("--include-baseline", action="store_true")
    sub.add_parser("report")
    args = ap.parse_args(argv)
    {"freeze": cmd_freeze, "run-local": cmd_run_local, "export": cmd_export, "import": cmd_import,
     "packets": cmd_packets, "report": cmd_report}[args.cmd](args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
