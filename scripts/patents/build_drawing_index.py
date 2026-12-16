#!/usr/bin/env python3
"""Build a versioned patent drawing index from LOCAL files the repository owner supplied and approved.

  python scripts/patents/build_drawing_index.py \\
      --drawings-dir /path/to/drawings --manifest /path/to/corpus.csv \\
      --corpus-name "USPTO grant drawings, owner sample 2026-12" \\
      --corpus-approved-by "Owner Name" --output data/drawing_index.json

The manifest is a CSV with a header row, or a JSON list of objects, with these fields per drawing:
file (relative to --drawings-dir), patent_number, figure_id, source_url, licence, and optional notes.

This script never downloads anything and opens no network connection. Obtaining drawings, checking
their reuse terms and approving the corpus are the owner's job; see docs/VISUAL_PATENT_SEARCH.md.
Set SOURCE_DATE_EPOCH (or --created-at) to get a byte-identical index from identical inputs.

Exit status: 0 on success, 2 when the inputs are refused (nothing is written).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from sycophancy_search.visual_index import IndexLimits, build_index_from_directory  # noqa: E402
from sycophancy_search.visual_patent import VisualInputError  # noqa: E402
from sycophancy_search.visual_upload import UploadLimits  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--drawings-dir", required=True, type=Path)
    parser.add_argument("--manifest", required=True, type=Path, help="Corpus manifest (.csv or .json)")
    parser.add_argument("--corpus-name", required=True)
    parser.add_argument("--corpus-approved-by", required=True,
                        help="Name of the owner who supplied and approved this corpus")
    parser.add_argument("--corpus-description", default="")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--created-at", default=None, help="Fixed ISO-8601 build time (else SOURCE_DATE_EPOCH or now)")
    parser.add_argument("--max-items", type=int, default=IndexLimits.max_items)
    parser.add_argument("--max-image-bytes", type=int, default=UploadLimits.max_bytes)
    parser.add_argument("--max-image-pixels", type=int, default=UploadLimits.max_pixels)
    parser.add_argument("--first-frame-only", action="store_true",
                        help="Use the first frame of multi-frame GIF/TIFF files instead of refusing them")
    parser.add_argument("--skip-invalid", action="store_true",
                        help="Skip and report refused drawings instead of stopping at the first one")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    if args.output.exists() and not args.overwrite:
        print(f"Refusing to overwrite {args.output}; pass --overwrite.", file=sys.stderr)
        return 2
    try:
        index, rejected = build_index_from_directory(
            args.drawings_dir, args.manifest, corpus_name=args.corpus_name, approved_by=args.corpus_approved_by,
            corpus_description=args.corpus_description, created_at=args.created_at,
            limits=IndexLimits(max_items=args.max_items),
            upload_limits=UploadLimits(max_bytes=args.max_image_bytes, max_pixels=args.max_image_pixels,
                                       first_frame_only=args.first_frame_only),
            skip_invalid=args.skip_invalid)
    except VisualInputError as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 2
    index.save(args.output)
    print(json.dumps({"output": str(args.output), "items": index.manifest["item_count"],
                      "feature_extractor_version": index.manifest["feature_extractor_version"],
                      "items_sha256": index.manifest["items_sha256"], "rejected": rejected}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
