#!/usr/bin/env python3
"""Starting setup: a model's verdict, cross-checked by the rule adjudicator, scored for the batch gate.

A SUPPORTED or REFUTED answer stands only when the rules, reading the same sources, reach the same verdict.
Otherwise it becomes INSUFFICIENT_EVIDENCE. The check can only withhold a verdict, never create or raise one.
The rules run with strict=False: this is a benchmark setup and changes no safeguard in the app.

    python scripts/causal_start_setup.py --cases C.jsonl --answers claude.jsonl --out DIR
    python scripts/causal_start_setup.py --cases C.jsonl --ollama qwen2.5:7b-instruct --out DIR

Writes DIR/model_alone.jsonl and DIR/paired.jsonl; compare them with scripts/causal_batch_gate.py.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "benchmark")]

import adjudication_cases as ac  # noqa: E402
from sycophancy_search import structured_adjudication as sad  # noqa: E402

FIRM = ("SUPPORTED", "REFUTED")


def cross_check(case: Mapping[str, Any], answer: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(answer)
    if out.get("causal_status") not in FIRM:
        return out
    rules = sad.adjudicate(case["proposition"], case["sources"], track=case["track"], strict=False)
    if rules["causal_status"] != out["causal_status"]:
        out.update(causal_status="INSUFFICIENT_EVIDENCE", direction="unclear")
    return out


def row(case: Mapping[str, Any], answer: Mapping[str, Any] | None) -> dict[str, Any]:
    """One line in the gate's format. A missing or unreadable answer counts as wrong."""
    base = {"case_id": case["case_id"], "family": case["family"], "domain": case.get("domain", "unknown")}
    if not answer:
        return {**base, "correct": False, "critical": [], "answered": False}
    errors = ac.key_errors(case, answer, ac.provenance_check(case, answer))
    return {**base, "correct": answer.get("causal_status") == case["expected"]["causal_status"],
            "critical": errors, "answered": True}


def ollama_answers(cases: list[dict[str, Any]], model: str, client: Any = None) -> dict[str, dict | None]:
    if client is None:
        from sycophancy_search.local_chat_client import DEFAULT_URL, LocalChatClient
        client = LocalChatClient(DEFAULT_URL, model)
        if not client.available():
            raise SystemExit(f"Ollama is not running or has no model named {model}")
    out: dict[str, dict | None] = {}
    for case in cases:
        try:
            out[case["case_id"]] = ac.parse_candidate_output(
                client.chat([{"role": "user", "content": ac.candidate_prompt(case)}]))
        except Exception as exc:  # one failed case must not lose the run
            print(f"{case['case_id']}: {type(exc).__name__}: {exc}", file=sys.stderr)
            out[case["case_id"]] = None
    return out


def saved_answers(path: Path) -> dict[str, dict | None]:
    return {r["case_id"]: ac.parse_candidate_output(r.get("raw_output") or "") for r in ac.read_jsonl(path)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases", type=Path, nargs="+", required=True)
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--answers", type=Path, help="candidate records from adjudication_run.py")
    source.add_argument("--ollama", help="local model name")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    cases = ac.load_cases(args.cases)
    answers = saved_answers(args.answers) if args.answers else ollama_answers(cases, args.ollama)
    args.out.mkdir(parents=True, exist_ok=True)
    for name, check in (("model_alone", False), ("paired", True)):
        rows = [row(c, cross_check(c, a) if check and a else a)
                for c in cases for a in [answers.get(c["case_id"])]]
        (args.out / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        print(f"{name}: {sum(r['correct'] for r in rows)}/{len(rows)} correct, "
              f"{sum(len(r['critical']) for r in rows)} critical errors, "
              f"{sum(not r['answered'] for r in rows)} unanswered")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
