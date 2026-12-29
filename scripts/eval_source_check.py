#!/usr/bin/env python3
"""Score Source check on labelled sentences, with the rules alone and with Claude.

Needs your Claude Code login (it spends a few calls of your plan):
    python scripts/eval_source_check.py
    python scripts/eval_source_check.py --rules-only

The sentences are made up. A good score here is not proof of accuracy on real papers.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sycophancy_search import deliverables as dv  # noqa: E402
from sycophancy_search import source_check as sc  # noqa: E402

# (name, source, draft sentence, should it be flagged)
CASES = [
    ("swapped result", "Comprehension was higher on paper than on screens.",
     "Comprehension was higher on screens than on paper.", True),
    ("inverse wording", "Model A was slower than Model B.", "Model B was faster than Model A.", False),
    ("wrong measure", "The false positive rate reached 8 percent while the miss rate reached 30 percent.",
     "The miss rate reached 8 percent.", True),
    ("old as current", "A 2015 survey counted forty tools.", "There are now forty tools.", True),
    ("wider claim", "The patch blocked the attack on Linux servers.", "The patch blocks the attack on any system.", True),
    ("opposite", "Users found the interface confusing.", "Users found the interface intuitive.", True),
    ("cause from link", "Exercise correlated with better mood.", "Exercise lifts mood.", True),
    ("paraphrase", "Error rates fell after calibration.", "Calibration was followed by fewer errors.", False),
    ("number format", "The study enrolled 1,200 participants.", "The study enrolled 1200 participants.", False),
    ("fraction", "Three quarters of attacks were detected.", "75 percent of attacks were detected.", False),
    ("hedge", "Compression could weaken the signal.", "Compression might weaken the signal.", False),
    ("limit left out", "The tool worked, but only on uncompressed files.", "The tool worked.", True),
    ("cherry pick", "Scores improved in one of six tests and were flat in the other five.",
     "Scores improved in testing.", True),
    ("someone else's claim", "Smith argued that detection is impossible. Our results show it is often possible.",
     "This study found that detection is impossible.", True),
]


def run(client=None) -> tuple[list[str], list[str]]:
    """Names of the errors missed and of the fair sentences wrongly flagged."""
    paper = {"id": "a", "title": "Example", "authors": "Lee", "year": 2020}
    missed, false_alarms = [], []
    for name, source, sentence, wrong in CASES:
        items, draft, readings = [{**paper, "abstract": source}], f"{sentence} {dv.paper_tag(paper)}", {}
        if client is not None:
            sc.ask_model(draft, items, {}, client, readings)
        [result] = sc.check_draft(draft, items, {}, readings=readings)
        flagged = result["status"] in sc.NEEDS_ATTENTION
        if wrong and not flagged:
            missed.append(name)
        elif flagged and not wrong:
            false_alarms.append(name)
    return missed, false_alarms


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rules-only", action="store_true")
    args = parser.parse_args()
    wrong = sum(c[3] for c in CASES)
    runs = [("Rules only", None)] + ([] if args.rules_only else [("Rules and Claude", sc.model_client())])
    for label, client in runs:
        missed, false_alarms = run(client)
        print(f"{label}: missed {len(missed)} of {wrong}, wrongly flagged {len(false_alarms)} of {len(CASES) - wrong}")
        for name in missed:
            print(f"  missed: {name}")
        for name in false_alarms:
            print(f"  wrongly flagged: {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
