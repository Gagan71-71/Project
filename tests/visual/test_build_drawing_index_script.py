import ast
import importlib.util
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from visual_synth import shape_bytes, write_corpus
from sycophancy_search.visual_index import load_index, query_index

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "patents" / "build_drawing_index.py"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("build_drawing_index", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("the ingestion script must not open network connections")
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def args(drawings, manifest, out, *extra):
    return ["--drawings-dir", str(drawings), "--manifest", str(manifest), "--corpus-name", "synthetic",
            "--corpus-approved-by", "test owner", "--output", str(out), "--created-at", "2026-01-01T00:00:00Z", *extra]


@pytest.mark.parametrize("fmt", ["csv", "json"])
def test_builds_queryable_index_from_local_corpus(tmp_path, script, no_network, capsys, fmt):
    drawings, manifest = write_corpus(tmp_path, fmt=fmt)
    out = tmp_path / "index.json"
    assert script.main(args(drawings, manifest, out)) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["items"] == 4 and report["rejected"] == []
    index = load_index(out)
    assert index.manifest["corpus"]["manifest_file"] == manifest.name
    assert query_index(index, shape_bytes("cross"))["candidates"][0]["provenance"]["source_url"].endswith("/cross")


def test_rebuild_is_byte_identical(tmp_path, script, no_network):
    drawings, manifest = write_corpus(tmp_path)
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    assert script.main(args(drawings, manifest, a)) == 0
    assert script.main(args(drawings, manifest, b)) == 0
    assert a.read_bytes() == b.read_bytes()


def test_refuses_overwrite_without_flag(tmp_path, script, no_network):
    drawings, manifest = write_corpus(tmp_path)
    out = tmp_path / "index.json"
    out.write_text("keep me")
    assert script.main(args(drawings, manifest, out)) == 2
    assert out.read_text() == "keep me"
    assert script.main(args(drawings, manifest, out, "--overwrite")) == 0


@pytest.mark.parametrize("bad_row,reason", [
    ({"file": "../escape.png"}, "relative path inside"),
    ({"file": "missing.png"}, "not a regular file"),
    ({"licence": ""}, "missing licence"),
    ({"source_url": ""}, "missing source_url"),
    ({"file": "notes.txt"}, "not recognised"),
])
def test_bad_manifest_rows_refused_and_nothing_written(tmp_path, script, no_network, capsys, bad_row, reason):
    (tmp_path / "escape.png").write_bytes(shape_bytes("square"))
    row = {"file": "square.png", "patent_number": "US1", "figure_id": "FIG. 9",
           "source_url": "https://example.invalid/x", "licence": "synthetic", "notes": ""}
    row.update(bad_row)
    drawings, manifest = write_corpus(tmp_path, extra_rows=[row])
    (drawings / "notes.txt").write_text("not an image")
    out = tmp_path / "index.json"
    assert script.main(args(drawings, manifest, out)) == 2
    assert reason in capsys.readouterr().err and not out.exists()


def test_skip_invalid_reports_rejected_rows(tmp_path, script, no_network, capsys):
    row = {"file": "missing.png", "patent_number": "US1", "figure_id": "FIG. 9",
           "source_url": "https://example.invalid/x", "licence": "synthetic", "notes": ""}
    drawings, manifest = write_corpus(tmp_path, extra_rows=[row])
    assert script.main(args(drawings, manifest, tmp_path / "i.json", "--skip-invalid")) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["items"] == 4 and report["rejected"][0]["file"] == "missing.png"


def test_symlinked_drawing_refused(tmp_path, script, no_network):
    drawings, manifest = write_corpus(tmp_path, shapes=("square",))
    outside = tmp_path / "outside.png"
    outside.write_bytes(shape_bytes("circle"))
    (drawings / "link.png").symlink_to(outside)
    row = {"file": "link.png", "patent_number": "US2", "figure_id": "FIG. 1",
           "source_url": "https://example.invalid/y", "licence": "synthetic", "notes": ""}
    drawings, manifest = write_corpus(tmp_path, shapes=("square",), extra_rows=[row])
    assert script.main(args(drawings, manifest, tmp_path / "i.json")) == 2


def test_script_has_no_network_imports():
    tree = ast.parse(SCRIPT.read_text())
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not names & {"urllib", "requests", "http", "socket", "httpx", "aiohttp", "ftplib"}


def test_runs_as_a_command_with_source_date_epoch(tmp_path):
    drawings, manifest = write_corpus(tmp_path)
    out = tmp_path / "index.json"
    env = dict(os.environ, SOURCE_DATE_EPOCH="1767225600")
    cmd = [sys.executable, str(SCRIPT), "--drawings-dir", str(drawings), "--manifest", str(manifest),
           "--corpus-name", "synthetic", "--corpus-approved-by", "test owner", "--output", str(out)]
    done = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=120)
    assert done.returncode == 0, done.stderr
    assert load_index(out).manifest["created_at"] == "2026-01-01T00:00:00Z"
