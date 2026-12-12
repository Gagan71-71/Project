"""Concurrency and pacing regressions for Semantic Scholar's account-wide quota."""
from concurrent.futures import ThreadPoolExecutor
from sycophancy_search import providers


def test_semantic_scholar_requests_are_spaced_by_one_second(monkeypatch):
    clock = [100.0]
    sleeps = []

    def fake_sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(providers.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(providers.time, "sleep", fake_sleep)
    monkeypatch.setattr(providers, "_SEMANTIC_SCHOLAR_LAST_REQUEST_AT", None)

    providers._pace_semantic_scholar_request("api.semanticscholar.org")
    providers._pace_semantic_scholar_request("api.semanticscholar.org")

    assert sleeps == [1.0]


def test_non_semantic_scholar_providers_are_not_delayed(monkeypatch):
    with __import__("unittest.mock", fromlist=["patch"]).patch.object(providers.time, "sleep") as sleep:
        providers._pace_semantic_scholar_request("api.openalex.org")
    sleep.assert_not_called()


def test_concurrent_semantic_scholar_callers_share_the_rate_lock(monkeypatch):
    clock = [50.0]
    sleeps = []

    def fake_sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(providers.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(providers.time, "sleep", fake_sleep)
    monkeypatch.setattr(providers, "_SEMANTIC_SCHOLAR_LAST_REQUEST_AT", None)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(providers._pace_semantic_scholar_request,
                      ["api.semanticscholar.org"] * 4))

    assert len(sleeps) == 3
    assert all(delay >= 1.0 for delay in sleeps)
