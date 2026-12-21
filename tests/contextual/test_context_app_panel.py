"""The Evidence Lab panel reads a claim in context through the real app (issue #214)."""
import shutil
from pathlib import Path

import pytest


def test_evidence_lab_reads_a_claim_in_context(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest

    root = Path(__file__).resolve().parents[2]
    shutil.copy2(root / "app.py", tmp_path / "app.py")
    shutil.copytree(root / "src", tmp_path / "src")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    app = AppTest.from_file(str(tmp_path / "app.py")).run(timeout=30)
    app.session_state["page"] = "Evidence Lab"; app.run(timeout=30)
    app.text_area(key="context_paper_text").set_value("We followed a cohort of adults. Drug A reduced stroke.")
    app.text_input(key="context_claim").set_value("Drug A reduced stroke.")
    app.button(key="context_read_submit").click().run(timeout=30)
    assert not app.exception
    reading = app.session_state["context_reading"]
    assert reading["classification"] == "direct_causal_assertion"
    assert not reading["supports_causal_inference"]
