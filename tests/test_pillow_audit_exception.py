"""The CI audit skips CVE-2026-137940, which is only reachable through Pillow's ImageMath."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
USES_IMAGEMATH = re.compile(r"^\s*(from\s+PIL\b.*\bImageMath\b|(from|import)\s+PIL\.ImageMath\b)|\bImageMath\.", re.M)


def test_no_shipped_code_uses_imagemath():
    files = [*ROOT.glob("*.py"), *ROOT.joinpath("src").rglob("*.py"), *ROOT.joinpath("scripts").rglob("*.py")]
    assert files
    users = [str(p.relative_to(ROOT)) for p in files if USES_IMAGEMATH.search(p.read_text(encoding="utf-8"))]
    assert not users, f"Remove the CVE-2026-137940 audit exception or stop using ImageMath: {users}"
