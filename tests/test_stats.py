import time
from collections import deque

import pytest

from web import stats


@pytest.fixture(autouse=True)
def fresh_stats(monkeypatch):
    monkeypatch.setattr(stats, "BOT_START_TIME", None)
    monkeypatch.setattr(stats, "_command_timestamps", deque(maxlen=5000))


def test_uptime_is_zero_before_start():
    assert stats.uptime_seconds() == 0.0


def test_uptime_after_start(monkeypatch):
    monkeypatch.setattr(stats.time, "time", lambda: 1000.0)
    stats.mark_started()
    monkeypatch.setattr(stats.time, "time", lambda: 1060.0)

    assert stats.uptime_seconds() == 60.0


def test_commands_run_today_counts_only_since_local_midnight():
    local_now = time.localtime()
    midnight = time.mktime((local_now.tm_year, local_now.tm_mon, local_now.tm_mday, 0, 0, 0, 0, 0, -1))
    stats._command_timestamps.extend([midnight - 60, midnight, time.time()])

    assert stats.commands_run_today() == 2


def test_record_command_use():
    stats.record_command_use()
    stats.record_command_use()
    assert stats.commands_run_today() == 2


def test_command_log_is_bounded():
    for _ in range(5001):
        stats.record_command_use()
    assert len(stats._command_timestamps) == 5000


class TestHourlyHistory:
    NOW = 1_700_000_000.0

    @pytest.fixture(autouse=True)
    def frozen_time(self, monkeypatch):
        monkeypatch.setattr(stats.time, "time", lambda: self.NOW)

    def test_returns_one_bucket_per_hour(self):
        history = stats.hourly_history(6)
        assert len(history) == 6
        assert all(bucket["count"] == 0 for bucket in history)
        assert all(bucket["label"].endswith(":00") for bucket in history)

    def test_places_timestamps_into_buckets(self):
        current_hour = [self.NOW - 10, self.NOW - 1800]
        previous_hour = [self.NOW - 3600 - 5]
        oldest_hour = [self.NOW - 23.5 * 3600]
        stats._command_timestamps.extend(current_hour + previous_hour + oldest_hour)

        counts = [bucket["count"] for bucket in stats.hourly_history(24)]

        assert counts[-1] == 2
        assert counts[-2] == 1
        assert counts[0] == 1
        assert sum(counts) == 4

    def test_ignores_too_old_and_future_timestamps(self):
        stats._command_timestamps.extend([self.NOW - 25 * 3600, self.NOW + 60])
        assert sum(bucket["count"] for bucket in stats.hourly_history(24)) == 0
