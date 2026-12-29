#!/usr/bin/env python3
"""Synthetic development cases for every stream: energy, AI, medicine and other.

All streams use the same 12 families, so their scores can be compared. Template cases are for debugging only.

    python scripts/causal_stream_cases.py OUT.jsonl
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import causal_energy_cases as ec  # noqa: E402

# domain -> (id prefix, topics as (exposure, comparator, outcome, population, unit), words for the templates)
STREAMS = {
    "ai": ("AI", [
        ("retrieval augmentation", "no retrieval", "factual error rate", "question-answering tasks", "tasks"),
        ("an AI code assistant", "no assistant", "task completion time", "software developers", "developers"),
        ("mixed-precision training", "full-precision training", "peak memory use", "training jobs", "jobs"),
        ("prompt caching", "no caching", "response latency", "chat requests", "requests"),
    ], {"measured": "Logged", "strata": "task length", "g1": "short tasks", "g2": "long tasks"}),
    "medicine": ("MD", [
        ("a statin", "placebo", "LDL cholesterol", "adults with high cholesterol", "adults"),
        ("supervised exercise", "usual care", "systolic blood pressure", "adults with hypertension", "adults"),
        ("text message reminders", "no reminder", "missed appointments", "outpatients", "patients"),
        ("a surgical checklist", "usual practice", "surgical complications", "surgical patients", "patients"),
    ], {"measured": "Recorded", "strata": "age", "g1": "younger patients", "g2": "older patients"}),
    "other": ("OT", [
        ("smaller class sizes", "standard class sizes", "student absence", "primary school pupils", "classes"),
        ("drip irrigation", "flood irrigation", "water use", "vegetable farms", "farms"),
        ("payment reminders", "no reminder", "late payments", "small business borrowers", "borrowers"),
        ("speed cameras", "no cameras", "road collisions", "urban road segments", "segments"),
    ], {"measured": "Recorded", "strata": "site size", "g1": "small sites", "g2": "large sites"}),
}


def cases() -> list[dict]:
    out = ec.cases()
    for domain, (prefix, topics, words) in STREAMS.items():
        out += ec.cases(domain, prefix, topics, words)
    return out


if __name__ == "__main__":
    rows = cases()
    with open(sys.argv[1], "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps(c) + "\n" for c in rows)
    print(f"wrote {len(rows)} cases")
