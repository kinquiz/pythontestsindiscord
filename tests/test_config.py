import ipaddress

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
