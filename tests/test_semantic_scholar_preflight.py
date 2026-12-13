"""Regression tests for the authenticated Semantic Scholar CI pre-flight.

Run 49043870172 attempt 3: a single HTTP 429 aborted the real-corpus benchmark.
"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("s2_preflight", ROOT / "scripts/ci/semantic_scholar_preflight.py")
pf = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pf)


def _run(responses):
    calls, sleeps, logs = [], [], []
    it = iter(responses)

    def fetch():
        calls.append(1)
        return next(it)

    ok = pf.run_preflight(fetch, sleep=sleeps.append, log=logs.append)
    return ok, len(calls), sleeps, "\n".join(logs)


def test_transient_429_is_retried_and_honours_retry_after():
    ok, calls, sleeps, _ = _run([(429, "3"), (429, None), (200, None)])
    assert ok and calls == 3
    assert sleeps == [3.0, 10.0]  # Retry-After, then exponential (5 * 2**1)


def test_retry_after_is_capped():
    ok, _, sleeps, _ = _run([(429, "9999"), (200, None)])
    assert ok and sleeps == [pf.MAX_DELAY_S]


def test_persistent_429_fails_closed_after_bounded_attempts():
    ok, calls, sleeps, log = _run([(429, None)] * 10)
    assert not ok and calls == pf.MAX_ATTEMPTS and len(sleeps) == pf.MAX_ATTEMPTS - 1
    assert "retrieval was not started" in log.lower()


def test_bad_key_fails_immediately_without_retry():
    for status in (401, 403):
        ok, calls, sleeps, log = _run([(status, None), (200, None)])
        assert not ok and calls == 1 and sleeps == []
        assert "rejected the API key" in log


def test_network_errors_and_5xx_are_retried():
    ok, calls, _, _ = _run([(0, None), (503, None), (200, None)])
    assert ok and calls == 3


def test_unexpected_status_fails_immediately():
    ok, calls, _, _ = _run([(404, None), (200, None)])
    assert not ok and calls == 1


def test_secrets_are_never_logged(monkeypatch, capsys):
    monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", "sk-SECRET-KEY-123")
    monkeypatch.setenv("SYCO_PUBLIC_EGRESS_PROXY", "http://100.64.0.9:3128")
    monkeypatch.setattr(pf, "_live_fetch", lambda key, proxy: (lambda: (403, None)))
    assert pf.main() == 1
    out = capsys.readouterr().out
    assert "sk-SECRET-KEY-123" not in out and "100.64.0.9" not in out


def test_workflow_uses_the_retrying_preflight():
    wf = (ROOT / ".github/workflows/large-corpus-retrieval-ablation.yml").read_text()
    assert "python scripts/ci/semantic_scholar_preflight.py" in wf
    assert "paper/search?query=machine%20learning&limit=1')\"" not in wf  # old single-shot curl gone
