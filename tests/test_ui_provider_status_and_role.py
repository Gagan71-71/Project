"""Roadmap 3.7: provider status states, empty/error states and the tester role."""
import shutil
from pathlib import Path

import pytest

from sycophancy_search.ui_panels.provider_status import LABELS, STATES, status_rows, summary, user_state
from sycophancy_search.ui_role import (HIDDEN_ADDRESS, current_role, install_tester_filters, model_status_text,
                                       scrub_for_tester)
from sycophancy_search.unified_research_item import UnifiedResearchItem

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("internal,state", [
    ("success", "successful"), ("zero_results", "no_results"), ("rate_limited", "rate_limited"),
    ("provider_unavailable", "unavailable"), ("error", "unavailable"),
    ("blocked_missing_credential", "credential_blocked"), ("blocked_provider_refused", "credential_blocked"),
    ("blocked_egress_not_configured", "egress_blocked"), ("blocked_egress_host_not_allowed", "egress_blocked"),
    ("blocked_egress_dns_failed", "egress_blocked"), ("provider_paused", "skipped"), ("not_run", "not_tested"),
    ("something_new", "unavailable"), (None, "unavailable"),
])
def test_internal_statuses_map_to_eight_user_states(internal, state):
    assert user_state(internal) == state and state in STATES


def test_every_state_has_a_distinct_label_and_unknown_is_never_success():
    assert len(set(LABELS.values())) == len(STATES) == 8
    assert user_state("success ") == "successful" and user_state("SUCCESS") == "unavailable"


DIAG = [
    {"facet": "articles", "provider": "OpenAlex", "status": "success", "records_returned": 4, "error": ""},
    {"facet": "articles", "provider": "Crossref", "status": "zero_results", "records_returned": 0, "error": ""},
    {"facet": "articles", "provider": "arXiv", "status": "rate_limited", "records_returned": 0,
     "error": "HTTPError: HTTP 429 from http://10.0.0.5:3128", "http_statuses": [429]},
]
REGISTRY = {"articles": ["OpenAlex", "Crossref", "arXiv", "Europe PMC"], "patents_ip": ["USPTO ODP"]}


def test_rows_fill_in_not_tested_and_skipped_providers():
    rows = status_rows(DIAG, registry=REGISTRY, selected_facets=["articles"])
    by = {r["provider"]: r for r in rows}
    assert by["Europe PMC"]["status"] == "Not tested" and by["USPTO ODP"]["status"] == "Skipped"
    assert by["arXiv"]["records"] is None and by["OpenAlex"]["records"] == 4 and by["Crossref"]["records"] == 0
    assert by["arXiv"]["code"] == "rate_limited" and "HTTP 429" in by["arXiv"]["detail"]
    assert summary(rows) == {"Successful": 1, "No results": 1, "Rate limited": 1, "Skipped": 1, "Not tested": 1}


def test_tester_rows_carry_no_codes_errors_or_addresses():
    rows = status_rows(DIAG, role="tester", registry=REGISTRY, selected_facets=["articles"])
    assert all(set(r) == {"facet", "provider", "status", "records", "what it means"} for r in rows)
    assert "10.0.0.5" not in str(rows) and "429" not in str(rows)


def test_role_is_deployment_configuration_and_defaults_to_owner():
    assert current_role({}) == "owner" and current_role({"FORMIDABLE_UI_ROLE": "Tester"}) == "tester"
    assert current_role({"FORMIDABLE_UI_ROLE": "admin"}) == "owner"
    assert model_status_text(False, role="owner") == "Model status: Not configured"
    assert "not available" in model_status_text(False, role="tester")


def test_scrub_hides_gateways_settings_and_models_but_keeps_public_research_links():
    env = {"RESEARCH_LLM_ENDPOINT": "https://llm.corp.example/v1", "RESEARCH_LLM_MODEL": "qwen2.5-14b-instruct",
           "SYCO_LOCAL_VERIFIER_URL": "http://127.0.0.1:11434"}
    text = ("Model qwen2.5-14b-instruct at https://llm.corp.example/v1/chat failed; verifier http://127.0.0.1:11434 "
            "and gateway http://gateway.tail1234.ts.net/api and 192.168.1.20 and proxy squid.local:3128; set "
            "SYCO_LOCAL_VERIFIER_URL. Source: https://doi.org/10.1000/abc")
    out = scrub_for_tester(text, env=env)
    for hidden in ("qwen2.5", "llm.corp.example", "127.0.0.1", "ts.net", "192.168.1.20", "squid.local",
                   "SYCO_LOCAL_VERIFIER_URL"):
        assert hidden not in out
    assert HIDDEN_ADDRESS in out and "https://doi.org/10.1000/abc" in out


def test_filters_scrub_only_for_testers(monkeypatch):
    calls = []

    class FakeSt:
        @staticmethod
        def error(body, *a, **k):
            calls.append(body)

        @staticmethod
        def exception(exc):
            calls.append(f"trace:{exc}")

    install_tester_filters(FakeSt)
    install_tester_filters(FakeSt)  # idempotent
    monkeypatch.delenv("FORMIDABLE_UI_ROLE", raising=False)
    FakeSt.error("down at http://10.1.2.3:8080")
    monkeypatch.setenv("FORMIDABLE_UI_ROLE", "tester")
    FakeSt.error("down at http://10.1.2.3:8080")
    FakeSt.exception(RuntimeError("secret path"))
    assert calls[0] == "down at http://10.1.2.3:8080"
    assert calls[1] == f"down at {HIDDEN_ADDRESS}"
    assert "secret path" not in calls[2] and "workspace owner" in calls[2]


# ------------------------------------------------------------------ app journeys

def _item(title):
    native = {"title": title, "record_type": "dataset_search_result", "provider": "Fake", "doi": "10.1000/x1",
              "access_status": "lawful_open_full_text", "license_status": "licence_declared_by_source",
              "extension": {"kind": "dataset", "version": "2"}}
    return UnifiedResearchItem.from_native(native, facet="datasets", provider="Fake")


def _fake_registry():
    from sycophancy_search.facets.patents import ProviderPaused
    from sycophancy_search.providers import MissingProviderCredential

    def raiser(exc):
        def call(q, n):
            raise exc
        return call

    return {"datasets": {"Found": lambda q, n: [_item("Glucose sensor data")], "Empty": lambda q, n: []},
            "articles": {"Busy": raiser(RuntimeError("HTTP 429 from http://10.9.9.9:3128")),
                         "Down": raiser(TimeoutError("read timed out at http://10.9.9.9:3128")),
                         "Keyless": raiser(MissingProviderCredential("SYCO_X_KEY missing")),
                         "Walled": raiser(RuntimeError("PUBLIC_EGRESS_PROXY is not configured"))},
            "patents_ip": {"Paused": raiser(ProviderPaused("paused upstream"))},
            "journals": {"Unsearched": lambda q, n: []}}


def _run(tmp_path, monkeypatch, role):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest
    from sycophancy_search.facets import search as facet_search
    monkeypatch.setattr(facet_search, "FACET_PROVIDERS", _fake_registry())
    shutil.copy2(ROOT / "app.py", tmp_path / "app.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    if role:
        monkeypatch.setenv("FORMIDABLE_UI_ROLE", role)
    else:
        monkeypatch.delenv("FORMIDABLE_UI_ROLE", raising=False)
    app = AppTest.from_file(str(tmp_path / "app.py")).run(timeout=60)
    app.button(key="open_source_tools").click().run(timeout=60)
    app.text_input(key="facet_query").input("glucose").run(timeout=60)
    app.multiselect(key="facet_choice").set_value(["datasets", "articles", "patents_ip"]).run(timeout=60)
    app.button(key="facet_search_submit").click().run(timeout=60)
    assert not app.exception
    table = next(t.value for t in app.table if "provider" in t.value.columns)
    return app, table


def test_app_shows_all_eight_states_for_the_owner_with_codes(tmp_path, monkeypatch):
    app, table = _run(tmp_path, monkeypatch, None)
    status = dict(zip(table["provider"], table["status"]))
    assert status == {"Found": "Successful", "Empty": "No results", "Busy": "Rate limited", "Down": "Unavailable",
                      "Keyless": "Credential blocked", "Walled": "Egress blocked", "Paused": "Skipped",
                      "Unsearched": "Skipped"}
    assert "code" in table.columns and "detail" in table.columns
    assert any("could not be searched" in w.value for w in app.warning)


def test_app_tester_view_hides_codes_errors_and_gateway_addresses(tmp_path, monkeypatch):
    app, table = _run(tmp_path, monkeypatch, "tester")
    assert set(table.columns) == {"facet", "provider", "status", "records", "what it means"}
    assert set(table["status"]) >= {"Rate limited", "Unavailable", "Credential blocked", "Egress blocked"}
    page_text = " ".join(str(e.value) for kind in ("caption", "warning", "info", "error", "markdown")
                         for e in app.get(kind))
    assert "10.9.9.9" not in page_text and "SYCO_" not in page_text + table.to_string()


def test_app_settings_page_hides_model_configuration_for_testers(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest
    shutil.copy2(ROOT / "app.py", tmp_path / "app.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    monkeypatch.setenv("FORMIDABLE_UI_ROLE", "tester")
    app = AppTest.from_file(str(tmp_path / "app.py")).run(timeout=60)
    app.button(key="nav_Settings").click().run(timeout=60)
    assert not app.exception
    text = " ".join(str(e.value) for kind in ("caption", "markdown") for e in app.get(kind))
    assert "RESEARCH_LLM_ENDPOINT" not in text
    assert any("AI model features" in str(e.value) for e in app.get("markdown"))


def test_new_provider_failure_codes_map_to_honest_user_states():
    from sycophancy_search.ui_panels.provider_status import user_state
    from sycophancy_search import providers

    assert user_state("blocked_invalid_credential") == "credential_blocked"
    assert user_state("provider_timeout") == "unavailable"
    assert user_state("provider_malformed_response") == "unavailable"
    # every status the transport can emit has an explicit mapping (no silent fallback)
    from sycophancy_search.ui_panels import provider_status as ps
    emitted = set(providers.STATUS_LABELS)
    unmapped = sorted(s for s in emitted if s not in ps._INTERNAL)
    assert not unmapped, unmapped


def test_signed_in_tester_gets_tester_view_without_leaking_to_other_threads(monkeypatch):
    import threading
    from sycophancy_search import ui_role

    monkeypatch.delenv(ui_role.ROLE_ENV, raising=False)
    ui_role.set_session_role(ui_role.TESTER)
    try:
        assert ui_role.current_role() == ui_role.TESTER
        seen = []
        t = threading.Thread(target=lambda: seen.append(ui_role.current_role()))
        t.start(); t.join()
        assert seen == [ui_role.OWNER]
        ui_role.set_session_role(ui_role.OWNER)
        assert ui_role.current_role() == ui_role.OWNER
        monkeypatch.setenv(ui_role.ROLE_ENV, "tester")
        assert ui_role.current_role() == ui_role.TESTER  # deployment setting still wins
    finally:
        ui_role.set_session_role(None)


def test_saving_a_result_works_with_no_project(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest
    shutil.copy2(ROOT / "app.py", tmp_path / "app.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    monkeypatch.delenv("FORMIDABLE_UI_ROLE", raising=False)
    app = AppTest.from_file(str(tmp_path / "app.py"))
    paper = {"title": "A paper", "doi": "10.1000/example"}
    app.session_state["last_result"] = {"papers": [paper], "top_results": [paper], "capability_status": {}}
    app.run(timeout=60)
    assert not [b for b in app.button if (b.key or "").startswith("bookmark_results_")]  # nowhere to save yet
    next(t for t in app.text_input if (t.key or "").startswith("newproject_results_")).input("My research")
    button = next(b for b in app.button if (b.key or "").startswith("newsave_results_"))
    assert not button.disabled
    button.click().run(timeout=60)
    assert not app.exception
    from sycophancy_search.workspace_store import WorkspaceStore
    project = WorkspaceStore().get_project(app.session_state["active_project"])
    assert project["name"] == "My research" and [x["title"] for x in project["saved_items"]] == ["A paper"]
