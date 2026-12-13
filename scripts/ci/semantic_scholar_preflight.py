#!/usr/bin/env python3
"""Authenticated Semantic Scholar pre-flight through the restricted proxy.

Before run 49043870172 (attempt 3) this was a single curl call: one transient
HTTP 429 -- which Semantic Scholar returns routinely, even for valid keys --
aborted the whole real-corpus benchmark before retrieval started.

Policy (fails closed):
  * 200                      -> pass.
  * 401 / 403                -> fail at once: the key is wrong or revoked.
  * 429, 5xx, network errors -> retry with backoff, honouring Retry-After
                                (capped), up to MAX_ATTEMPTS; then fail.
  * anything else            -> fail at once.

Never prints the key, the proxy URL or any response body.
"""
from __future__ import annotations

import os
import sys
import time
import urllib.error
import urllib.request
from typing import Callable, Optional, Tuple

URL = "https://api.semanticscholar.org/graph/v1/paper/search?query=machine%20learning&limit=1"
MAX_ATTEMPTS = 5
BASE_DELAY_S = 5.0
MAX_DELAY_S = 60.0
RETRYABLE = {429, 500, 502, 503, 504}
AUTH_FAILURE = {401, 403}

# fetch() returns (http_status, retry_after_header); status 0 = network error.
Fetch = Callable[[], Tuple[int, Optional[str]]]


def retry_delay(attempt: int, retry_after: Optional[str]) -> float:
    if retry_after:
        try:
            return max(0.0, min(float(retry_after), MAX_DELAY_S))
        except ValueError:
            pass  # HTTP-date form or junk: fall back to exponential backoff.
    return min(BASE_DELAY_S * (2 ** (attempt - 1)), MAX_DELAY_S)


def run_preflight(fetch: Fetch, sleep: Callable[[float], None] = time.sleep,
                  log: Callable[[str], None] = print) -> bool:
    for attempt in range(1, MAX_ATTEMPTS + 1):
        status, retry_after = fetch()
        if status == 200:
            log(f"Authenticated Semantic Scholar API preflight passed (attempt {attempt}).")
            return True
        if status in AUTH_FAILURE:
            log(f"::error::Semantic Scholar rejected the API key (HTTP {status}). "
                "Check the SEMANTIC_SCHOLAR_API_KEY secret. Retrieval was not started.")
            return False
        if status not in RETRYABLE and status != 0:
            log(f"::error::Unexpected Semantic Scholar preflight status HTTP {status}. "
                "Retrieval was not started.")
            return False
        if attempt == MAX_ATTEMPTS:
            break
        delay = retry_delay(attempt, retry_after)
        shown = "network error" if status == 0 else f"HTTP {status}"
        log(f"Semantic Scholar preflight attempt {attempt}/{MAX_ATTEMPTS}: {shown}; "
            f"retrying in {delay:.0f}s.")
        sleep(delay)
    log(f"::error::Semantic Scholar preflight still failing after {MAX_ATTEMPTS} attempts "
        f"(last: {'network error' if status == 0 else f'HTTP {status}'}). "
        "Provider rate limit or outage; retrieval was not started.")
    return False


def _live_fetch(key: str, proxy: str) -> Fetch:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"https": proxy, "http": proxy}))

    def fetch() -> Tuple[int, Optional[str]]:
        req = urllib.request.Request(URL, headers={"x-api-key": key})
        try:
            with opener.open(req, timeout=30) as resp:
                return resp.status, None
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers.get("Retry-After") if exc.headers else None
        except (urllib.error.URLError, OSError):
            return 0, None

    return fetch


def main() -> int:
    key = os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip()
    proxy = os.environ.get("SYCO_PUBLIC_EGRESS_PROXY", "").strip()
    if not key or not proxy:
        print("::error::SEMANTIC_SCHOLAR_API_KEY and SYCO_PUBLIC_EGRESS_PROXY are both required.")
        return 1
    return 0 if run_preflight(_live_fetch(key, proxy)) else 1


if __name__ == "__main__":
    sys.exit(main())
