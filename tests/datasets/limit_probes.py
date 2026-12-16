"""Worker functions for the DS-09 limit tests (must be importable by a fresh interpreter)."""
import os
import time


def sleep_then_return(seconds: float, value: str) -> str:
    time.sleep(seconds)
    return value


def hold_memory(megabytes: int, seconds: float) -> int:
    block = bytearray(megabytes * 1024 * 1024)
    for i in range(0, len(block), 4096):  # touch every page so it is resident
        block[i] = 1
    time.sleep(seconds)
    return len(block)


def raise_value_error(message: str) -> None:
    raise ValueError(message)


def hard_exit(code: int) -> None:
    os._exit(code)


def spin_forever() -> None:
    while True:
        pass
