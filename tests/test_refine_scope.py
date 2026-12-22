import shutil
from pathlib import Path

from streamlit.testing.v1 import AppTest

from sycophancy_search import model_orchestration as models

ROOT = Path(__file__).resolve().parents[1]


def search_with_refine_scope(tmp_path, monkeypatch, complete_json):
    # Run a copy of the app so drafts and sessions never land in the repository's data folder.
    shutil.copy2(ROOT / "app.py", tmp_path / "app.py")
    shutil.copytree(ROOT / "src", tmp_path / "src")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    monkeypatch.setattr(models.OpenAICompatibleClient, "__init__", lambda self, *a, **k: None)
    monkeypatch.setattr(models.OpenAICompatibleClient, "complete_json", complete_json)
    at = AppTest.from_file(str(tmp_path / "app.py"), default_timeout=150).run()
    nav = [b for b in at.sidebar.button if "New Research" in b.label]
    if nav:
        nav[0].click().run()
    box = [w for w in list(at.text_area) + list(at.text_input) if w.key == "research_question"][0]
    box.set_value("sycophancy in language models")
    at.checkbox(key="refine_scope_toggle").check()
    at.button(key="search_literature_submit").click().run()
    assert not at.exception
    return at


def test_refine_scope_offers_angles_and_uses_the_chosen_one(tmp_path, monkeypatch):
    at = search_with_refine_scope(
        tmp_path, monkeypatch, lambda self, system, payload: {"angles": [{"angle": "A", "question": "reframed question"}]}
    )
    at.button(key="refine_angle_0").click().run()
    assert at.session_state["research_question"] == "reframed question"


def test_refine_scope_model_failure_is_reported_without_blocking(tmp_path, monkeypatch):
    def fail(self, system, payload):
        raise RuntimeError("model unavailable")

    at = search_with_refine_scope(tmp_path, monkeypatch, fail)
    assert any("your original question was searched" in w.value for w in at.warning)
