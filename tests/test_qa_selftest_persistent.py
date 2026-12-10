"""CONTROLLED SYNTHETIC PERSISTENT 'TRANSIENT' FAILURE for the CI self-test
(branch feature/qa-selftest-persistent-2026-12-09). Never merge.

Always fails with a network-reset signature, to prove the debugger re-runs a
transient failure at most once and then stops.
"""


def test_qa_selftest_persistent_network_reset():
    raise ConnectionResetError("[Errno 104] Connection reset by peer (synthetic persistent failure for CI self-test)")
