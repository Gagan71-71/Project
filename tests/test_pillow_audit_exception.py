"""CI ignores CVE-2026-137940 (Pillow ImageMath) until Pillow 13.1.0 is released.

The exception is acceptable only while this project never uses ImageMath.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_project_code_does_not_use_imagemath():
    files = list(ROOT.glob("*.py"))
    for folder in ("src", "scripts", "autonomous_control", "autonomous_cycle", "benchmark",
                   "browser_check", "control_center", "local_research_ops"):
        files.extend((ROOT / folder).rglob("*.py"))
    assert files
    users = [str(f.relative_to(ROOT)) for f in files
             if "ImageMath" in f.read_text(encoding="utf-8", errors="ignore")]
    assert not users, f"Remove the CVE-2026-137940 audit exception before using ImageMath: {users}"
