import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import bcrypt
import pytest

import config
from tests.test_config import load_config_module
from web import auth, config_editor


@pytest.fixture
def editor(monkeypatch):
    monkeypatch.setattr(config_editor, "get_settings", AsyncMock(return_value={"command_prefix": "!"}))
    monkeypatch.setattr(config_editor, "update_settings", AsyncMock(side_effect=lambda patch: patch))
    return config_editor


def test_get_config(api_client, editor):
    response = api_client.get("/api/config")
    assert response.status_code == 200
    assert response.json() == {"command_prefix": "!"}


def test_update_normalizes_values(api_client, editor):
    patch = {
        "command_prefix": "?",
        "message_logging": {"retention_days": "0", "channel_mode": "whitelist", "channel_whitelist": ["123", 456]},
    }

    response = api_client.put("/api/config", json=patch)

    assert response.status_code == 200
    saved = editor.update_settings.await_args.args[0]
    assert saved["message_logging"]["retention_days"] == 1
    assert saved["message_logging"]["channel_whitelist"] == [123, 456]


@pytest.mark.parametrize(
    "message_logging, error",
    [
        ({"retention_days": "abc"}, "retention_days"),
        ({"retention_days": None}, "retention_days"),
        ({"channel_mode": "greylist"}, "channel_mode"),
        ({"channel_blacklist": ["not-an-id"]}, "channel_blacklist"),
        ({"channel_whitelist": 5}, "channel_whitelist"),
    ],
)
def test_update_rejects_invalid_values(api_client, editor, message_logging, error):
    response = api_client.put("/api/config", json={"message_logging": message_logging})

    assert response.status_code == 400
    assert error in response.json()["detail"]
    editor.update_settings.assert_not_awaited()


def test_update_rejects_non_object_message_logging(api_client, editor):
    response = api_client.put("/api/config", json={"message_logging": None})

    assert response.status_code == 400
    assert response.json()["detail"] == "message_logging must be an object"
    editor.update_settings.assert_not_awaited()


def test_update_without_message_logging_is_passed_through(api_client, editor):
    assert api_client.put("/api/config", json={"log_channel_name": "audit"}).status_code == 200
    editor.update_settings.assert_awaited_once_with({"log_channel_name": "audit"})


"""--- Settings page round trip with the real config editor and a temporary config.json ---"""


@pytest.fixture
def settings_file(tmp_path, monkeypatch):
    """A copy of the repo's config.json with non-default stats/Twitch values; reload is stubbed."""
    data = json.loads((config.BASE_DIR / "config.json").read_text())
    data["stats_channels"].update(count_bots=True, member_role_id=444, update_time="06:30")
    data["twitch"].update(streamer_login="someone", notification_channel_id=555, renotify_cooldown_minutes=20)
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data))
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    monkeypatch.setattr(config_editor, "importlib", SimpleNamespace(reload=MagicMock()))
    return SimpleNamespace(path=path, original=data)


def settings_form_payload(retention_days=14):
    """Exactly what dashboard.js sends when the Settings form is saved."""
    return {
        "command_prefix": "!",
        "log_channel_name": "mod-logs",
        "message_logging": {
            "enabled": True,
            "log_bot_messages": False,
            "download_attachments": True,
            "retention_days": retention_days,
            "channel_mode": "blacklist",
            "channel_whitelist": [],
            "channel_blacklist": [123],
        },
    }


def test_settings_save_keeps_stats_and_twitch_sections(api_client, settings_file):
    response = api_client.put("/api/config", json=settings_form_payload())

    assert response.status_code == 200
    saved = json.loads(settings_file.path.read_text())
    assert saved["stats_channels"] == settings_file.original["stats_channels"]
    assert saved["twitch"] == settings_file.original["twitch"]
    assert saved["log_channel_name"] == "mod-logs"
    assert saved["message_logging"]["retention_days"] == 14


def test_settings_api_only_returns_editable_settings(api_client, settings_file):
    settings = api_client.get("/api/config").json()
    assert set(settings) == {"command_prefix", "log_channel_name", "message_logging"}


def test_saved_file_still_loads_the_new_settings(api_client, settings_file, tmp_path):
    """After a dashboard save, a fresh config.py load sees the same stats/Twitch values (no warnings)."""
    api_client.put("/api/config", json=settings_form_payload(retention_days=3))
    saved = json.loads(settings_file.path.read_text())

    result = load_config_module(tmp_path / "fresh", saved)

    assert result.returncode == 0, result.stderr
    assert "config.json:" not in result.stderr
    values = json.loads(result.stdout)
    assert values["STATS_COUNT_BOTS"] == "True"
    assert values["STATS_MEMBER_ROLE_ID"] == "444"
    assert values["STATS_UPDATE_TIME"] == "06:30:00"
    assert values["TWITCH_STREAMER_LOGIN"] == "someone"
    assert values["TWITCH_NOTIFICATION_CHANNEL_ID"] == "555"
    assert values["TWITCH_RENOTIFY_COOLDOWN_MINUTES"] == "20"
    assert values["MESSAGE_RETENTION_DAYS"] == "3"


def test_settings_page_renders_for_logged_in_user(anon_client, monkeypatch):
    monkeypatch.setattr(config, "DASHBOARD_USERNAME", "admin")
    monkeypatch.setattr(config, "DASHBOARD_PASSWORD_HASH", bcrypt.hashpw(b"s3cret", bcrypt.gensalt(rounds=4)).decode())
    monkeypatch.setattr(auth, "_failed_attempts", auth.defaultdict(list))
    anon_client.post("/login", data={"username": "admin", "password": "s3cret"})

    response = anon_client.get("/settings")

    assert response.status_code == 200
    assert 'id="settings-form"' in response.text
    for field in ("command_prefix", "log_channel_name", "retention_days", "channel_whitelist"):
        assert f'name="{field}"' in response.text
