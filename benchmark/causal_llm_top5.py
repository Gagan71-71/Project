"""Run the two-stage causal pipeline (causal_llm_pipeline) on a questions file kept outside the repo.

    python benchmark/causal_llm_top5.py QUESTIONS.json OUT.json --engine claude-code [--cache C.jsonl]
    python benchmark/causal_llm_top5.py QUESTIONS.json OUT.json --engine replay --cache C.jsonl --pending DIR

QUESTIONS.json: a list of {"qid", "question", "proposition", "papers": [{"pmid", "title", "abstract", "design",
"publication_types", "publication_date"}], optional "registry": [ClinicalTrials.gov records, API v2 or connector
shape], "patient": {"age", "sex", "egfr"}, "as_of": "YYYY-MM-DD"}. Article text is never stored in the repo. With --engine replay a call
that has no recorded answer writes its prompt to --pending and that question is reported as pending.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search import causal_llm_pipeline as clp  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("questions")
    ap.add_argument("out")
    ap.add_argument("--engine", choices=["claude-code", "replay"], required=True)
    ap.add_argument("--cache")
    ap.add_argument("--pending")
    ap.add_argument("--top-k", type=int, default=5)
    a = ap.parse_args(argv)
    if a.engine == "claude-code":
        from sycophancy_search.claude_code_client import ClaudeCodeClient
        client = ClaudeCodeClient(cache_path=a.cache)
    else:
        client = clp.ReplayClient(a.cache, pending_dir=a.pending)
    out = {}
    for q in json.loads(Path(a.questions).read_text(encoding="utf-8")):
        try:
            out[q["qid"]] = clp.run(q["papers"], q["question"], q["proposition"], client, top_k=a.top_k,
                                    registry=q.get("registry"), patient=q.get("patient"), as_of=q.get("as_of"))
        except clp.PendingLLMCall as exc:
            out[q["qid"]] = {"pending": str(exc)}
    Path(a.out).write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: v.get("final_verdict", v) for k, v in out.items()}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
