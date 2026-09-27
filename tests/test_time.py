from datetime import timedelta

import pytest

from utils.time import parse_duration


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("30s", timedelta(seconds=30)),
        ("10m", timedelta(minutes=10)),
        ("2h", timedelta(hours=2)),
        ("7d", timedelta(days=7)),
        ("0m", timedelta(0)),
    ],
)
def test_parses_each_unit(raw, expected):
    assert parse_duration(raw) == expected


@pytest.mark.parametrize("raw", ["  1H ", "1 h", "1h\n"])
def test_is_whitespace_and_case_insensitive(raw):
    assert parse_duration(raw) == timedelta(hours=1)


@pytest.mark.parametrize("raw", ["", "   ", "h", "10", "10w", "-5m", "1.5h", "1h30m", "ten minutes"])
def test_returns_none_for_invalid_input(raw):
    assert parse_duration(raw) is None
