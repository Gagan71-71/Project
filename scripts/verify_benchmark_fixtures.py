#!/usr/bin/env python3
"""Verify (default) or deliberately refresh the benchmark fixture SHA-256 manifest.

  python scripts/verify_benchmark_fixtures.py
  python scripts/verify_benchmark_fixtures.py --update --reason "Regenerated three-way audit after provider fix"

Exit status 1 when any fixture is modified, missing, unlisted or unsafe (symlink/special file).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sycophancy_search.benchmark_fixtures import (  # noqa: E402
    MANIFEST_RELATIVE_PATH, build_fixture_manifest, pinned_manifest_files, verify_fixture_manifest,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--update", action="store_true", help="Rewrite the manifest from current files")
    parser.add_argument("--reason", default="", help="Required with --update")
    args = parser.parse_args()
    manifest_path = ROOT / MANIFEST_RELATIVE_PATH
    if args.update:
        # Keep pinned non-data files (e.g. adjudication scripts) listed.
        files = pinned_manifest_files(ROOT, manifest_path)
        manifest = build_fixture_manifest(ROOT, reason=args.reason, files=files)
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"Wrote {len(manifest['files'])} fixture digests to {MANIFEST_RELATIVE_PATH}")
        return 0
    result = verify_fixture_manifest(ROOT, manifest_path)
    print(json.dumps(result, indent=2))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
