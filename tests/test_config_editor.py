import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import config
from web import config_editor


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    """Temporary config.json; module reload is stubbed so the real config isn't re-read."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "command_prefix": "!",
        "db_path": "bot.db",
        "dashboard": {"port": 8080},
        "message_logging": {"enabled": True, "retention_days": 7},
    }))
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    reload_mock = MagicMock()
    monkeypatch.setattr(config_editor, "importlib", SimpleNamespace(reload=reload_mock))
    return SimpleNamespace(path=path, reload=reload_mock)


def read(path):
    return json.loads(path.read_text())


async def test_get_settings_fills_defaults(config_file):
    settings = await config_editor.get_settings()

    assert settings == {
        "command_prefix": "!",
        "log_channel_name": "logs",
        "message_logging": {"enabled": True, "retention_days": 7},
    }


async def test_update_merges_message_logging(config_file):
    result = await config_editor.update_settings({"message_logging": {"retention_days": 30}})

    assert result["message_logging"] == {"enabled": True, "retention_days": 30}
    assert read(config_file.path)["message_logging"] == {"enabled": True, "retention_days": 30}
    config_file.reload.assert_called_once_with(config)


async def test_update_ignores_non_editable_keys(config_file):
    await config_editor.update_settings({"db_path": "/etc/evil.db", "dashboard": {}, "log_channel_name": "audit"})

    saved = read(config_file.path)
    assert saved["db_path"] == "bot.db"
    assert saved["dashboard"] == {"port": 8080}
    assert saved["log_channel_name"] == "audit"


async def test_non_dict_message_logging_replaces_value(config_file):
    await config_editor.update_settings({"message_logging": None})
    assert read(config_file.path)["message_logging"] is None


async def test_empty_patch_keeps_file_content(config_file):
    before = read(config_file.path)
    await config_editor.update_settings({})
    assert read(config_file.path) == before


NEW_SECTIONS = {
    "stats_channels": {
        "enabled": True,
        "all_members_channel_id": 111,
        "members_channel_id": "222",
        "followers_channel_id": 333,
        "member_role_id": 444,
        "count_bots": True,
        "update_time": "06:30",
        "timezone": "Europe/Helsinki",
    },
    "twitch": {
        "streamer_login": "someone",
        "notifications_enabled": True,
        "notification_channel_id": 555,
        "ping_role_id": None,
        "poll_interval_seconds": 120,
        "renotify_cooldown_minutes": 20,
        "max_stream_age_minutes": 45,
    },
}


async def test_update_keeps_stats_and_twitch_sections(config_file):
    config_file.path.write_text(json.dumps({**read(config_file.path), **NEW_SECTIONS}))

    await config_editor.update_settings({
        "command_prefix": "?",
        "message_logging": {"retention_days": 3},
        "stats_channels": {"enabled": False},
        "twitch": {},
    })

    saved = read(config_file.path)
    assert saved["stats_channels"] == NEW_SECTIONS["stats_channels"]
    assert saved["twitch"] == NEW_SECTIONS["twitch"]
    assert saved["command_prefix"] == "?"
    assert saved["message_logging"]["retention_days"] == 3


async def test_get_settings_doesnt_expose_new_sections(config_file):
    config_file.path.write_text(json.dumps({**read(config_file.path), **NEW_SECTIONS}))
    assert set(await config_editor.get_settings()) == {"command_prefix", "log_channel_name", "message_logging"}


async def test_repeated_saves_keep_new_sections(config_file):
    config_file.path.write_text(json.dumps({**read(config_file.path), **NEW_SECTIONS}))
    for prefix in ("?", "!", "$"):
        await config_editor.update_settings({"command_prefix": prefix})
    assert {key: read(config_file.path)[key] for key in NEW_SECTIONS} == NEW_SECTIONS
