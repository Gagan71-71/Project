"""OpenAlex / Crossref CI pre-flight (synthetic responses; no network)."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("provider_preflight", ROOT / "scripts/ci/provider_preflight.py")
pp = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pp)

KEY = "oa-SECRET-KEY-123"
MAIL = "person@example.edu"


def factory(responses, calls):
    it = iter(responses)

    def make(url, headers, proxy):
        calls.append({"url": url, "headers": dict(headers), "proxy": proxy})
        return lambda: next(it)
    return make


def run(check, env, responses, require=False):
    calls, logs = [], []
    ok = check(env, fetch_factory=factory(responses, calls), sleep=lambda s: None,
               log=logs.append, require=require)
    return ok, calls, "\n".join(logs)


def test_openalex_key_sent_as_header_never_in_url():
    ok, calls, log = run(pp.check_openalex, {"OPENALEX_API_KEY": KEY, "OPENALEX_MAILTO": MAIL,
                                             "SYCO_PUBLIC_EGRESS_PROXY": "http://p:3128"},
                         [(200, None, {})])
    assert ok
    assert calls[0]["headers"]["Authorization"] == f"Bearer {KEY}"
    assert KEY not in calls[0]["url"] and "api_key" not in calls[0]["url"]
    assert calls[0]["proxy"] == "http://p:3128"
    assert "accepted" in log and KEY not in log and MAIL not in log


@pytest.mark.parametrize("status", [401, 403])
def test_openalex_rejected_key_fails_without_retry(status):
    ok, calls, log = run(pp.check_openalex, {"OPENALEX_API_KEY": KEY}, [(status, None, {})] * 5)
    assert not ok and "OPENALEX_API_KEY" in log and KEY not in log


def test_openalex_transient_429_is_retried():
    ok, _, _ = run(pp.check_openalex, {"OPENALEX_API_KEY": KEY}, [(429, "1", {}), (200, None, {})])
    assert ok


def test_openalex_persistent_429_fails_closed():
    ok, _, log = run(pp.check_openalex, {"OPENALEX_API_KEY": KEY}, [(429, None, {})] * 10)
    assert not ok and "OpenAlex" in log


@pytest.mark.parametrize("require,expected", [(False, True), (True, False)])
def test_openalex_missing_key(require, expected):
    ok, calls, log = run(pp.check_openalex, {}, [], require=require)
    assert ok is expected and calls == []


def test_crossref_reports_polite_pool_without_leaking_mail():
    ok, calls, log = run(pp.check_crossref, {"CROSSREF_MAILTO": MAIL},
                         [(200, None, {"x-api-pool": "polite"})])
    assert ok and "polite pool" in log and MAIL not in log
    assert "mailto=" in calls[0]["url"]


def test_crossref_falls_back_to_openalex_mailto():
    ok, calls, _ = run(pp.check_crossref, {"OPENALEX_MAILTO": MAIL}, [(200, None, {})])
    assert ok and "mailto=" in calls[0]["url"]


def test_crossref_non_polite_pool_is_reported():
    ok, _, log = run(pp.check_crossref, {"CROSSREF_MAILTO": MAIL}, [(200, None, {"x-api-pool": "public"})])
    assert ok and "'public' pool" in log


@pytest.mark.parametrize("require,expected", [(False, True), (True, False)])
def test_crossref_missing_mailto(require, expected):
    ok, calls, _ = run(pp.check_crossref, {}, [], require=require)
    assert ok is expected and calls == []


def test_cli_rejects_unknown_provider(capsys):
    assert pp.main(["nope"]) == 2


def test_workflows_wire_provider_settings():
    wf = (ROOT / ".github/workflows/large-corpus-retrieval-ablation.yml").read_text()
    assert wf.count("OPENALEX_API_KEY: ${{ secrets.OPENALEX_API_KEY }}") >= 2
    assert "CROSSREF_MAILTO: ${{ secrets.CROSSREF_MAILTO }}" in wf
    assert "python scripts/ci/provider_preflight.py openalex crossref" in wf
    check = (ROOT / ".github/workflows/provider-key-check.yml").read_text()
    assert "python scripts/ci/provider_preflight.py openalex crossref --require" in check
    import re
    on_block = check.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    triggers = set(re.findall(r"^  ([a-z_]+):", on_block, flags=re.M))
    assert triggers == {"workflow_dispatch", "push"}  # never pull_request
    assert "      - fix/formidable-real-corpus-release-gates-2026-12-12\n" in on_block
