"""Regression tests for proxy configuration propagation (.env -> process).

Root cause covered: the CLI entry points never loaded the repository .env, so a
correctly written SYCO_PUBLIC_EGRESS_PROXY never reached the process and every
provider request failed closed. No test here needs a real proxy or network.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from sycophancy_search import cli, runtime_config
from sycophancy_search.secure_egress import (
    SecureEgressError,
    configured_public_egress_proxy,
    validate_public_egress_proxy_value,
)

NAME = "SYCO_PUBLIC_EGRESS_PROXY"
# A distinctive, credential-free value; tests assert it never appears in output.
SENTINEL_PROXY = "http://sentinel-proxy-7f3a.example:3128"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in (NAME, "YCO_PUBLIC_EGRESS_PROXY", "syco_public_egress_proxy"):
        monkeypatch.delenv(name, raising=False)


def _write_env(tmp_path: Path, text: str) -> Path:
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


# 1. correctly named variable is recognized
def test_correctly_named_variable_is_recognized(monkeypatch):
    monkeypatch.setenv(NAME, SENTINEL_PROXY)
    assert configured_public_egress_proxy() == SENTINEL_PROXY
    status = runtime_config.proxy_configuration_status(env_file="/nonexistent/.env")
    assert status["valid"] is True and status["process"]["present"] is True


# 2. missing variable produces the expected secure-egress error
def test_missing_variable_fails_closed_with_expected_error():
    with pytest.raises(SecureEgressError, match="blocked until SYCO_PUBLIC_EGRESS_PROXY is configured"):
        configured_public_egress_proxy()


# 3. empty variable fails safely
@pytest.mark.parametrize("value", ["", "   "])
def test_empty_variable_fails_closed(monkeypatch, value):
    monkeypatch.setenv(NAME, value)
    with pytest.raises(SecureEgressError, match=NAME):
        configured_public_egress_proxy()


# 4. misspelled variable does not satisfy configuration
@pytest.mark.parametrize("wrong", ["YCO_PUBLIC_EGRESS_PROXY", "syco_public_egress_proxy"])
def test_misspelled_variable_does_not_configure_proxy(monkeypatch, wrong):
    monkeypatch.setenv(wrong, SENTINEL_PROXY)
    with pytest.raises(SecureEgressError, match="blocked until"):
        configured_public_egress_proxy()
    status = runtime_config.proxy_configuration_status(env_file="/nonexistent/.env")
    assert status["valid"] is False
    assert wrong in status["process"]["near_miss_names"]
    assert any("similarly named" in hint for hint in status["hints"])


# 5. invalid URL is rejected
@pytest.mark.parametrize("value", [
    "proxy.example:3128", "ftp://proxy.example:21", "socks5://proxy.example:1080",
    "http://", "http://proxy.example:3128/path", "http://proxy.example:3128?x=1",
    "http://proxy.example:3128#frag", "http://proxy.example:notaport", "http://pro xy.example:3128",
])
def test_invalid_url_is_rejected(value):
    with pytest.raises(SecureEgressError, match=NAME + "|Outbound URL"):
        validate_public_egress_proxy_value(value)


# 6. URLs with embedded credentials are rejected
@pytest.mark.parametrize("value", [
    "http://user:pass@proxy.example:3128", "http://user@proxy.example:3128", "https://:secret@proxy.example",
])
def test_embedded_credentials_are_rejected(value, monkeypatch):
    monkeypatch.setenv(NAME, value)
    with pytest.raises(SecureEgressError) as excinfo:
        configured_public_egress_proxy()
    assert "pass" not in str(excinfo.value) and "secret" not in str(excinfo.value)


# 7. surrounding whitespace is rejected
@pytest.mark.parametrize("value", [" " + SENTINEL_PROXY, SENTINEL_PROXY + " ", SENTINEL_PROXY + "\n", "\t" + SENTINEL_PROXY])
def test_surrounding_whitespace_is_rejected(monkeypatch, value):
    monkeypatch.setenv(NAME, value)
    with pytest.raises(SecureEgressError, match="surrounding whitespace"):
        configured_public_egress_proxy()


# 8. valid proxy configuration is accepted
@pytest.mark.parametrize("value", ["http://proxy.example:3128", "https://proxy.example:8443/", "http://100.64.0.9:3128"])
def test_valid_proxy_is_accepted(value):
    assert validate_public_egress_proxy_value(value) == value


# 9a. the .env loader fills a missing variable and never overrides the shell
def test_load_local_env_fills_missing_variable(tmp_path):
    env_file = _write_env(tmp_path, f"{NAME}={SENTINEL_PROXY}\n")
    summary = runtime_config.load_local_env(env_file)
    assert summary["loaded"] is True
    assert configured_public_egress_proxy() == SENTINEL_PROXY


def test_load_local_env_does_not_override_shell_value(tmp_path, monkeypatch):
    env_file = _write_env(tmp_path, f"{NAME}={SENTINEL_PROXY}\n")
    monkeypatch.setenv(NAME, "http://shell-proxy.example:3128")
    runtime_config.load_local_env(env_file)
    assert configured_public_egress_proxy() == "http://shell-proxy.example:3128"


def test_load_local_env_missing_file_is_harmless(tmp_path):
    summary = runtime_config.load_local_env(tmp_path / "absent.env")
    assert summary == {"env_file": str(tmp_path / "absent.env"), "env_file_found": False,
                       "loaded": False, "reason": "env file not found"}
    with pytest.raises(SecureEgressError):
        configured_public_egress_proxy()


def test_default_env_file_is_repository_root():
    assert runtime_config.DEFAULT_ENV_FILE == Path(__file__).resolve().parents[1] / ".env"


# 9b. application bootstrap: the CLI entry point loads .env before any work
def test_cli_entry_point_loads_env_before_running(tmp_path, monkeypatch, capsys):
    env_file = _write_env(tmp_path, f"export {NAME}={SENTINEL_PROXY}\n")
    monkeypatch.setattr(runtime_config, "DEFAULT_ENV_FILE", env_file)
    monkeypatch.setattr(sys, "argv", ["sycophancy-search", "egress-check"])
    with pytest.raises(SystemExit) as excinfo:
        cli.main()
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert json.loads(out)["valid"] is True
    assert SENTINEL_PROXY not in out and "sentinel-proxy" not in out


def test_cli_egress_check_fails_closed_without_configuration(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runtime_config, "DEFAULT_ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(sys, "argv", ["sycophancy-search", "egress-check"])
    with pytest.raises(SystemExit) as excinfo:
        cli.main()
    assert excinfo.value.code == 2
    status = json.loads(capsys.readouterr().out)
    assert status["valid"] is False and status["env_file"]["found"] is False


def test_link_audit_entry_point_loads_env(monkeypatch):
    from sycophancy_search import browser_compatibility
    calls = []
    monkeypatch.setattr(runtime_config, "load_local_env", lambda *a, **k: calls.append(True))
    monkeypatch.setattr(sys, "argv", ["sycophancy-link-audit", "--help"])
    with pytest.raises(SystemExit):
        browser_compatibility.main()
    assert calls == [True]


# 10. diagnostics never expose the value
@pytest.mark.parametrize("env_text, shell_value", [
    (f"{NAME}={SENTINEL_PROXY}\n", None),
    (f"{NAME}={SENTINEL_PROXY}\n", ""),
    (f"{NAME}={SENTINEL_PROXY}\n", "http://other-sentinel-9c1d.example:3128"),
    (f"YCO_PUBLIC_EGRESS_PROXY={SENTINEL_PROXY}\n", None),
    (f"{NAME}= {SENTINEL_PROXY}\n", None),
    (f'{NAME}="http://user:hunter2@sentinel-proxy-7f3a.example:3128"\n', None),
])
def test_diagnostics_never_expose_proxy_value(tmp_path, monkeypatch, env_text, shell_value):
    env_file = _write_env(tmp_path, env_text)
    environ = {} if shell_value is None else {NAME: shell_value}
    status = runtime_config.proxy_configuration_status(environ=environ, env_file=env_file)
    rendered = json.dumps(status)
    for secret in ("sentinel-proxy-7f3a", "other-sentinel-9c1d", "hunter2", "user:"):
        assert secret not in rendered
    assert "_raw" not in status["env_file"]


def test_diagnostics_explain_unloaded_env_file(tmp_path):
    env_file = _write_env(tmp_path, f"{NAME}={SENTINEL_PROXY}\n")
    status = runtime_config.proxy_configuration_status(environ={}, env_file=env_file)
    assert status["valid"] is False
    assert status["env_file"]["variable"]["valid"] is True
    assert any("did not load it" in hint for hint in status["hints"])


def test_diagnostics_flag_empty_shell_value_masking_env_file(tmp_path):
    env_file = _write_env(tmp_path, f"{NAME}={SENTINEL_PROXY}\n")
    status = runtime_config.proxy_configuration_status(environ={NAME: ""}, env_file=env_file)
    assert status["valid"] is False
    assert any("empty value" in hint for hint in status["hints"])
    assert status["process_matches_env_file"] is False


def test_diagnostics_report_empty_env_file_entry(tmp_path):
    env_file = _write_env(tmp_path, f"{NAME}=\n")
    status = runtime_config.proxy_configuration_status(environ={}, env_file=env_file)
    assert status["env_file"]["defines_variable"] is True
    assert status["env_file"]["variable"]["empty"] is True
    assert status["env_file"]["variable"]["valid"] is False


def test_model_client_bootstrap_loads_proxy_from_repository_env(tmp_path, monkeypatch):
    env_file = _write_env(tmp_path, f"{NAME}={SENTINEL_PROXY}\n")
    monkeypatch.setattr(runtime_config, "DEFAULT_ENV_FILE", env_file)
    from sycophancy_search.model_orchestration import OpenAICompatibleClient

    # Construction must load configuration without making a network request.
    OpenAICompatibleClient(
        endpoint="https://api.example.com/v1",
        api_key="test-key",
        model="test-model",
    )
    assert configured_public_egress_proxy() == SENTINEL_PROXY


# Live smoke harness: deterministic checks of its summary logic (no network).
def _load_smoke_module():
    path = Path(__file__).resolve().parents[1] / "scripts" / "ops" / "live_provider_smoke.py"
    spec = importlib.util.spec_from_file_location("live_provider_smoke", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_live_smoke_makes_no_request_without_proxy(tmp_path, monkeypatch):
    smoke = _load_smoke_module()
    monkeypatch.setattr(runtime_config, "DEFAULT_ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(smoke, "proxy_configuration_status",
                        lambda: runtime_config.proxy_configuration_status(env_file=tmp_path / ".env"))
    def _fail(*a, **k):
        raise AssertionError("no provider request may be attempted without a valid proxy")
    report = smoke.run("hypertension AND stroke", 5, search_all=_fail)
    assert report["result"] == "BLOCKED_PROXY_NOT_CONFIGURED" and report["providers"] == []
    assert report["pubmed"]["status"] == "NOT_IMPLEMENTED"


def test_live_smoke_cache_hits_never_count_as_live(monkeypatch):
    smoke = _load_smoke_module()
    monkeypatch.setenv(NAME, SENTINEL_PROXY)
    row = {"title": "T", "doi": "10.1/x", "abstract": "a", "source": "Crossref", "url": "u", "year": 2020}
    def fake(query, per_provider, providers, return_diagnostics):
        name = providers[0]
        r = dict(row, source=name)
        return [r], [], [{"status": "success", "http_statuses": [200] if name == "Crossref" else [],
                          "cache_hits": 0 if name == "Crossref" else 1}]
    report = smoke.run("q", 5, search_all=fake)
    by = {p["provider"]: p for p in report["providers"]}
    assert by["Crossref"]["live_pass"] is True and by["Crossref"]["with_doi"] == 1
    assert by["Europe PMC"]["reached_provider"] is False and by["Europe PMC"]["live_pass"] is False
    assert report["result"] == "FAIL"
    assert SENTINEL_PROXY not in json.dumps(report)
