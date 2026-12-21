"""The Evidence Lab exposes the checked claim pipeline; without a local verifier it stays Unverified."""
from pathlib import Path
import json
import shutil

import pytest


def test_evidence_lab_atomic_claim_check_runs_without_verifier(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest

    root = Path(__file__).resolve().parents[2]
    shutil.copy2(root / "app.py", tmp_path / "app.py")
    shutil.copytree(root / "src", tmp_path / "src")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    for name in ("SYCO_LOCAL_VERIFIER_URL", "SYCO_LOCAL_VERIFIER_MODEL"):
        monkeypatch.delenv(name, raising=False)
    app = AppTest.from_file(str(tmp_path / "app.py"))
    app.run(timeout=30)
    app.session_state["page"] = "Evidence Lab"; app.run(timeout=30)
    assert not app.exception
    next(t for t in app.text_area if t.label == "Research claim").set_value("Drug X reduced mortality by 20%.")
    app.text_area(key="claim_evidence_json").set_value(json.dumps(
        [{"evidence_id": "E1", "paper_id": "P1", "text": "Drug X reduced mortality by 5%.",
          "source_class": "peer_reviewed_article"}]))
    app.run(timeout=30)
    app.button(key="run_checked_claim").click().run(timeout=30)
    assert not app.exception
    result = app.session_state["checked_claim"]
    assert result["outcome"] == "unverified" and result["verifier"] == {"status": "not_configured"}
    assert "numeric_mismatch" in result["atomic_claims"][0]["judgments"][0]["checks"]["blocking"]
