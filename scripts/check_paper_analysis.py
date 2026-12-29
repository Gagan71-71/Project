"""Run the dataset, methodology and experiment reading on one PDF with the live model.

    python scripts/check_paper_analysis.py paper.pdf

Uses your own Claude Code sign-in (or CLAUDE_CODE_OAUTH_TOKEN), as the app does. Nothing is
saved. Read the printed quotes against the paper.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sycophancy_search import full_paper_analysis as fpa, paper_sections as ps, section_analysis as sa  # noqa: E402


def report(result: dict) -> str:
    lines = [f"Rejected (quote or count not on the page): {result['sections_rejected']}"]
    lines += [f"Read error: {e}" for e in result["sections_errors"]]
    for name, (title, fields) in ps.SECTIONS.items():
        rows = result["sections"][name]
        lines.append(f"\n== {title}: {len({r['field'] for r in rows})} of {len(fields)} items found")
        lines += [f"  [{fields[r['field']]}] p{r['page']} {r['section'] or 'heading not detected'}: "
                  f"\"{' '.join(r['quote'].split())}\"" for r in rows]
        for b in (b for b in result["breakdowns"] if b["section"] == name):
            lines.append(f"  Counts by {b['group_by']} (p{b['page']}, {b['level']} imbalance): "
                         + ", ".join(f"{g['label']}={g['count']}" for g in b["groups"]))
        mentions = result["section_context"]["mentions"][name]
        lines.append(f"  Mentions not quoted: {len(mentions['uncovered'])} of {mentions['total']}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    content = Path(argv[0]).read_bytes()
    try:
        client = fpa.model_client()
    except Exception as exc:
        print(f"Claude is not available: {exc}")
        return 1
    result = ps.read_sections(client, fpa.extract_bytes(content), Path(argv[0]).stem,
                              bookmarks=sa.pdf_bookmarks(content))
    print(report(result))
    return 1 if result["sections_errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
