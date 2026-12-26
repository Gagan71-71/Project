"""Run the app's AI second opinions on sample sentences with the real local Ollama models.

Usage:  PYTHONPATH=src python3 scripts/try_second_opinions.py

Exits 1 if the models could not be used. Disagreement with the sample labels is
printed but does not fail the run: this checks that the workflow runs, not accuracy.
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

from sycophancy_search import accuracy_log

SAMPLES = (
    ("Smoking causes lung cancer.", "direct_causal"),
    ("Coffee intake was associated with lower mortality.", "association_correlation"),
    ("Participants were recruited from three hospitals.", "not_a_claim"),
)


def main() -> int:
    claims = [{"exact_quote": quote, "relationship_type": kind} for quote, kind in SAMPLES]
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as root:
        accuracy_log.check(Path(root), "try", {"title": "Sample sentences", "doi": "10.0000/sample"}, claims)
        rows = accuracy_log.read(Path(root), "try")
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    ran = any(row["name"] == "Agreement score" for row in rows)
    print(f"{'RAN' if ran else 'DID NOT RUN'} in {time.monotonic() - started:.0f}s")
    return 0 if ran else 1


if __name__ == "__main__":
    sys.exit(main())
