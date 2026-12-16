"""Per-user abuse controls: rate limits, daily quotas, upload limits, concurrency.

All state is in-process memory with an injectable clock, so it is exact and
deterministic in tests. A restart clears counters, and two server processes
do not share them; that is acceptable for a single-host closed test and is
recorded as a residual risk in docs/TESTER_ACCESS_AND_SECURITY.md.

Limits are per role (``LimitProfile``); an unknown role gets the tester
profile, the tightest one.
"""
from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Iterator, Mapping

from .errors import LimitExceeded, UploadTooLarge

MB = 1024 * 1024


@dataclass(frozen=True)
class LimitProfile:
    requests_per_minute: int
    expensive_per_minute: int      # search, model-backed evidence calls
    daily_requests: int
    daily_expensive: int
    max_upload_bytes: int
    daily_upload_bytes: int
    max_concurrent: int            # simultaneous expensive operations per user


DEFAULT_PROFILES: dict[str, LimitProfile] = {
    "tester": LimitProfile(60, 6, 1000, 60, 10 * MB, 100 * MB, 1),
    "researcher": LimitProfile(120, 20, 5000, 400, 25 * MB, 500 * MB, 2),
    "operator": LimitProfile(240, 40, 10000, 1000, 25 * MB, 1000 * MB, 4),
    "administrator": LimitProfile(240, 40, 10000, 1000, 25 * MB, 1000 * MB, 4),
}
# Sign-in and invite redemption, keyed by client address.
AUTH_ATTEMPTS_PER_MINUTE = 10


def profiles_from_env(env: Mapping[str, str] | None = None) -> dict[str, LimitProfile]:
    """``FORMIDABLE_TESTER_DAILY_EXPENSIVE=30`` style overrides (positive integers only)."""
    env = os.environ if env is None else env
    out = dict(DEFAULT_PROFILES)
    for role, profile in DEFAULT_PROFILES.items():
        values = profile.__dict__.copy()
        for field in values:
            raw = str(env.get(f"FORMIDABLE_{role.upper()}_{field.upper()}", "")).strip()
            if raw:
                number = int(raw)
                if number <= 0:
                    raise ValueError(f"FORMIDABLE_{role.upper()}_{field.upper()} must be positive")
                values[field] = number
        out[role] = LimitProfile(**values)
    return out


class SlidingWindowLimiter:
    """At most ``limit`` events per ``window`` seconds per key."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float = 60.0) -> None:
        now = self.clock()
        with self._lock:
            events = self._events[key]
            while events and events[0] <= now - window:
                events.popleft()
            if len(events) >= limit:
                retry = max(1, int(events[0] + window - now) + 1)
                raise LimitExceeded(f"rate limit {limit}/{window:g}s for {key}", retry_after=retry)
            events.append(now)


class DailyQuota:
    """Counter that resets at UTC midnight."""

    def __init__(self, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.clock = clock
        self._used: dict[tuple[str, str], int] = defaultdict(int)
        self._lock = threading.Lock()

    def consume(self, key: str, amount: int, limit: int, *, what: str = "requests") -> int:
        day = self.clock().astimezone(timezone.utc).date().isoformat()
        with self._lock:
            used = self._used[(day, key)]
            if used + amount > limit:
                raise LimitExceeded(f"daily {what} quota {limit} reached for {key}",
                                    public_message=f"Daily {what} limit reached. It resets at 00:00 UTC.")
            self._used[(day, key)] = used + amount
            return limit - used - amount

    def used(self, key: str) -> int:
        day = self.clock().astimezone(timezone.utc).date().isoformat()
        return self._used.get((day, key), 0)


class ConcurrencyBudget:
    """Non-blocking per-user and global slots for expensive work."""

    def __init__(self, global_limit: int = 8):
        self.global_limit = global_limit
        self._active: dict[str, int] = defaultdict(int)
        self._total = 0
        self._lock = threading.Lock()

    @contextmanager
    def slot(self, key: str, per_user_limit: int) -> Iterator[None]:
        with self._lock:
            if self._active[key] >= per_user_limit or self._total >= self.global_limit:
                raise LimitExceeded(f"concurrency budget exhausted for {key}",
                                    retry_after=5,
                                    public_message="Another request of yours is still running. Try again shortly.")
            self._active[key] += 1
            self._total += 1
        try:
            yield
        finally:
            with self._lock:
                self._active[key] -= 1
                self._total -= 1

    def active(self, key: str) -> int:
        return self._active.get(key, 0)


class AbuseControls:
    """Facade used by the API server and the Streamlit app."""

    def __init__(self, profiles: dict[str, LimitProfile] | None = None, *,
                 monotonic: Callable[[], float] = time.monotonic,
                 wallclock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 global_concurrency: int = 8):
        self.profiles = profiles or dict(DEFAULT_PROFILES)
        self.rate = SlidingWindowLimiter(monotonic)
        self.quota = DailyQuota(wallclock)
        self.concurrency = ConcurrencyBudget(global_concurrency)

    def profile(self, role: str | None) -> LimitProfile:
        return self.profiles.get(str(role), self.profiles["tester"])

    def check_request(self, user_id: str, role: str | None, *, expensive: bool = False) -> None:
        profile = self.profile(role)
        self.rate.hit(f"req:{user_id}", profile.requests_per_minute)
        if expensive:
            self.rate.hit(f"exp:{user_id}", profile.expensive_per_minute)
        self.quota.consume(f"req:{user_id}", 1, profile.daily_requests)
        if expensive:
            self.quota.consume(f"exp:{user_id}", 1, profile.daily_expensive, what="analysis")

    def check_auth_attempt(self, client: str) -> None:
        self.rate.hit(f"auth:{client}", AUTH_ATTEMPTS_PER_MINUTE)

    def check_upload(self, user_id: str, role: str | None, size: int) -> None:
        profile = self.profile(role)
        if size <= 0:
            raise ValueError("Upload is empty.")
        if size > profile.max_upload_bytes:
            raise UploadTooLarge(f"upload {size} > {profile.max_upload_bytes}",
                                 public_message=f"Upload exceeds the {profile.max_upload_bytes // MB} MB limit for your role.")
        self.quota.consume(f"upload:{user_id}", size, profile.daily_upload_bytes, what="upload volume")

    @contextmanager
    def expensive_slot(self, user_id: str, role: str | None) -> Iterator[None]:
        with self.concurrency.slot(user_id, self.profile(role).max_concurrent):
            yield
