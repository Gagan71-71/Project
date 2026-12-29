import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "benchmark")]

import adjudication_cases as ac  # noqa: E402
import causal_stream_cases as streams  # noqa: E402


def test_every_stream_is_valid_and_has_the_same_families():
    rows = streams.cases()
    for row in rows:
        ac.validate_case(row)
    assert len({r["case_id"] for r in rows}) == len(rows)
    per = {d: Counter(r["family"] for r in rows if r["domain"] == d) for d in ("energy", "ai", "medicine", "other")}
    assert per["energy"] and all(v == per["energy"] for v in per.values())
    assert sum(sum(v.values()) for v in per.values()) == len(rows)


def test_no_template_placeholder_or_energy_wording_leaks_into_other_streams():
    for row in streams.cases():
        text = row["sources"][0]["text"]
        assert "{" not in text
        if row["domain"] != "energy":
            assert "Metered" not in text and "regions" not in text
