"""Deterministic and adversarial tests for benchmark fixture manifests (ported from PR #16)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from sycophancy_search.benchmark_fixtures import (
    MANIFEST_RELATIVE_PATH,
    build_fixture_manifest,
    discover_fixtures,
    pinned_manifest_files,
    verify_fixture_manifest,
)

ROOT = Path(__file__).resolve().parents[1]


def _write_manifest(root: Path) -> dict:
    (root / "benchmark" / "nested").mkdir(parents=True, exist_ok=True)
    (root / "data").mkdir(parents=True, exist_ok=True)
    (root / "benchmark" / "nested" / "a.csv").write_text("title,label\nA,2\n", encoding="utf-8")
    (root / "data" / "gold.json").write_text('{"label": 2}\n', encoding="utf-8")
    manifest = build_fixture_manifest(root, reason="deterministic test baseline")
    path = root / MANIFEST_RELATIVE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
    return manifest


def test_repository_benchmark_fixtures_match_the_checked_in_manifest():
    result = verify_fixture_manifest(ROOT)
    assert result["valid"] is True
    manifest = json.loads((ROOT / MANIFEST_RELATIVE_PATH).read_text(encoding="utf-8"))
    assert result["checked"] == len(manifest["files"]) >= 50
    assert result["modified"] == []
    assert result["missing"] == []
    assert result["unlisted"] == []
    assert result["unsafe"] == []


def test_manifest_detects_modified_missing_and_unlisted_fixtures(tmp_path):
    _write_manifest(tmp_path)
    (tmp_path / "benchmark" / "nested" / "a.csv").write_text("title,label\nA,0\n", encoding="utf-8")
    (tmp_path / "data" / "gold.json").unlink()
    (tmp_path / "data" / "new.csv").write_text("title\nB\n", encoding="utf-8")

    result = verify_fixture_manifest(tmp_path)
    assert result == {
        "valid": False,
        "checked": 2,
        "modified": ["benchmark/nested/a.csv"],
        "missing": ["data/gold.json"],
        "unlisted": ["data/new.csv"],
        "unsafe": [],
    }


def test_crlf_conversion_does_not_change_fixture_identity(tmp_path):
    _write_manifest(tmp_path)
    fixture = tmp_path / "benchmark" / "nested" / "a.csv"
    fixture.write_bytes(fixture.read_bytes().replace(b"\n", b"\r\n"))
    assert verify_fixture_manifest(tmp_path)["valid"] is True


def test_manifest_update_requires_a_non_empty_reason(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "x.csv").write_text("x\n", encoding="utf-8")
    for reason in ("", " ", "\n"):
        with pytest.raises(ValueError, match="stated reason"):
            build_fixture_manifest(tmp_path, reason=reason)


@pytest.mark.parametrize("name", [
    "../outside.csv",
    "benchmark/../../outside.csv",
    "/tmp/outside.csv",
    "C:/outside.csv",
    r"data\outside.csv",
    "data/./outside.csv",
    "data//outside.csv",
    "benchmark/FIXTURE_MANIFEST.json",
    "docs/not-a-fixture.txt",
])
def test_manifest_builder_rejects_unsafe_or_unscoped_paths(tmp_path, name):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "safe.csv").write_text("x\n", encoding="utf-8")
    with pytest.raises(ValueError):
        build_fixture_manifest(tmp_path, reason="test", files=[name])


def test_manifest_builder_rejects_duplicate_explicit_paths(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "x.csv").write_text("x\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        build_fixture_manifest(tmp_path, reason="test", files=["data/x.csv", "data/x.csv"])


def test_manifest_builder_rejects_incomplete_explicit_fixture_list(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.csv").write_text("a\n", encoding="utf-8")
    (tmp_path / "data" / "b.csv").write_text("b\n", encoding="utf-8")
    with pytest.raises(ValueError, match="include every discovered fixture"):
        build_fixture_manifest(tmp_path, reason="test", files=["data/a.csv"])


def test_manifest_may_pin_in_scope_non_data_files_and_detects_their_change(tmp_path):
    # Current repository manifests pin protocol-critical scripts/READMEs too.
    (tmp_path / "benchmark").mkdir()
    (tmp_path / "benchmark" / "a.csv").write_text("a\n", encoding="utf-8")
    (tmp_path / "benchmark" / "prepare.py").write_text("print(1)\n", encoding="utf-8")
    manifest = build_fixture_manifest(
        tmp_path, reason="pin", files=["benchmark/a.csv", "benchmark/prepare.py"])
    (tmp_path / MANIFEST_RELATIVE_PATH).write_text(json.dumps(manifest), encoding="utf-8")
    assert verify_fixture_manifest(tmp_path)["valid"] is True
    assert pinned_manifest_files(tmp_path) == ["benchmark/a.csv", "benchmark/prepare.py"]
    (tmp_path / "benchmark" / "prepare.py").write_text("print(2)\n", encoding="utf-8")
    assert verify_fixture_manifest(tmp_path)["modified"] == ["benchmark/prepare.py"]
    with pytest.raises(ValueError):
        build_fixture_manifest(tmp_path, reason="x", files=["benchmark/a.csv", "docs/readme.md"])


def test_pinned_manifest_files_refuses_symlinked_pin(tmp_path):
    (tmp_path / "benchmark").mkdir()
    (tmp_path / "benchmark" / "a.csv").write_text("a\n", encoding="utf-8")
    (tmp_path / "benchmark" / "prepare.py").write_text("print(1)\n", encoding="utf-8")
    manifest = build_fixture_manifest(
        tmp_path, reason="pin", files=["benchmark/a.csv", "benchmark/prepare.py"])
    (tmp_path / MANIFEST_RELATIVE_PATH).write_text(json.dumps(manifest), encoding="utf-8")
    outside = tmp_path.parent / "outside.py"
    outside.write_text("x\n", encoding="utf-8")
    (tmp_path / "benchmark" / "prepare.py").unlink()
    (tmp_path / "benchmark" / "prepare.py").symlink_to(outside)
    with pytest.raises(ValueError, match="regular non-symlink"):
        pinned_manifest_files(tmp_path)
    assert verify_fixture_manifest(tmp_path)["unsafe"] == ["benchmark/prepare.py"]


def test_manifest_verifier_rejects_path_traversal_and_bad_digest(tmp_path):
    manifest = _write_manifest(tmp_path)
    manifest["files"] = {"../outside.csv": "0" * 64}
    path = tmp_path / MANIFEST_RELATIVE_PATH
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="unsafe path"):
        verify_fixture_manifest(tmp_path)

    manifest["files"] = {"data/gold.json": "not-a-sha256"}
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="64 lowercase hexadecimal"):
        verify_fixture_manifest(tmp_path)


def test_manifest_rejects_duplicate_json_keys(tmp_path):
    _write_manifest(tmp_path)
    path = tmp_path / MANIFEST_RELATIVE_PATH
    raw = path.read_text(encoding="utf-8")
    raw = raw.replace('"schema_version": 1,', '"schema_version": 1, "schema_version": 1,', 1)
    path.write_text(raw, encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate JSON object key"):
        verify_fixture_manifest(tmp_path)


@pytest.mark.parametrize("field,value", [
    ("updated_at", "not-a-date"),
    ("updated_at", "2026-12-01T12:00:00"),
    ("update_reason", " "),
    ("schema_version", True),
    ("unexpected", "field"),
])
def test_manifest_rejects_invalid_metadata(tmp_path, field, value):
    manifest = _write_manifest(tmp_path)
    manifest[field] = value
    path = tmp_path / MANIFEST_RELATIVE_PATH
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError):
        verify_fixture_manifest(tmp_path)


def test_manifest_path_must_remain_inside_root(tmp_path):
    _write_manifest(tmp_path)
    outside = tmp_path.parent / "outside-manifest.json"
    outside.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="inside the fixture root"):
        verify_fixture_manifest(tmp_path, outside)


def test_custom_manifest_path_is_excluded_from_fixture_discovery(tmp_path):
    _write_manifest(tmp_path)
    default = tmp_path / MANIFEST_RELATIVE_PATH
    custom = tmp_path / "benchmark" / "custom-manifest.json"
    custom.write_text(default.read_text(encoding="utf-8"), encoding="utf-8")
    assert verify_fixture_manifest(tmp_path, custom)["valid"] is True


def test_symlink_fixture_is_reported_and_never_hashed(tmp_path):
    _write_manifest(tmp_path)
    outside = tmp_path.parent / "outside.csv"
    outside.write_text("secret,not a fixture\n", encoding="utf-8")
    link = tmp_path / "data" / "linked.csv"
    link.symlink_to(outside)

    result = verify_fixture_manifest(tmp_path)
    assert result["valid"] is False
    assert result["unsafe"] == ["data/linked.csv"]
    with pytest.raises(ValueError, match="Unsafe benchmark fixture entries"):
        discover_fixtures(tmp_path)
    with pytest.raises(ValueError, match="unsafe fixture entries"):
        build_fixture_manifest(tmp_path, reason="must not follow symlink")


def test_symlink_directory_is_not_traversed(tmp_path):
    _write_manifest(tmp_path)
    outside = tmp_path.parent / "outside-fixtures"
    outside.mkdir()
    (outside / "hidden.csv").write_text("x\n", encoding="utf-8")
    link = tmp_path / "benchmark" / "external"
    link.symlink_to(outside, target_is_directory=True)

    result = verify_fixture_manifest(tmp_path)
    assert result["valid"] is False
    assert result["unsafe"] == ["benchmark/external"]
    assert result["unlisted"] == []


def test_symlink_manifest_is_rejected(tmp_path):
    _write_manifest(tmp_path)
    outside = tmp_path.parent / "external-manifest.json"
    outside.write_text((tmp_path / MANIFEST_RELATIVE_PATH).read_text(encoding="utf-8"), encoding="utf-8")
    manifest = tmp_path / MANIFEST_RELATIVE_PATH
    manifest.unlink()
    manifest.symlink_to(outside)
    with pytest.raises(ValueError, match="regular non-symlink"):
        verify_fixture_manifest(tmp_path)


def test_manifest_builder_records_reason_and_sorted_paths(tmp_path):
    (tmp_path / "benchmark").mkdir()
    (tmp_path / "data").mkdir()
    (tmp_path / "benchmark" / "z.csv").write_text("z\n", encoding="utf-8")
    (tmp_path / "data" / "a.csv").write_text("a\n", encoding="utf-8")
    manifest = build_fixture_manifest(tmp_path, reason="approved fixture refresh")
    assert list(manifest["files"]) == ["benchmark/z.csv", "data/a.csv"]
    assert manifest["update_reason"] == "approved fixture refresh"
    assert manifest["schema_version"] == 1


def test_manifest_timestamp_is_utc(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.csv").write_text("a\n", encoding="utf-8")
    manifest = build_fixture_manifest(tmp_path, reason="utc")
    assert manifest["updated_at"].endswith("+00:00")


def test_checked_in_manifest_has_exact_schema_fields():
    manifest = json.loads((ROOT / MANIFEST_RELATIVE_PATH).read_text(encoding="utf-8"))
    assert set(manifest) == {"schema_version", "purpose", "digest", "updated_at", "update_reason", "files"}


def test_local_workspace_runtime_files_are_not_treated_as_fixtures(tmp_path):
    from sycophancy_search.benchmark_fixtures import build_fixture_manifest
    (tmp_path / "data" / "workspace" / "projects").mkdir(parents=True)
    (tmp_path / "data" / "workspace" / "projects" / "project_1.json").write_text("{}", encoding="utf-8")
    (tmp_path / "data" / "labels.csv").write_text("a\n1\n", encoding="utf-8")
    manifest = build_fixture_manifest(tmp_path, reason="test")
    assert list(manifest["files"]) == ["data/labels.csv"]
