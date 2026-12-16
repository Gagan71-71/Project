"""Time, memory and concurrency limits for dataset parsing, with safe termination.

Size, row, column and cell limits are enforced inside the readers. This module adds the
limits a reader cannot enforce on itself:

* **time**: parsing runs in a separate worker process; past ``timeout_s`` the worker is
  killed and :class:`ResourceLimitExceeded` (``code="timeout"``) is raised;
* **memory**: the parent samples the worker's resident memory (Linux ``/proc`` or, when it is
  installed, ``psutil``) and kills it above ``max_memory_bytes`` (``code="memory_limit"``).
  Where neither is available the result says ``memory_enforced: False`` instead of
  pretending; a CPU-time rlimit in the worker is a backstop for runaway loops;
* **concurrency**: at most ``max_concurrent`` parses run at once in this process; a request
  that cannot get a slot within ``wait_s`` is refused with ``code="busy"`` instead of queueing
  without bound.

A killed worker leaves nothing behind: it writes no files, and the parent gets no partial
result. Limits come from :class:`ProcessLimits` or the ``FORMIDABLE_DATASET_*`` environment
variables described in :func:`process_limits_from_env`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping
import multiprocessing
import os
import threading
import time

from .dataset_upload import DatasetUploadError, UploadLimits, process_upload_table

ENV_TIMEOUT = "FORMIDABLE_DATASET_TIMEOUT_S"
ENV_MEMORY = "FORMIDABLE_DATASET_MAX_MEMORY_MB"
ENV_CONCURRENT = "FORMIDABLE_DATASET_MAX_CONCURRENT"
ENV_ISOLATE = "FORMIDABLE_DATASET_ISOLATE"
_POLL_S = 0.02


class ResourceLimitExceeded(DatasetUploadError):
    """Parsing was stopped by a time, memory or concurrency limit (``code`` says which)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code

    def __reduce__(self):
        return (ResourceLimitExceeded, (self.code, str(self)))


@dataclass(frozen=True)
class ProcessLimits:
    timeout_s: float = 60.0
    max_memory_bytes: int = 1024 * 1024 * 1024
    max_concurrent: int = 2
    wait_s: float = 0.0

    def __post_init__(self):
        if not 0 < self.timeout_s <= 3600:
            raise ValueError("timeout_s must be between 0 and 3600 seconds.")
        if self.max_memory_bytes < 16 * 1024 * 1024:
            raise ValueError("max_memory_bytes must be at least 16 MB.")
        if not 1 <= self.max_concurrent <= 64:
            raise ValueError("max_concurrent must be between 1 and 64.")
        if self.wait_s < 0:
            raise ValueError("wait_s must not be negative.")


def process_limits_from_env(env: Mapping[str, str] | None = None) -> ProcessLimits:
    """Read limits from the environment; unusable values fall back to the defaults."""
    env = os.environ if env is None else env
    base = ProcessLimits()

    def number(name: str, default: float, cast, low: float, high: float):
        try:
            value = cast(str(env.get(name, "")).strip())
        except ValueError:
            return default
        return value if low <= value <= high else default

    return ProcessLimits(timeout_s=number(ENV_TIMEOUT, base.timeout_s, float, 1, 3600),
                         max_memory_bytes=int(number(ENV_MEMORY, base.max_memory_bytes // 2**20, int, 16,
                                                     65536)) * 2**20,
                         max_concurrent=int(number(ENV_CONCURRENT, base.max_concurrent, int, 1, 64)))


def isolation_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Worker-process isolation is on unless ``FORMIDABLE_DATASET_ISOLATE=0``."""
    return str((os.environ if env is None else env).get(ENV_ISOLATE, "1")).strip() != "0"


class ConcurrencyGate:
    """A bounded number of slots; ``acquire`` refuses instead of waiting past ``wait_s``."""

    def __init__(self, slots: int):
        self.slots = slots
        self._semaphore = threading.BoundedSemaphore(slots)
        self._lock = threading.Lock()
        self.in_use = 0

    def acquire(self, wait_s: float) -> None:
        got = self._semaphore.acquire(timeout=wait_s) if wait_s > 0 else self._semaphore.acquire(blocking=False)
        if not got:
            raise ResourceLimitExceeded("busy", f"{self.slots} dataset(s) are already being processed; try again "
                                                "when they finish.")
        with self._lock:
            self.in_use += 1

    def release(self) -> None:
        with self._lock:
            self.in_use -= 1
        self._semaphore.release()


_GATES: dict[int, ConcurrencyGate] = {}
_GATES_LOCK = threading.Lock()


def gate_for(slots: int) -> ConcurrencyGate:
    with _GATES_LOCK:
        if slots not in _GATES:
            _GATES[slots] = ConcurrencyGate(slots)
        return _GATES[slots]


def _rss_bytes(pid: int) -> int | None:
    try:
        with open(f"/proc/{pid}/status", encoding="ascii", errors="ignore") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    try:
        import psutil  # optional; not a declared dependency
    except ImportError:
        return None
    try:
        return int(psutil.Process(pid).memory_info().rss)
    except Exception:  # process gone or not inspectable
        return None


def memory_measurable() -> bool:
    return _rss_bytes(os.getpid()) is not None


def _worker(conn, func: Callable[..., Any], args: tuple, kwargs: dict, cpu_seconds: int) -> None:
    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_CPU)
        limit = cpu_seconds if hard == resource.RLIM_INFINITY else min(cpu_seconds, hard)
        resource.setrlimit(resource.RLIMIT_CPU, (limit, hard))
    except (ImportError, ValueError, OSError):
        pass
    try:
        conn.send(("ok", func(*args, **kwargs)))
    except BaseException as exc:  # report every failure to the parent instead of dying silently
        try:
            conn.send(("error", exc))
        except Exception:
            conn.send(("error", RuntimeError(f"{type(exc).__name__}: {exc}")))
    finally:
        conn.close()


def run_bounded(func: Callable[..., Any], *args: Any, limits: ProcessLimits | None = None,
                **kwargs: Any) -> tuple[Any, dict[str, Any]]:
    """Run ``func(*args, **kwargs)`` in a worker process within the limits.

    ``func`` must be importable at module level (it is sent to a fresh interpreter).
    Returns ``(result, report)``; raises :class:`ResourceLimitExceeded` when a limit stops it,
    or re-raises the worker's own exception.
    """
    limits = limits or process_limits_from_env()
    gate = gate_for(limits.max_concurrent)
    gate.acquire(limits.wait_s)
    started = time.monotonic()
    peak, measured = 0, False
    ctx = multiprocessing.get_context("spawn")
    receiver, sender = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_worker, args=(sender, func, args, kwargs, int(limits.timeout_s) + 2), daemon=True)
    try:
        proc.start()
        sender.close()
        message = None
        while True:
            if receiver.poll(_POLL_S):
                try:
                    message = receiver.recv()
                except EOFError:
                    message = None
                break
            elapsed = time.monotonic() - started
            rss = _rss_bytes(proc.pid) if proc.pid else None
            if rss is not None:
                measured = True
                peak = max(peak, rss)
                if rss > limits.max_memory_bytes:
                    _kill(proc)
                    raise ResourceLimitExceeded(
                        "memory_limit", f"Parsing used more than {limits.max_memory_bytes // 2**20} MB of memory and "
                                        "was stopped. Nothing was saved.")
            if elapsed > limits.timeout_s:
                _kill(proc)
                raise ResourceLimitExceeded("timeout", f"Parsing took longer than {limits.timeout_s:g} seconds and "
                                                       "was stopped. Nothing was saved.")
            if not proc.is_alive() and not receiver.poll(0):
                break
        proc.join(timeout=5)
        if proc.is_alive():
            _kill(proc)
        report = {"elapsed_s": round(time.monotonic() - started, 3), "peak_rss_bytes": peak if measured else None,
                  "memory_enforced": measured, "timeout_s": limits.timeout_s,
                  "max_memory_bytes": limits.max_memory_bytes, "max_concurrent": limits.max_concurrent,
                  "isolated_process": True}
        if message is None:
            code = proc.exitcode
            raise ResourceLimitExceeded("worker_failed", "The parsing worker stopped unexpectedly"
                                        + (f" (exit code {code})" if code is not None else "") + ". Nothing was saved.")
        status, payload = message
        if status == "error":
            raise payload
        return payload, report
    finally:
        receiver.close()
        if proc.is_alive():
            _kill(proc)
        gate.release()


def _kill(proc) -> None:
    proc.kill()
    proc.join(timeout=5)


def _upload_table_worker(data: bytes, file_name: str, upload_limits: UploadLimits | None) -> dict[str, Any]:
    return process_upload_table(data, file_name, limits=upload_limits)


def bounded_process_upload_table(data: bytes, file_name: str, *, upload_limits: UploadLimits | None = None,
                                 process_limits: ProcessLimits | None = None,
                                 isolate: bool | None = None) -> dict[str, Any]:
    """:func:`dataset_upload.process_upload_table` within time, memory and concurrency limits.

    The returned table gains ``"limits"``, the run report. With isolation switched off
    (``FORMIDABLE_DATASET_ISOLATE=0``) only the concurrency limit applies and the report says so.
    """
    limits = process_limits or process_limits_from_env()
    if isolate is None:
        isolate = isolation_enabled()
    if isolate:
        table, report = run_bounded(_upload_table_worker, data, file_name, upload_limits, limits=limits)
        table["limits"] = report
        return table
    gate = gate_for(limits.max_concurrent)
    gate.acquire(limits.wait_s)
    started = time.monotonic()
    try:
        table = process_upload_table(data, file_name, limits=upload_limits)
    finally:
        gate.release()
    table["limits"] = {"elapsed_s": round(time.monotonic() - started, 3), "peak_rss_bytes": None,
                       "memory_enforced": False, "timeout_s": None, "max_memory_bytes": None,
                       "max_concurrent": limits.max_concurrent, "isolated_process": False}
    return table
