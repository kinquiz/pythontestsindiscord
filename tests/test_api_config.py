from unittest.mock import AsyncMock

import pytest

from web import config_editor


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


def test_update_without_message_logging_is_passed_through(api_client, editor):
    assert api_client.put("/api/config", json={"log_channel_name": "audit"}).status_code == 200
    editor.update_settings.assert_awaited_once_with({"log_channel_name": "audit"})
