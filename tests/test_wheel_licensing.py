import json
from pathlib import Path

import pytest

from scripts.verify_wheel_licensing import validate_license_catalog


def _license(license_id="MIT", name="MIT License"):
    return {
        "licenseId": license_id,
        "name": name,
        "reference": f"https://spdx.org/licenses/{license_id}.html",
    }


def _write_catalog(target: Path, payload):
    catalog = target / "sycophancy_search" / "licensing" / "licenses-3.25.0.json"
    catalog.parent.mkdir(parents=True)
    catalog.write_text(json.dumps(payload), encoding="utf-8")
    return catalog


def _payload(licenses=None):
    return {
        "licenseListVersion": "3.25.0",
        "licenses": licenses if licenses is not None else [_license()],
    }


def test_valid_installed_spdx_catalog_is_parsed_and_counted(tmp_path):
    _write_catalog(tmp_path, _payload([_license("MIT"), _license("Apache-2.0", "Apache License 2.0")]))

    assert validate_license_catalog(tmp_path) == 2


def test_missing_installed_spdx_catalog_fails_closed(tmp_path):
    with pytest.raises(ValueError, match="missing or unreadable"):
        validate_license_catalog(tmp_path)


def test_wrong_spdx_list_version_is_rejected(tmp_path):
    payload = _payload()
    payload["licenseListVersion"] = "3.24.0"
    _write_catalog(tmp_path, payload)

    with pytest.raises(ValueError, match="version must be 3.25.0"):
        validate_license_catalog(tmp_path)


def test_empty_license_array_is_rejected(tmp_path):
    _write_catalog(tmp_path, _payload([]))

    with pytest.raises(ValueError, match="non-empty licenses array"):
        validate_license_catalog(tmp_path)


def test_duplicate_spdx_license_identifiers_are_rejected(tmp_path):
    _write_catalog(tmp_path, _payload([_license("MIT"), _license("MIT", "Duplicate")]))

    with pytest.raises(ValueError, match="duplicate licenseId: MIT"):
        validate_license_catalog(tmp_path)


def test_license_entry_requires_nonblank_identifier_name_and_reference(tmp_path):
    entry = _license()
    entry["reference"] = " "
    _write_catalog(tmp_path, _payload([entry]))

    with pytest.raises(ValueError, match="invalid reference"):
        validate_license_catalog(tmp_path)


def test_malformed_installed_spdx_json_is_rejected(tmp_path):
    catalog = tmp_path / "sycophancy_search" / "licensing" / "licenses-3.25.0.json"
    catalog.parent.mkdir(parents=True)
    catalog.write_text("{not-json", encoding="utf-8")

    with pytest.raises(ValueError, match="not valid UTF-8 JSON"):
        validate_license_catalog(tmp_path)
