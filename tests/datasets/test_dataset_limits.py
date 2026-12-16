"""DS-09: size, time, memory and concurrency limits with safe termination."""
import threading
import time

import pytest

import limit_probes
from sycophancy_search import dataset_upload as du
from sycophancy_search.dataset_limits import (ConcurrencyGate, ProcessLimits, ResourceLimitExceeded,
                                              bounded_process_upload_table, gate_for, isolation_enabled,
                                              memory_measurable, process_limits_from_env, run_bounded)

FAST = ProcessLimits(timeout_s=20, max_memory_bytes=512 * 2**20, max_concurrent=8)


def test_isolated_parse_returns_profile_and_run_report():
    table = bounded_process_upload_table(b"a,b\n1,2\n", "x.csv", process_limits=FAST, isolate=True)
    assert table["profile"]["row_count"] == 1 and table["rows"] == [["1", "2"]]
    report = table["limits"]
    assert report["isolated_process"] and report["elapsed_s"] < 20
    assert report["memory_enforced"] == memory_measurable()


def test_refusals_inside_the_worker_keep_their_type_and_code():
    with pytest.raises(du.RefusedFileTypeError) as info:
        bounded_process_upload_table(b"\x7fELF" + b"\x00" * 60, "x.csv", process_limits=FAST, isolate=True)
    assert info.value.code == "refused_file_type"


def test_timeout_kills_the_worker_and_returns_nothing():
    started = time.monotonic()
    with pytest.raises(ResourceLimitExceeded) as info:
        run_bounded(limit_probes.sleep_then_return, 30, "late", limits=ProcessLimits(timeout_s=0.5))
    assert info.value.code == "timeout" and "Nothing was saved" in str(info.value)
    assert time.monotonic() - started < 10


def test_cpu_bound_loop_is_stopped_by_the_timeout():
    with pytest.raises(ResourceLimitExceeded) as info:
        run_bounded(limit_probes.spin_forever, limits=ProcessLimits(timeout_s=0.5))
    assert info.value.code == "timeout"


@pytest.mark.skipif(not memory_measurable(), reason="no way to read a child's resident memory on this platform")
def test_memory_limit_kills_the_worker():
    with pytest.raises(ResourceLimitExceeded) as info:
        run_bounded(limit_probes.hold_memory, 200, 10, limits=ProcessLimits(timeout_s=20, max_memory_bytes=64 * 2**20))
    assert info.value.code == "memory_limit"


def test_worker_exceptions_are_reraised_and_crashes_are_reported():
    with pytest.raises(ValueError, match="boom"):
        run_bounded(limit_probes.raise_value_error, "boom", limits=FAST)
    with pytest.raises(ResourceLimitExceeded) as info:
        run_bounded(limit_probes.hard_exit, 3, limits=FAST)
    assert info.value.code == "worker_failed" and "exit code 3" in str(info.value)


def test_concurrency_gate_refuses_instead_of_queueing():
    gate = ConcurrencyGate(1)
    gate.acquire(0)
    with pytest.raises(ResourceLimitExceeded) as info:
        gate.acquire(0)
    assert info.value.code == "busy"
    with pytest.raises(ResourceLimitExceeded):
        gate.acquire(0.05)
    gate.release()
    gate.acquire(0)
    gate.release()


def test_concurrent_parses_beyond_the_limit_are_refused_busy():
    limits = ProcessLimits(timeout_s=20, max_concurrent=1)
    gate_for(1)  # shared per slot count
    results, errors = [], []

    def slow():
        try:
            results.append(run_bounded(limit_probes.sleep_then_return, 1.5, "done", limits=limits)[0])
        except ResourceLimitExceeded as exc:
            errors.append(exc.code)

    first = threading.Thread(target=slow)
    first.start()
    deadline = time.monotonic() + 5
    while gate_for(1).in_use == 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    slow()  # second call while the first holds the only slot
    first.join()
    assert results == ["done"] and errors == ["busy"]
    assert gate_for(1).in_use == 0  # slot released after the run


def test_non_isolated_mode_still_applies_concurrency_and_says_so():
    table = bounded_process_upload_table(b"a\n1\n", "x.csv", process_limits=FAST, isolate=False)
    assert table["limits"]["isolated_process"] is False and table["limits"]["memory_enforced"] is False


def test_limits_from_env_are_clamped():
    env = {"FORMIDABLE_DATASET_TIMEOUT_S": "5", "FORMIDABLE_DATASET_MAX_MEMORY_MB": "256",
           "FORMIDABLE_DATASET_MAX_CONCURRENT": "3"}
    limits = process_limits_from_env(env)
    assert (limits.timeout_s, limits.max_memory_bytes, limits.max_concurrent) == (5.0, 256 * 2**20, 3)
    bad = process_limits_from_env({"FORMIDABLE_DATASET_TIMEOUT_S": "-1", "FORMIDABLE_DATASET_MAX_MEMORY_MB": "x",
                                   "FORMIDABLE_DATASET_MAX_CONCURRENT": "1000"})
    assert bad == ProcessLimits()
    assert isolation_enabled({}) and not isolation_enabled({"FORMIDABLE_DATASET_ISOLATE": "0"})


@pytest.mark.parametrize("kwargs", [{"timeout_s": 0}, {"max_memory_bytes": 1024}, {"max_concurrent": 0},
                                    {"wait_s": -1}])
def test_invalid_limits_refused(kwargs):
    with pytest.raises(ValueError):
        ProcessLimits(**kwargs)
