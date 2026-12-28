"""Score ai_appraisal on labelled cases. Run: PYTHONPATH=src python benchmark/ai_appraisal/evaluate.py [cases.json]"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from sycophancy_search.ai_appraisal import appraise


def score(client, cases) -> dict:
    counts = {"caught": 0, "missed": 0, "false_alarm": 0, "correct_clear": 0, "not_checked": 0}
    mistakes = []
    for case in cases:
        found = appraise(client, case["pages"], case["question"])["findings"]
        for concern, flawed in case["flawed"].items():
            row = found[concern]
            if row["severity"] == "not_checked":
                kind = "not_checked"
            elif flawed:
                kind = "caught" if row["flag"] else "missed"
            else:
                kind = "false_alarm" if row["flag"] else "correct_clear"
            counts[kind] += 1
            if kind in ("missed", "false_alarm", "not_checked"):
                mistakes.append(f"{case['id']} / {concern}: {kind}")
    flawed_total = sum(sum(c["flawed"].values()) for c in cases)
    flagged = counts["caught"] + counts["false_alarm"]
    return {**counts,
            "recall": round(counts["caught"] / flawed_total, 2) if flawed_total else None,
            "precision": round(counts["caught"] / flagged, 2) if flagged else None,
            "mistakes": mistakes}


if __name__ == "__main__":
    from sycophancy_search.full_paper_analysis import model_client

    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("synthetic_cases.json")
    print(json.dumps(score(model_client(), json.loads(path.read_text(encoding="utf-8"))["cases"]), indent=2))
