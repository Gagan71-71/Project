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


# --- PT-07 / PT-08: upload or select, preview, inspect, and the retrieval-similarity notice ---------------

def test_run_visual_query_carries_cleaned_preview_and_notice(synthetic_index):
    out = visual_panel.run_visual_query(synthetic_index, shape_bytes("circle"), top_k=2)
    assert out["status"] != "refused"
    assert out["query_preview_png"].startswith(b"\x89PNG") and out["query_source"] == "upload"
    assert out["retrieval_notice"] == visual_panel.RETRIEVAL_NOTICE
    assert len(out["candidates"]) == 2


def test_index_item_query_excludes_the_query_itself(synthetic_index):
    label = visual_panel.item_label(synthetic_index.items[0])
    out = visual_panel.run_index_item_query(synthetic_index, label, top_k=10)
    keys = [visual_panel.item_label(c) for c in out["candidates"]]
    assert label not in keys and len(keys) == len(synthetic_index.items) - 1
    assert [c["rank"] for c in out["candidates"]] == list(range(1, len(keys) + 1))
    assert out["query_source"] == "index" and out["query_preview_png"] is None


def test_index_item_query_unknown_label_is_refused(synthetic_index):
    out = visual_panel.run_index_item_query(synthetic_index, "US0 · FIG. 9")
    assert out["status"] == "refused" and out["candidates"] == []


def test_retrieval_notice_says_not_infringement_novelty_or_legal_advice():
    text = visual_panel.RETRIEVAL_NOTICE.lower()
    for word in ("retrieval similarity", "infringement", "novelty", "not legal advice"):
        assert word in text


def test_apptest_upload_previews_query_and_inspects_record(tmp_path, monkeypatch, synthetic_index):
    pytest.importorskip("streamlit.testing.v1")
    monkeypatch.delenv("FORMIDABLE_UI_ROLE", raising=False)
    monkeypatch.setenv(visual_panel.ENV_VAR, str(synthetic_index.save(tmp_path / "index.json")))
    app = _app(tmp_path / "app", monkeypatch)
    assert visual_panel.RETRIEVAL_NOTICE in _texts(app.info)
    uploader = [u for u in app.get("file_uploader") if u.label.startswith("Query drawing")][0]
    uploader.set_value(("query.png", shape_bytes("square"), "image/png"))
    app.run(timeout=30)
    app.button(key="visual_search_submit").click().run(timeout=30)
    assert not app.exception
    assert app.get("image"), "the cleaned query drawing should be previewed"
    inspect = [e for e in app.expander if e.label.startswith("Inspect record ")]
    assert len(inspect) == 4
    records = [j.value for j in app.json]
    records = [json.loads(r) if isinstance(r, str) else r for r in records]
    assert any(r.get("patent_number") == "US9000000" and r.get("file") == "square.png" for r in records)
    assert app.table, "score components are shown as a table"
    assert "extractor" in " ".join(_texts(app.caption))


def test_apptest_select_from_index_searches_without_upload(tmp_path, monkeypatch, synthetic_index):
    pytest.importorskip("streamlit.testing.v1")
    monkeypatch.setenv(visual_panel.ENV_VAR, str(synthetic_index.save(tmp_path / "index.json")))
    app = _app(tmp_path / "app", monkeypatch)
    app.radio(key="visual_query_source").set_value(visual_panel.QUERY_SOURCES[1]).run(timeout=30)
    pick = app.selectbox(key="visual_index_pick")
    pick.set_value("US9000001 · FIG. 1").run(timeout=30)
    app.button(key="visual_index_search_submit").click().run(timeout=30)
    assert not app.exception
    assert any("Visual similarity candidates (3)" in s for s in _texts(app.subheader))
    markdown = " ".join(_texts(app.markdown))
    assert "US9000001 · FIG. 1** · score" not in markdown
    assert any("from the index" in c for c in _texts(app.caption))


def test_apptest_tester_role_hides_extractor_digest_and_file(tmp_path, monkeypatch, synthetic_index):
    pytest.importorskip("streamlit.testing.v1")
    monkeypatch.setenv("FORMIDABLE_UI_ROLE", "tester")
    monkeypatch.setenv(visual_panel.ENV_VAR, str(synthetic_index.save(tmp_path / "index.json")))
    app = _app(tmp_path / "app", monkeypatch)
    uploader = [u for u in app.get("file_uploader") if u.label.startswith("Query drawing")][0]
    uploader.set_value(("query.png", shape_bytes("square"), "image/png"))
    app.run(timeout=30)
    app.button(key="visual_search_submit").click().run(timeout=30)
    assert not app.exception
    captions = " ".join(_texts(app.caption))
    assert "extractor" not in captions and "corpus digest" not in captions
    records = [json.loads(j.value) if isinstance(j.value, str) else j.value for j in app.json]
    assert records and all("file" not in r for r in records if "patent_number" in r)
    assert visual_panel.RETRIEVAL_NOTICE in _texts(app.info)

