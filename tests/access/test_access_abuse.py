"""Rate limits, quotas, upload limits and the concurrency budget."""
from __future__ import annotations

import pytest

from sycophancy_search.access_control import AbuseControls, LimitExceeded, UploadTooLarge
from sycophancy_search.access_control.abuse import MB, profiles_from_env

from conftest import Clock


@pytest.fixture
def abuse():
    clock = Clock()
    controls = AbuseControls(monotonic=clock.monotonic, wallclock=clock)
    controls.clock = clock
    return controls


def test_sliding_window(abuse):
    for _ in range(60):
        abuse.check_request("u", "tester")
    with pytest.raises(LimitExceeded) as caught:
        abuse.check_request("u", "tester")
    assert caught.value.retry_after >= 1
    abuse.check_request("other-user", "tester")  # per user
    abuse.clock.advance(seconds=60)
    abuse.check_request("u", "tester")


def test_daily_quota_resets_at_utc_midnight(abuse):
    limit = abuse.profile("tester").daily_expensive
    for i in range(limit):
        abuse.check_request("u", "tester", expensive=True)
        abuse.clock.advance(seconds=11)  # stay under the per-minute limit
    with pytest.raises(LimitExceeded) as caught:
        abuse.check_request("u", "tester", expensive=True)
    assert "resets" in caught.value.public_message
    abuse.clock.advance(days=1)
    abuse.check_request("u", "tester", expensive=True)


def test_upload_limits_by_role_and_daily_volume(abuse):
    with pytest.raises(UploadTooLarge):
        abuse.check_upload("u", "tester", 10 * MB + 1)
    abuse.check_upload("r", "researcher", 10 * MB + 1)  # researcher limit is higher
    with pytest.raises(ValueError):
        abuse.check_upload("u", "tester", 0)
    for _ in range(10):
        abuse.check_upload("u", "tester", 10 * MB)
    with pytest.raises(LimitExceeded):
        abuse.check_upload("u", "tester", 1)


def test_unknown_role_gets_tightest_profile(abuse):
    assert abuse.profile("ghost") == abuse.profile("tester")


def test_concurrency_budget_is_released(abuse):
    with abuse.expensive_slot("u", "tester"):
        with pytest.raises(LimitExceeded):
            with abuse.expensive_slot("u", "tester"):
                pass
        with abuse.expensive_slot("v", "tester"):  # other users unaffected
            pass
    with abuse.expensive_slot("u", "tester"):
        pass
    assert abuse.concurrency.active("u") == 0


def test_global_concurrency_cap():
    controls = AbuseControls(global_concurrency=2)
    with controls.expensive_slot("a", "operator"), controls.expensive_slot("b", "operator"):
        with pytest.raises(LimitExceeded):
            with controls.expensive_slot("c", "operator"):
                pass


def test_profiles_from_env_overrides_and_validation():
    profiles = profiles_from_env({"FORMIDABLE_TESTER_DAILY_EXPENSIVE": "5"})
    assert profiles["tester"].daily_expensive == 5 and profiles["researcher"].daily_expensive == 400
    with pytest.raises(ValueError):
        profiles_from_env({"FORMIDABLE_TESTER_MAX_UPLOAD_BYTES": "0"})
