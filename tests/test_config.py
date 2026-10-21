import datetime
import ipaddress
import json
import os
import shutil
import subprocess
import sys
from zoneinfo import ZoneInfo

import pytest

import config


class TestRequireIntEnv:
    def test_unset_returns_none(self, monkeypatch):
        monkeypatch.delenv("TEST_INT", raising=False)
        assert config._require_int_env("TEST_INT") is None

    def test_empty_returns_none(self, monkeypatch):
        monkeypatch.setenv("TEST_INT", "")
        assert config._require_int_env("TEST_INT") is None

    def test_numeric_value_is_parsed(self, monkeypatch):
        monkeypatch.setenv("TEST_INT", "123456789012345678")
        assert config._require_int_env("TEST_INT") == 123456789012345678

    def test_non_numeric_value_raises(self, monkeypatch):
        monkeypatch.setenv("TEST_INT", "not-a-number")
        with pytest.raises(RuntimeError, match="TEST_INT"):
            config._require_int_env("TEST_INT")


class TestParseHexColor:
    def test_valid_hex(self):
        assert config._parse_hex_color("0x5865F2", "0x000000") == 0x5865F2

    @pytest.mark.parametrize("value", [None, 123, "zzz", ""])
    def test_invalid_value_falls_back_to_default(self, value):
        assert config._parse_hex_color(value, "0xFF0000") == 0xFF0000


class TestShouldLogChannel:
    def test_blacklist_mode(self, monkeypatch):
        monkeypatch.setattr(config, "CHANNEL_LOG_MODE", "blacklist")
        monkeypatch.setattr(config, "CHANNEL_BLACKLIST", {1})
        assert config.should_log_channel(1) is False
        assert config.should_log_channel(2) is True

    def test_whitelist_mode(self, monkeypatch):
        monkeypatch.setattr(config, "CHANNEL_LOG_MODE", "whitelist")
        monkeypatch.setattr(config, "CHANNEL_WHITELIST", {1})
        assert config.should_log_channel(1) is True
        assert config.should_log_channel(2) is False

    def test_empty_whitelist_logs_nothing(self, monkeypatch):
        monkeypatch.setattr(config, "CHANNEL_LOG_MODE", "whitelist")
        monkeypatch.setattr(config, "CHANNEL_WHITELIST", set())
        assert config.should_log_channel(1) is False


class TestParseNetworks:
    def test_parses_cidr_and_bare_ips(self):
        networks = config._parse_networks(["192.168.1.0/24", "10.0.0.1", "::1"])
        assert networks == [
            ipaddress.ip_network("192.168.1.0/24"),
            ipaddress.ip_network("10.0.0.1/32"),
            ipaddress.ip_network("::1/128"),
        ]

    def test_host_bits_are_allowed(self):
        assert config._parse_networks(["192.168.1.5/24"]) == [ipaddress.ip_network("192.168.1.0/24")]

    def test_invalid_entries_are_skipped(self):
        assert config._parse_networks(["garbage", None, "10.0.0.0/8"]) == [ipaddress.ip_network("10.0.0.0/8")]

    def test_empty_input(self):
        assert config._parse_networks([]) == []


class TestParseBool:
    @pytest.mark.parametrize(
        "value, expected", [(True, True), (False, False), ("true", True), ("FALSE", False), (" True ", True)]
    )
    def test_valid(self, value, expected):
        assert config._parse_bool("section.key", value, not expected) is expected

    @pytest.mark.parametrize("value", ["yes", "1", 1, 0, None, [], ""])
    def test_invalid_uses_default_with_warning(self, value, caplog):
        assert config._parse_bool("section.key", value, True) is True
        assert "config.json: section.key must be true or false" in caplog.text


class TestParseInt:
    @pytest.mark.parametrize("value, expected", [(90, 90), (120.0, 120), (0, 0)])
    def test_valid(self, value, expected):
        assert config._parse_int("section.key", value, 5) == expected

    @pytest.mark.parametrize("value", ["90", None, True, 1.5, [], "ninety"])
    def test_invalid_uses_default_with_warning(self, value, caplog):
        assert config._parse_int("section.key", value, 5) == 5
        assert "config.json: section.key must be a whole number" in caplog.text

    def test_below_minimum_is_raised_to_minimum(self, caplog):
        assert config._parse_int("twitch.poll_interval_seconds", 30, 90, minimum=60) == 60
        assert "must be at least 60" in caplog.text


class TestParseTime:
    @pytest.mark.parametrize("value, expected", [("00:00", (0, 0)), ("7:05", (7, 5)), (" 23:59 ", (23, 59))])
    def test_valid(self, value, expected):
        parsed = config._parse_time("stats_channels.update_time", value, datetime.time(1, 0))
        assert (parsed.hour, parsed.minute) == expected

    @pytest.mark.parametrize("value", ["24:00", "12:60", "noon", "12", "12:00:00", None, 1200])
    def test_invalid_uses_default_with_warning(self, value, caplog):
        assert config._parse_time("stats_channels.update_time", value, datetime.time(1, 0)) == datetime.time(1, 0)
        assert "stats_channels.update_time" in caplog.text


class TestParseTimezone:
    def test_valid(self):
        assert config._parse_timezone("stats_channels.timezone", "Asia/Tokyo", "Europe/Helsinki") == ZoneInfo(
            "Asia/Tokyo"
        )

    @pytest.mark.parametrize("value", ["Mars/Olympus", "", None, 3])
    def test_invalid_uses_default_with_warning(self, value, caplog):
        tz = config._parse_timezone("stats_channels.timezone", value, "Europe/Helsinki")
        assert tz == ZoneInfo("Europe/Helsinki")
        assert "stats_channels.timezone" in caplog.text

    def test_missing_default_falls_back_to_utc(self, caplog):
        tz = config._parse_timezone("stats_channels.timezone", "Mars/Olympus", "Mars/Gale")
        assert tz is datetime.timezone.utc
        assert "using UTC" in caplog.text


class TestOptionalValues:
    @pytest.mark.parametrize("value, expected", [(None, None), ("", None), (123, 123), ("456", 456)])
    def test_ids(self, value, expected):
        assert config._optional_id(value, "twitch.ping_role_id") == expected

    @pytest.mark.parametrize("value", ["abc", True, 1.5, []])
    def test_invalid_ids_warn(self, value, caplog):
        assert config._optional_id(value, "twitch.ping_role_id") is None
        assert "twitch.ping_role_id must be a Discord ID" in caplog.text

    @pytest.mark.parametrize("value, expected", [(" StreamerName ", "streamername"), ("", None), (None, None)])
    def test_login(self, value, expected):
        assert config._optional_login("twitch.streamer_login", value) == expected

    def test_non_string_login_warns(self, caplog):
        assert config._optional_login("twitch.streamer_login", 123) is None
        assert "twitch.streamer_login must be a Twitch login" in caplog.text


def load_config_module(tmp_path, config_json: dict) -> subprocess.CompletedProcess:
    """Imports a copy of config.py next to `config_json` in a fresh interpreter (the real config isn't touched).
    Copies from config.__file__, not BASE_DIR, because some tests point BASE_DIR at a temporary folder."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    shutil.copy(config.__file__, tmp_path / "config.py")
    (tmp_path / "config.json").write_text(json.dumps(config_json))
    script = (
        "import json, config; "
        "print(json.dumps({name: str(getattr(config, name)) for name in dir(config) if name.isupper()}))"
    )
    return subprocess.run(
        [sys.executable, "-c", script], cwd=tmp_path, capture_output=True, text=True, timeout=30,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )


class TestConfigFileValidation:
    def test_repo_config_json_has_no_warnings(self, tmp_path):
        result = load_config_module(tmp_path, json.loads((config.BASE_DIR / "config.json").read_text()))
        assert result.returncode == 0, result.stderr
        assert "config.json:" not in result.stderr

    def test_invalid_values_warn_and_use_defaults_instead_of_crashing(self, tmp_path):
        result = load_config_module(tmp_path, {
            "stats_channels": {
                "enabled": "false",
                "count_bots": "yes",
                "member_role_id": "not-an-id",
                "update_time": "25:00",
                "timezone": "Nowhere/City",
            },
            "twitch": {
                "streamer_login": 42,
                "notifications_enabled": "TRUE",
                "poll_interval_seconds": None,
                "renotify_cooldown_minutes": "15",
                "max_stream_age_minutes": -5,
            },
        })

        assert result.returncode == 0, result.stderr
        values = json.loads(result.stdout)
        assert values["STATS_CHANNELS_ENABLED"] == "False"
        assert values["STATS_COUNT_BOTS"] == "False"
        assert values["STATS_MEMBER_ROLE_ID"] == "None"
        assert values["STATS_UPDATE_TIME"] == "00:00:00"
        assert values["TWITCH_STREAMER_LOGIN"] == "None"
        assert values["TWITCH_NOTIFICATIONS_ENABLED"] == "True"
        assert values["TWITCH_POLL_INTERVAL_SECONDS"] == "90"
        assert values["TWITCH_RENOTIFY_COOLDOWN_MINUTES"] == "15"
        assert values["TWITCH_MAX_STREAM_AGE_MINUTES"] == "1"
        for key in ("count_bots", "member_role_id", "update_time", "timezone", "streamer_login",
                    "poll_interval_seconds", "renotify_cooldown_minutes", "max_stream_age_minutes"):
            assert key in result.stderr

    def test_section_that_isnt_an_object(self, tmp_path):
        result = load_config_module(tmp_path, {"stats_channels": [], "twitch": "off"})

        assert result.returncode == 0, result.stderr
        assert "stats_channels must be an object" in result.stderr
        assert "twitch must be an object" in result.stderr

    def test_update_time_carries_the_time_zone(self):
        assert config.STATS_UPDATE_TIME.tzinfo is not None
