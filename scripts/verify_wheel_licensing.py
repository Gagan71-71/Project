"""Validate the SPDX license catalog shipped in an installed wheel.

This check deliberately reads the installed package file, not just wheel metadata.
It is used by the CI wheel smoke test and covered by deterministic fixture tests.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Sequence

EXPECTED_LICENSE_LIST_VERSION = "3.25.0"
LICENSE_CATALOG = Path("sycophancy_search/licensing/licenses-3.25.0.json")
REQUIRED_LICENSE_FIELDS = ("licenseId", "name", "reference")


def validate_license_catalog(install_target: str | Path) -> int:
    """Validate the installed SPDX catalog and return its unique license count."""
    target = Path(install_target).resolve()
    catalog_path = target / LICENSE_CATALOG

    try:
        resolved_path = catalog_path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError("Installed SPDX license catalog is missing or unreadable") from exc

    if not resolved_path.is_relative_to(target):
        raise ValueError("Installed SPDX license catalog resolves outside the wheel target")
    if not resolved_path.is_file():
        raise ValueError("Installed SPDX license catalog is not a regular file")

    try:
        payload = json.loads(resolved_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Installed SPDX license catalog is not valid UTF-8 JSON") from exc

    if not isinstance(payload, dict):
        raise ValueError("SPDX license catalog root must be a JSON object")
    if payload.get("licenseListVersion") != EXPECTED_LICENSE_LIST_VERSION:
        raise ValueError(
            f"SPDX license catalog version must be {EXPECTED_LICENSE_LIST_VERSION}"
        )

    licenses = payload.get("licenses")
    if not isinstance(licenses, list) or not licenses:
        raise ValueError("SPDX license catalog must contain a non-empty licenses array")

    seen_ids: set[str] = set()
    for index, entry in enumerate(licenses):
        if not isinstance(entry, dict):
            raise ValueError(f"SPDX license entry {index} must be a JSON object")
        for field in REQUIRED_LICENSE_FIELDS:
            value = entry.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"SPDX license entry {index} has an invalid {field}")
        license_id = entry["licenseId"].strip()
        if license_id in seen_ids:
            raise ValueError(f"SPDX license catalog contains duplicate licenseId: {license_id}")
        seen_ids.add(license_id)

    return len(seen_ids)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("Usage: verify_wheel_licensing.py <installed-wheel-target>", file=sys.stderr)
        return 2
    try:
        count = validate_license_catalog(args[0])
    except ValueError as exc:
        print(f"Wheel licensing validation failed: {exc}", file=sys.stderr)
        return 1
    print(
        f"Validated SPDX {EXPECTED_LICENSE_LIST_VERSION} catalog "
        f"from installed wheel: {count} unique licenses"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
