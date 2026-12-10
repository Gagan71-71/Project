"""CONTROLLED SYNTHETIC TRANSIENT FAILURE for the CI self-test
(branch feature/qa-selftest-transient-2026-12-09). Never merge.

Fails only on the first attempt of a GitHub Actions run with a network-reset
signature, so the debugger should classify it as transient, re-run the failed
jobs once, and record (without closing the incident) that the re-run passed.
"""
import os


def test_qa_selftest_transient_network_reset():
    if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GITHUB_RUN_ATTEMPT", "1") == "1":
        raise ConnectionResetError("[Errno 104] Connection reset by peer (synthetic transient for CI self-test)")
