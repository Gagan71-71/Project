"""CONTROLLED SYNTHETIC FAILURE for the CI self-test (branch feature/qa-selftest-failure-2026-12-09).

Exists only on the self-test failure branch to prove that a failing test triggers the
failure debugger. Never merge this file.
"""


def test_qa_selftest_synthetic_failure():
    observed = sum([1, 1])
    assert observed == 3, "deliberate synthetic failure for the CI self-test"
