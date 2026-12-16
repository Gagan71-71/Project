"""Visual patent search panel: helper behaviour and Streamlit AppTest journeys on the Research Facets page."""
import json
import shutil
from pathlib import Path

import pytest

from visual_synth import shape_bytes
from sycophancy_search.ui_panels import visual_panel
from sycophancy_search.visual_index import SIMILARITY_CAVEAT

ROOT = Path(__file__).resolve().parents[2]


def test_index_path_prefers_session_value_then_env(monkeypatch):
    monkeypatch.delenv(visual_panel.ENV_VAR, raising=False)
    assert visual_panel.configured_index_path("") == ""
    monkeypatch.setenv(visual_panel.ENV_VAR, "/from/env.json")
    assert visual_panel.configured_index_path("  ") == "/from/env.json"
    assert visual_panel.configured_index_path("/typed.json") == "/typed.json"


def test_load_states(tmp_path, synthetic_index):
    assert visual_panel.load_configured_index("")["state"] == "none"
    assert visual_panel.load_configured_index(str(tmp_path / "index.txt"))["state"] == "error"
    assert "could not be used" in visual_panel.load_configured_index(str(tmp_path / "nope.json"))["message"]
    ready = visual_panel.load_configured_index(str(synthetic_index.save(tmp_path / "i.json")))
    assert ready["state"] == "ready" and ready["summary"]["items"] == 4


def test_run_query_reports_refusal_without_results(synthetic_index):
    out = visual_panel.run_visual_query(synthetic_index, b"not an image")
    assert out["status"] == "refused" and out["candidates"] == [] and out["caveat"] == SIMILARITY_CAVEAT


def _app(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    tmp_path.mkdir(parents=True, exist_ok=True)
    app_copy = tmp_path / "app.py"
    shutil.copy2(ROOT / "app.py", app_copy)
    shutil.copytree(ROOT / "src", tmp_path / "src")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    app = AppTest.from_file(str(app_copy)).run(timeout=30)
    app.button(key="nav_Research Facets").click().run(timeout=30)
    assert not app.exception
    return app


def _texts(elements):
    return [e.value for e in elements]


def test_apptest_shows_no_index_state_and_no_results(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    monkeypatch.delenv(visual_panel.ENV_VAR, raising=False)
    app = _app(tmp_path, monkeypatch)
    assert any(e.label == "Visual patent search" for e in app.expander)
    assert visual_panel.NO_INDEX_MESSAGE in _texts(app.info)
    assert SIMILARITY_CAVEAT in _texts(app.warning)
    assert not any("Visual similarity candidates" in s for s in _texts(app.subheader))
    assert not [u for u in app.get("file_uploader") if u.label.startswith("Query drawing")]


def test_apptest_refuses_index_with_other_feature_version(tmp_path, monkeypatch, synthetic_index):
    pytest.importorskip("streamlit.testing.v1")
    p = synthetic_index.save(tmp_path / "old.json")
    data = json.loads(p.read_text())
    data["manifest"]["feature_extractor_version"] = "drawing-preprocess-v0+visual-features-v1"
    p.write_text(json.dumps(data))
    monkeypatch.setenv(visual_panel.ENV_VAR, str(p))
    app = _app(tmp_path / "app", monkeypatch)
    assert any("rebuild the index" in e for e in _texts(app.error))
    assert not any("Visual similarity candidates" in s for s in _texts(app.subheader))


def test_apptest_upload_ranks_configured_index_with_provenance(tmp_path, monkeypatch, synthetic_index):
    pytest.importorskip("streamlit.testing.v1")
    monkeypatch.setenv(visual_panel.ENV_VAR, str(synthetic_index.save(tmp_path / "index.json")))
    app = _app(tmp_path / "app", monkeypatch)
    uploader = [u for u in app.get("file_uploader") if u.label.startswith("Query drawing")][0]
    uploader.set_value(("query.png", shape_bytes("triangle", offset=(20, 10)), "image/png"))
    app.run(timeout=30)
    app.button(key="visual_search_submit").click().run(timeout=30)
    assert not app.exception
    assert any("Visual similarity candidates (4)" in s for s in _texts(app.subheader))
    markdown = " ".join(_texts(app.markdown))
    assert "1. US9000003 · FIG. 1" in markdown
    captions = " ".join(_texts(app.caption))
    assert "https://example.invalid/synthetic/triangle" in captions and "Score breakdown" in captions
    assert SIMILARITY_CAVEAT in captions


def test_apptest_refused_upload_shows_error_not_results(tmp_path, monkeypatch, synthetic_index):
    pytest.importorskip("streamlit.testing.v1")
    monkeypatch.setenv(visual_panel.ENV_VAR, str(synthetic_index.save(tmp_path / "index.json")))
    app = _app(tmp_path / "app", monkeypatch)
    uploader = [u for u in app.get("file_uploader") if u.label.startswith("Query drawing")][0]
    uploader.set_value(("fake.png", b"definitely not a png", "image/png"))
    app.run(timeout=30)
    app.button(key="visual_search_submit").click().run(timeout=30)
    assert any(e.startswith("Drawing refused:") for e in _texts(app.error))
    assert not any("Visual similarity candidates" in s for s in _texts(app.subheader))
